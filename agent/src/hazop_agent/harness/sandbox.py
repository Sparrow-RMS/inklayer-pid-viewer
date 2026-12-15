"""Deep Agents shell backend that runs every command in a sandbox.

deepagents' LocalShellBackend runs the agent's commands on the host with no
isolation. Here each command is first written to scratch/commands/NNN.ps1 or .sh (which
also keeps every command as part of the run's record) and then run in a sandbox that can
write only inside the run folder, with network access only when the run allows it. The
shell sees a minimal environment with no API keys.

    Windows: `codex sandbox` (a restricted token), running PowerShell.
    Linux:   bubblewrap (`bwrap`) when it can run, otherwise Landlock (landlock_exec.py), running bash. The command sees only a short list of
             read-only host paths (system libraries, the Python that runs the harness and its
             source) and the run folder. Other projects and agent/.env are not visible.

Every image the agent reads is capped at MAX_IMAGE_PX on its long side before it
reaches the model, whatever script made it: image tokens grow with pixel count.
"""
import base64
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import pymupdf
from deepagents.backends import LocalShellBackend

WINDOWS = os.name == 'nt'

# Same cap as the pipeline's tile renderer (render_region target_px=1600).
MAX_IMAGE_PX = 1600
IMAGE_FORMATS = {'.png': 'png', '.jpg': 'jpeg', '.jpeg': 'jpeg'}

# Variables the sandbox, PowerShell, Python and the Codex shim need; nothing secret.
PASS_THROUGH = ('SystemRoot', 'windir', 'COMSPEC', 'PATHEXT', 'USERPROFILE', 'APPDATA', 'LOCALAPPDATA', 'HOMEDRIVE',
                'HOMEPATH', 'ProgramData', 'ProgramFiles', 'ProgramFiles(x86)', 'NUMBER_OF_PROCESSORS',
                'PROCESSOR_ARCHITECTURE', 'OS', 'USERNAME', 'CODEX_HOME')


def cap_image(b64, fmt, max_px=MAX_IMAGE_PX):
    """A base64 image scaled down so its long side is at most max_px; unchanged if already that small."""
    pix = pymupdf.Pixmap(base64.b64decode(b64))
    scale = max_px / max(pix.width, pix.height)
    if scale >= 1:
        return b64
    small = pymupdf.Pixmap(pix, round(pix.width * scale), round(pix.height * scale), None)
    return base64.b64encode(small.tobytes(fmt)).decode('ascii')


# Linux: the host files a command may read, besides the run folder (which it may also write).
_LINUX_RO = ('/usr', '/etc/alternatives', '/etc/ssl', '/etc/ca-certificates', '/etc/nsswitch.conf', '/etc/hosts',
             '/etc/resolv.conf', '/etc/passwd', '/etc/group', '/etc/localtime')
_LINUX_TOP = ('/bin', '/sbin', '/lib', '/lib32', '/lib64')  # symlinks into /usr on current distributions


def host_python_paths():
    """What kit/check.py needs to run this Python from inside the sandbox: the interpreter and its
    environment, and the hazop_agent source. Not the agent folder itself, so agent/.env stays hidden."""
    import hazop_agent
    paths = {Path(sys.prefix).resolve(), Path(sys.base_prefix).resolve(), Path(hazop_agent.__file__).resolve().parent.parent}
    paths = {p for p in paths if not str(p).startswith('/usr/') and str(p) != '/usr'}
    return sorted(p for p in paths if not any(q != p and q in p.parents for q in paths))


def linux_env(root):
    return {'PATH': f'{root}/.venv/bin:/usr/local/bin:/usr/bin:/bin', 'HOME': f'{root}/tmp', 'TMPDIR': f'{root}/tmp',
            'TEMP': f'{root}/tmp', 'TMP': f'{root}/tmp', 'VIRTUAL_ENV': f'{root}/.venv', 'LANG': 'C.UTF-8',
            'PYTHONIOENCODING': 'utf-8'}


def bwrap_command(bwrap, root, script, env, network, host_paths=(), exists=os.path.exists, islink=os.path.islink, readlink=os.readlink):
    """The bubblewrap command line that runs `script` (a bash file in the run folder) with only the run
    folder writable, a fresh /tmp, its own process, IPC and host-name view, and no network unless allowed."""
    root = str(root)
    argv = [bwrap, '--die-with-parent', '--new-session', '--unshare-pid', '--unshare-ipc', '--unshare-uts']
    if not network:
        argv.append('--unshare-net')
    for top in _LINUX_TOP:
        if islink(top):
            argv += ['--symlink', readlink(top), top]
        elif exists(top):
            argv += ['--ro-bind', top, top]
    for path in (*_LINUX_RO, *map(str, host_paths)):
        if exists(path) and not (path == '/etc/resolv.conf' and not network):
            argv += ['--ro-bind', path, path]
    argv += ['--proc', '/proc', '--dev', '/dev', '--tmpfs', '/tmp', '--bind', root, root, '--chdir', root, '--clearenv']
    for key, value in env.items():
        argv += ['--setenv', key, value]
    return argv + ['/bin/bash', '--noprofile', '--norc', str(script)]


