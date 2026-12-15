"""Runs a command inside a Landlock sandbox: the Linux fallback for hosts where bubblewrap can't run
(Ubuntu 24.04 blocks unprivileged user namespaces unless AppArmor allows them).

    python landlock_exec.py --ro PATH ... --rw PATH ... [--dev PATH ...] [--net] [--mem-mb N] -- COMMAND ARGS...

Needs no privileges and no namespaces. Standard library only: it runs before anything is imported
from hazop_agent. What it restricts, for the command and everything it starts:

- Files: it may read and run files under the --ro paths, read and write under the --rw paths, use
  device files under --dev. Everything else on the host (other projects, agent/.env, /proc, /tmp) is
  refused. The kernel enforces this (Landlock, ABI 1+).
- TCP: connect and bind are refused unless --net (ABI 4+). UDP is NOT covered by Landlock.
- Signals and abstract unix sockets: only to processes inside the sandbox (ABI 6+).
- Path unix sockets (/run/user/<uid>/systemd/private, a docker socket...): refused by Landlock itself
  on ABI 9+, otherwise by a seccomp filter that denies socket(AF_UNIX).
- Memory (address space) and file size are capped; core dumps are off.

Unlike bubblewrap there is no private /proc, /tmp or process list; the command shares the host's
user. It fails closed: if the kernel can't enforce what was asked, it exits 126 without running.
"""
import argparse
import ctypes
import os
import platform
import struct
import sys

SYS_CREATE, SYS_ADD_RULE, SYS_RESTRICT = 444, 445, 446  # the same on every architecture
CREATE_RULESET_VERSION = 1
RULE_PATH_BENEATH = 1

FS = dict(EXECUTE=1 << 0, WRITE_FILE=1 << 1, READ_FILE=1 << 2, READ_DIR=1 << 3, REMOVE_DIR=1 << 4, REMOVE_FILE=1 << 5,
          MAKE_CHAR=1 << 6, MAKE_DIR=1 << 7, MAKE_REG=1 << 8, MAKE_SOCK=1 << 9, MAKE_FIFO=1 << 10, MAKE_BLOCK=1 << 11,
          MAKE_SYM=1 << 12, REFER=1 << 13, TRUNCATE=1 << 14, IOCTL_DEV=1 << 15, RESOLVE_UNIX=1 << 16)
FS_SINCE = {'REFER': 2, 'TRUNCATE': 3, 'IOCTL_DEV': 5, 'RESOLVE_UNIX': 9}  # everything else is ABI 1
FILE_ONLY = FS['EXECUTE'] | FS['WRITE_FILE'] | FS['READ_FILE'] | FS['TRUNCATE'] | FS['IOCTL_DEV']  # a rule on a file may grant only these
NET_BIND_TCP, NET_CONNECT_TCP = 1 << 0, 1 << 1
SCOPE_ABSTRACT_UNIX, SCOPE_SIGNAL = 1 << 0, 1 << 1

# seccomp: deny socket(AF_UNIX) where Landlock can't (ABI < 9). (audit arch, socket syscall number)
SECCOMP = {'x86_64': (0xC000003E, 41), 'aarch64': (0xC00000B7, 198)}


class Unsupported(Exception):
    pass


def _syscall(*args):
    libc = ctypes.CDLL(None, use_errno=True)
    result = libc.syscall(*args)
    if result < 0:
        err = ctypes.get_errno()
        raise OSError(err, os.strerror(err))
    return result


def abi_version():
    """The kernel's Landlock ABI version, or 0 when Landlock is unavailable."""
    try:
        return _syscall(SYS_CREATE, None, 0, CREATE_RULESET_VERSION)
    except OSError:
        return 0


def fs_mask(abi):
    return sum(bit for name, bit in FS.items() if abi >= FS_SINCE.get(name, 1))


def ro_access(abi):
    return FS['EXECUTE'] | FS['READ_FILE'] | FS['READ_DIR']


def dev_access(abi):
    return (FS['READ_FILE'] | FS['WRITE_FILE'] | FS['READ_DIR'] | FS['TRUNCATE'] | (FS['IOCTL_DEV'] if abi >= 5 else 0)) & fs_mask(abi)


def plan(abi, network):
    """What to handle at this ABI: (filesystem mask, net mask, scope mask, needs a seccomp filter). Raises
    Unsupported when the kernel can't enforce what was asked."""
    if abi < 1:
        raise Unsupported('Landlock is not available on this kernel')
    net = 0
    if not network:
        if abi < 4:
            raise Unsupported(f'Landlock ABI {abi} cannot block TCP (needs 4); run with network allowed or use bubblewrap')
        net = NET_BIND_TCP | NET_CONNECT_TCP
    return fs_mask(abi), net, (SCOPE_ABSTRACT_UNIX | SCOPE_SIGNAL) if abi >= 6 else 0, abi < 9


def _add_path(ruleset_fd, path, access):
    try:
        fd = os.open(path, os.O_PATH | os.O_CLOEXEC)
    except OSError:
        return False  # a path that doesn't exist on this host grants nothing
    try:
        if not os.path.isdir(path):
            access &= FILE_ONLY
        attr = struct.pack('=Qi', access, fd)  # packed: u64 allowed_access, s32 parent_fd
        buf = ctypes.create_string_buffer(attr, len(attr))
        _syscall(SYS_ADD_RULE, ruleset_fd, RULE_PATH_BENEATH, buf, 0)
        return True
    finally:
        os.close(fd)


def _seccomp_no_unix_sockets():
    machine = platform.machine()
    if machine not in SECCOMP:
        raise Unsupported(f'no seccomp table for {machine}')
    arch, nr = SECCOMP[machine]
    ld, jeq, ret = 0x20, 0x15, 0x06
    prog = [(ld, 0, 0, 4), (jeq, 1, 0, arch), (ret, 0, 0, 0x80000000),  # wrong architecture: kill
            (ld, 0, 0, 0), (jeq, 0, 3, nr), (ld, 0, 0, 16), (jeq, 0, 1, 1),  # socket(AF_UNIX, ...)?
            (ret, 0, 0, 0x00050000 | 13),  # EACCES
            (ret, 0, 0, 0x7FFF0000)]  # allow
    filt = b''.join(struct.pack('=HBBI', *ins) for ins in prog)
    buf = ctypes.create_string_buffer(filt, len(filt))
    class SockFprog(ctypes.Structure):  # struct sock_fprog
        _fields_ = [('len', ctypes.c_ushort), ('filter', ctypes.c_void_p)]
    fprog = SockFprog(len(prog), ctypes.addressof(buf))
    libc = ctypes.CDLL(None, use_errno=True)
    if libc.prctl(22, 2, ctypes.byref(fprog), 0, 0) != 0:  # PR_SET_SECCOMP, SECCOMP_MODE_FILTER
        err = ctypes.get_errno()
        raise Unsupported(f'seccomp: {os.strerror(err)}')
    return buf  # keep the buffer alive until exec


def restrict(ro=(), rw=(), dev=(), network=False, mem_mb=0):
    """Applies the sandbox to this process (and what it starts). Irreversible."""
    abi = abi_version()
    handled_fs, handled_net, scoped, need_seccomp = plan(abi, network)
    size = 8 if abi < 4 else 16 if abi < 6 else 24
    attr = struct.pack('=QQQ', handled_fs, handled_net, scoped)[:size]
    buf = ctypes.create_string_buffer(attr, len(attr))
    ruleset = _syscall(SYS_CREATE, buf, len(attr), 0)
    try:
        for paths, access in ((ro, ro_access(abi)), (dev, dev_access(abi)), (rw, handled_fs & ~FS.get('RESOLVE_UNIX', 0))):
            for path in paths:
                _add_path(ruleset, path, access)
        libc = ctypes.CDLL(None, use_errno=True)
        if libc.prctl(38, 1, 0, 0, 0) != 0:  # PR_SET_NO_NEW_PRIVS
            raise Unsupported('prctl(NO_NEW_PRIVS) failed')
        keep = _seccomp_no_unix_sockets() if need_seccomp else None
        _syscall(SYS_RESTRICT, ruleset, 0)
    finally:
        os.close(ruleset)
    import resource  # Linux only
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    resource.setrlimit(resource.RLIMIT_FSIZE, (2 << 30, 2 << 30))
    if mem_mb:
        resource.setrlimit(resource.RLIMIT_AS, (mem_mb << 20, mem_mb << 20))
    return keep


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--ro', action='append', default=[])
    ap.add_argument('--rw', action='append', default=[])
    ap.add_argument('--dev', action='append', default=[])
    ap.add_argument('--net', action='store_true')
    ap.add_argument('--mem-mb', type=int, default=0)
    ap.add_argument('--check', action='store_true', help='print the Landlock ABI version and exit')
    ap.add_argument('command', nargs=argparse.REMAINDER)
    args = ap.parse_args(argv)
    if args.check:
        print(abi_version())
        return 0
    command = args.command[1:] if args.command[:1] == ['--'] else args.command
    if not command:
        ap.error('no command')
    try:
        _keep = restrict(args.ro, args.rw, args.dev, args.net, args.mem_mb)
    except (Unsupported, OSError) as err:
        print(f'landlock_exec: cannot sandbox ({err}); not running the command', file=sys.stderr)
        return 126
    os.execv(command[0], command)


if __name__ == '__main__':
    sys.exit(main())