def bwrap_works(bwrap):
    """False on hosts that forbid unprivileged user namespaces (Ubuntu 24.04 without an AppArmor exception)."""
    try:
        return subprocess.run([bwrap, '--ro-bind', '/usr', '/usr', '--unshare-user', '/usr/bin/true'], capture_output=True, timeout=20).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def landlock_command(root, script, network, host_paths=(), exists=os.path.exists):
    """The command that runs `script` under landlock_exec.py: the same read-only view and writable run folder as bwrap_command."""
    argv = [sys.executable, str(Path(__file__).with_name('landlock_exec.py'))]
    for path in (*_LINUX_TOP, *_LINUX_RO, *map(str, host_paths)):
        if exists(path):
            argv += ['--ro', path]
    for dev in ('/dev/null', '/dev/zero', '/dev/urandom', '/dev/random', '/dev/tty'):
        argv += ['--dev', dev]
    argv += ['--rw', str(root)]
    if network:
        argv.append('--net')
    return argv + ['--', '/bin/bash', '--noprofile', '--norc', str(script)]


class SandboxedShell(LocalShellBackend):
    def read(self, file_path, offset=0, limit=2000):
        result = super().read(file_path, offset, limit)
        fmt = IMAGE_FORMATS.get(Path(file_path).suffix.lower())
        data = result.file_data
        if fmt and data and data.get('encoding') == 'base64':
            data['content'] = cap_image(data['content'], fmt)
        return result

    def __init__(self, root_dir, *, network, timeout=120):
        root = Path(root_dir).resolve()
        if WINDOWS:
            self._codex = shutil.which('codex')
            if not self._codex:
                raise RuntimeError('codex CLI not found on PATH: it provides the Windows sandbox')
        else:
            bwrap = shutil.which('bwrap')
            self._bwrap = bwrap if bwrap and bwrap_works(bwrap) else None
            if not self._bwrap:  # Landlock needs no privileges; it can't block TCP before kernel 6.7 (ABI 4)
                from .landlock_exec import Unsupported, abi_version, plan
                try:
                    plan(abi_version(), network)
                except Unsupported as err:
                    raise RuntimeError(f'no Linux sandbox: bubblewrap cannot run here and {err}') from err
        (root / 'tmp').mkdir(exist_ok=True)
        env = self._env(root) if WINDOWS else linux_env(root)
        super().__init__(root_dir=root, virtual_mode=True, timeout=timeout, env=env)
        self._root, self._network, self._count, self._env_vars = root, network, 0, env

    def _env(self, root):
        system = os.environ.get('SystemRoot', r'C:\Windows')
        path = [str(root / '.venv' / 'Scripts'), str(Path(self._codex).parent), str(Path(shutil.which('node') or '').parent),
                rf'{system}\System32', system, rf'{system}\System32\WindowsPowerShell\v1.0']
        env = {k: os.environ[k] for k in PASS_THROUGH if k in os.environ}
        return {**env, 'PATH': ';'.join(p for p in path if p and p != '.'), 'TEMP': str(root / 'tmp'), 'TMP': str(root / 'tmp'),
                'VIRTUAL_ENV': str(root / '.venv'), 'PYTHONIOENCODING': 'utf-8'}

    def execute(self, command, *, timeout=None):
        # The agent may ask for any timeout; cap it so one command can't outlast the run's time limit.
        timeout = min(timeout or self._default_timeout, self._default_timeout)
        self._count += 1
        if not WINDOWS:
            script = self._root / 'scratch' / 'commands' / f'{self._count:03d}.sh'
            script.parent.mkdir(parents=True, exist_ok=True)
            script.write_text(command + '\n', encoding='utf-8')
            if self._bwrap:
                argv = bwrap_command(self._bwrap, self._root, script, self._env_vars, self._network, host_python_paths())
            else:
                argv = landlock_command(self._root, script, self._network, host_python_paths())
            return super().execute(shlex.join(argv), timeout=timeout)
        script = self._root / 'scratch' / 'commands' / f'{self._count:03d}.ps1'
        script.parent.mkdir(parents=True, exist_ok=True)
        # BOM: Windows PowerShell 5.1 reads a script without one as the ANSI code page.
        # `-File` exits 0 even when a native program failed; pass python's exit code through.
        script.write_text(command + '\nif ($LASTEXITCODE) { exit $LASTEXITCODE }\n', encoding='utf-8-sig')
        network = 'true' if self._network else 'false'
        # shortcut: a timeout kills only cmd.exe, so a runaway python child can outlive it; add a job object if that bites.
        wrapped = (f'"{self._codex}" sandbox -c sandbox_mode=workspace-write -c sandbox_workspace_write.network_access={network} '
                   f'-- powershell.exe -NoProfile -ExecutionPolicy Bypass -File "{script}"')
        return super().execute(wrapped, timeout=timeout)
