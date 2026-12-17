"""Deep Agents shell backend that runs every command in an E2B cloud VM.

Two copies of the run folder exist. The VM's (WORK) is where the agent works: its file tools and
`execute` see it as `/`. The host's run_dir is a one-way record, filled by _pull() after every command
and at close with what changed under scratch/ and output/ (the viewer serves scratch/*.png from it live).

kit/check.py and kit/check_nodes.py need the pipeline's code, which the VM does not have, so a command that
is exactly `python kit/check.py` (or check_nodes.py) runs on the host against the pulled copy. Everything
else runs in the VM, whose network is on or off for the whole life of the VM (it cannot change after create).
Every command is first written to scratch/commands/NNN.sh on the host: part of the run's record.

Every image the agent reads is capped at MAX_IMAGE_PX on its long side before it reaches the model, whatever script made it:
image tokens grow with pixel count.
"""
import base64
import itertools
import json
import os
import re
import shlex
import subprocess
import sys
import threading
import time
from contextlib import contextmanager, nullcontext
from datetime import datetime, timezone
from pathlib import Path

import pymupdf
from deepagents.backends.protocol import (BackendProtocol, ExecuteResponse, FileData, FileDownloadResponse, FileUploadResponse,
                                          ReadResult)
from deepagents.backends.sandbox import BaseSandbox
from e2b import CommandExitException, NotFoundException, SandboxNotRunningException, SandboxUnreachableException, Sandbox, TimeoutException


WORK = '/home/user/run'
# What a command sees in the VM: the run's venv first on PATH, and a scratch HOME and TMPDIR inside the run folder. Nothing secret.
VM_ENV = {'PATH': f'{WORK}/.venv/bin:/usr/local/bin:/usr/bin:/bin', 'HOME': f'{WORK}/tmp', 'TMPDIR': f'{WORK}/tmp', 'TEMP': f'{WORK}/tmp',
          'TMP': f'{WORK}/tmp', 'VIRTUAL_ENV': f'{WORK}/.venv', 'LANG': 'C.UTF-8', 'PYTHONIOENCODING': 'utf-8'}
# Same cap as the pipeline's tile renderer (render_region target_px=1600).
MAX_IMAGE_PX = 1600
IMAGE_FORMATS = {'.png': 'png', '.jpg': 'jpeg', '.jpeg': 'jpeg'}
SHELL = ['/bin/bash', '-c']  # the SDK default is a login shell, whose /etc/profile resets PATH and hides the venv
MAX_TIMEOUT = 120
MAX_OUTPUT_BYTES = 100000
MAX_PULL_FILE = 20 * 2**20  # a bigger file is left in the VM, as is anything past MAX_PULL_TOTAL for the run
MAX_PULL_TOTAL = 500 * 2**20
MAX_IMAGE_BYTES = 25 * 2**20  # read() refuses a bigger image instead of downloading it
# What an E2B run costs, as an estimate: seconds from create to kill x these rates for the VM's size. UNVERIFIED: the rates are E2B's
# published per-second prices as remembered in 2026-12 (check e2b.dev/pricing); the true balance is on the E2B dashboard.
RATE_VCPU_S = 0.000014  # $ per vCPU-second
RATE_GIB_S = 0.0000045  # $ per GiB-second of memory
DEFAULT_CPU, DEFAULT_MEMORY_MB = 2, 512  # the default template, used when the SDK cannot tell the VM's size
E2B_CREDIT_USD = 100  # the free credit the ledger counts down from
E2B_BASIS = 'estimate from sandbox seconds x published per-second rates; true balance is on the E2B dashboard'
CHECK_COMMAND = re.compile(r'^\s*python3?\s+(\./)?kit[/\\](check|check_nodes)\.py\s*$')
CHECK_MODULES = {'check': 'check_entities', 'check_nodes': 'check_nodes'}
# A shell command's `/scratch/x` means the VM's root, not the run folder: after a boundary (start, space, quote, `=`) a path of the run
# folder's top level becomes relative. Not /tmp/.deepagents_edit_*, and not anything under WORK or /usr (the token is `/home..`, `/usr..`).
RUN_PATH = re.compile(r'(?<![^\s\'"=])/(?!tmp/\.deepagents_edit_)(?=(?:scratch|kit|input|output|tmp|TASK\.md|REGION\.md)(?:/|[\s\'";|&)]|$))')
EDIT_TMP = '/tmp/.deepagents_edit_'  # BaseSandbox's large-edit temp files: its replace script names them literally


def cap_image(b64, fmt, max_px=MAX_IMAGE_PX):
    """A base64 image scaled down so its long side is at most max_px; unchanged if already that small."""
    pix = pymupdf.Pixmap(base64.b64decode(b64))
    scale = max_px / max(pix.width, pix.height)
    if scale >= 1:
        return b64
    small = pymupdf.Pixmap(pix, round(pix.width * scale), round(pix.height * scale), None)
    return base64.b64encode(small.tobytes(fmt)).decode('ascii')


def _output(stdout, stderr, code):
    """Like LocalShellBackend: stdout, then stderr lines marked `[stderr] `, cut at MAX_OUTPUT_BYTES, then the exit code."""
    parts = ([stdout] if stdout else []) + ([f'[stderr] {line}' for line in stderr.strip().split('\n')] if stderr else [])
    out, truncated = '\n'.join(parts) or '<no output>', False
    if len(out.encode('utf-8')) > MAX_OUTPUT_BYTES:
        out, truncated = out.encode('utf-8')[:MAX_OUTPUT_BYTES].decode('utf-8', errors='ignore') + f'\n\n... Output truncated at {MAX_OUTPUT_BYTES} bytes.', True
    if code:
        out = f'{out.rstrip()}\n\nExit code: {code}'
    return ExecuteResponse(output=out, exit_code=code, truncated=truncated)


def _timed_out(seconds, partial=''):
    message = f'Error: Command timed out after {seconds} seconds. For long-running commands, re-run using the timeout parameter.'
    return ExecuteResponse(output=f'{message}\n\nOutput before the timeout:\n{partial}' if partial else message, exit_code=124)


def e2b_usd(seconds, cpu=DEFAULT_CPU, memory_mb=DEFAULT_MEMORY_MB):
    return round(seconds * (cpu * RATE_VCPU_S + memory_mb / 1024 * RATE_GIB_S), 6)


def ledger_append(path, entry):
    """One line per E2B run in the credit ledger (a jsonl file). Never raises."""
    try:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with open(path, 'a', encoding='utf-8') as f:
            f.write(json.dumps(entry) + '\n')
    except OSError:
        pass


def ledger_spent(path):
    """The sum of e2bUsd over the ledger's lines (0 if there is none); a damaged line counts as 0."""
    total = 0.0
    try:
        for line in Path(path).read_text(encoding='utf-8').splitlines():
            try:
                total += float(json.loads(line).get('e2bUsd') or 0)
            except (ValueError, AttributeError, TypeError):
                pass
    except OSError:
        pass
    return round(total, 6)


def _redact(text):
    """Keys in the environment never reach a log file, whatever a command or an error message carried."""
    for name, value in os.environ.items():
        if len(value) >= 8 and name.upper().endswith(('API_KEY', 'TOKEN', 'SECRET', 'PASSWORD')):
            text = text.replace(value, '***')
    return text


class SandboxLog:
    """trace/sandbox.jsonl: one line per sandbox event (ISO UTC `ts`, `event`, `durMs` for a call to E2B), and running totals. Never raises."""

    def __init__(self, path):
        self._path, self._lock = Path(path), threading.Lock()
        self.totals = {'commands': 0, 'fileToolCalls': 0, 'pulls': 0, 'e2bCallsMs': 0}  # e2bCallsMs adds up parallel calls, so it can pass the wall time

    def event(self, event, count=None, **fields):
        fields = {k: v for k, v in fields.items() if v is not None}
        record = {'ts': datetime.now(timezone.utc).isoformat(timespec='milliseconds'), 'event': event, **fields}
        with self._lock:
            if count:
                self.totals[count] += 1
            self.totals['e2bCallsMs'] += fields.get('durMs', 0)
            try:
                self._path.parent.mkdir(parents=True, exist_ok=True)
                with open(self._path, 'a', encoding='utf-8') as f:
                    f.write(_redact(json.dumps(record, ensure_ascii=False)) + '\n')
            except (OSError, TypeError, ValueError):
                pass


def kill_sandbox(sandbox_id):
    """Best effort: stops a VM by id, for a run whose harness process was killed before it could close its VM."""
    try:
        Sandbox.kill(sandbox_id)
    except Exception:  # noqa: BLE001  # reason: already gone, or no network; the VM's own lifetime ends it anyway
        pass


class E2BShell(BaseSandbox):
    def __init__(self, run_dir, *, network, minutes, packages):
        self._run_dir, self._network = Path(run_dir), network
        self._seen, self._pull_lock, self._count, self._closed = {}, threading.Lock(), itertools.count(1), False
        self.final_pull_ok, self.freeze_failed, self.skipped, self._pulled = False, False, 0, 0  # `skipped`: VM files not copied to run_dir
        self._local = threading.local()
        self._env = VM_ENV
        self._log = SandboxLog(self._run_dir / 'trace' / 'sandbox.jsonl')
        self.cpu, self.memory_mb, self._t_created, self._t_setup, self._t_killed = DEFAULT_CPU, DEFAULT_MEMORY_MB, time.monotonic(), None, None
        template = os.environ.get('HARNESS_E2B_TEMPLATE') or None
        with self._span('sandbox_created', template=template or 'default', network=network):
            self._box = Sandbox.create(template=template, allow_internet_access=network,
                                       timeout=int(minutes * 60) + 600, metadata={'run': self._run_dir.name})
        print(f'e2b sandbox: {self._box.sandbox_id}', flush=True)  # now, so a cancel during setup can still find the VM
        try:
            self._describe()
            self._setup(packages)
            with self._span('set_timeout', seconds=int(minutes * 60) + 600):
                self._box.set_timeout(int(minutes * 60) + 600)  # seconds from now: the lifetime counts from after setup
            self._t_setup = time.monotonic()
        except BaseException:
            self._kill()
            raise

    def _describe(self):
        """The VM's size, for the cost estimate; the default template's if the SDK cannot say. The SDK exposes the domain, not a region."""
        try:
            info = self._box.get_info()
            self.cpu, self.memory_mb = info.cpu_count, info.memory_mb
            self._log.event('sandbox_info', sandboxId=self._box.sandbox_id, cpu=self.cpu, memoryMb=self.memory_mb, domain=getattr(info, 'sandbox_domain', None))
        except Exception:  # noqa: BLE001  # reason: only the estimate suffers
            self._log.event('sandbox_info', sandboxId=self._box.sandbox_id, cpu=self.cpu, memoryMb=self.memory_mb, assumed=True)

    @contextmanager
    def _span(self, event, count=None, _key='durMs', **fields):
        """Logs `event` with how long the block took; the block may add fields to the dict it gets."""
        started, extra = time.monotonic(), {}
        try:
            yield extra
        except BaseException as err:
            extra['error'] = type(err).__name__
            raise
        finally:
            self._log.event(event, count, **{_key: round((time.monotonic() - started) * 1000)}, **fields, **extra)

    def summary(self):
        """For run.json: how long the VM lived (create to kill, or to now), what that is estimated to cost, and the call totals."""
        seconds = round((self._t_killed or time.monotonic()) - self._t_created, 1)
        return {'sandboxSeconds': seconds, 'sandboxSetupSeconds': round(self._t_setup - self._t_created, 1) if self._t_setup else None,
                'e2bUsd': e2b_usd(seconds, self.cpu, self.memory_mb), 'cpu': self.cpu, 'memoryMb': self.memory_mb, **self._log.totals}

    def _setup(self, packages):
        root = self._run_dir
        files = [root / 'TASK.md', root / 'REGION.md', *(p for d in ('input', 'kit') for p in sorted((root / d).rglob('*')) if p.is_file())]
        entries = [{'path': f'{WORK}/{p.relative_to(root).as_posix()}', 'data': p.read_bytes()} for p in files]
        with self._span('setup_upload', files=len(entries), bytes=sum(len(e['data']) for e in entries)):
            self._box.files.write_files(entries)
        with self._span('setup_venv'):
            self._box.commands.run('mkdir -p scratch output tmp && python3 -m venv --system-site-packages .venv', cwd=WORK, envs=self._env,
                                   shell=SHELL, timeout=600)
        if self._network:  # offline runs need a template that already has pymupdf and the extra packages
            with self._span('setup_pip', packages=list(packages)):
                self._box.commands.run(f'.venv/bin/python -m pip install --quiet {shlex.join(packages)}', cwd=WORK, envs=self._env, shell=SHELL, timeout=600)

    @property
    def id(self):
        return self._box.sandbox_id

    def freeze(self):
        """pip freeze of the VM's venv; empty if the VM can no longer be reached."""
        try:
            out = self._box.commands.run('.venv/bin/python -m pip freeze', cwd=WORK, envs=self._env, shell=SHELL, timeout=60).stdout
        except Exception:  # noqa: BLE001  # reason: a dead VM must not lose the run's record
            self.freeze_failed = True
            return []
        return [line for line in out.splitlines() if line.strip()]

    def close(self):
        """Pulls what is left and kills the VM. Safe to call twice; never raises."""
        if self._closed:
            return
        self._closed = True
        try:
            self._pull()
            self.final_pull_ok = True
        except Exception:  # noqa: BLE001  # reason: the VM is going away either way; run.json records that the last pull failed
            pass
        self._log.event('close', finalPullOk=self.final_pull_ok, skipped=self.skipped)
        self._kill()

    def _kill(self):
        try:
            with self._span('sandbox_killed'):
                self._box.kill()
        except Exception:  # noqa: BLE001  # reason: already gone; its lifetime ends it anyway
            pass
        self._t_killed = time.monotonic()

    # --- the two folders ---------------------------------------------------------------------------

    def _vm(self, path):
        """The VM path of a file-tool path, where '/' is the run folder. Paths already in the VM stay as they are."""
        if path == WORK or path.startswith((WORK + '/', EDIT_TMP)):
            return path
        return f"{WORK}/{path.lstrip('/')}"

    def _virtual(self, path):
        return path[len(WORK):] or '/' if path == WORK or path.startswith(WORK + '/') else path

    def _pull(self):
        """Copies the files under scratch/ and output/ that are new or changed since the last pull into run_dir."""
        with self._pull_lock:
            self._pull_locked()

    def _pull_locked(self):
        with self._span('pull', 'pulls') as extra:
            before = (self.skipped, self._pulled)
            files = self._pull_files()
            extra.update(files=files, bytes=self._pulled - before[1], skipped=self.skipped - before[0])

    def _pull_files(self):
        """What the VM lists is untrusted (the agent names its files), so a name that could land outside run_dir, or a file
        the host cannot store, is skipped. Deleted result files are removed locally so validation and import see the
        current output. Scratch files are retained as a record. Returns how many files were copied."""
        copied = 0
        result_paths = {'output/entities.json', 'output/interlocks.json', 'output/nodes.json', 'output/questions.json'}
        missing_results = result_paths.copy()
        listing = self._box.commands.run("find scratch output -type f -printf '%T@ %s %p\\0'", cwd=WORK, envs=self._env, shell=SHELL,
                                         timeout=60).stdout
        for entry in listing.split('\0'):  # NUL cannot be in a file name; a newline can
            try:
                stamp, size, path = entry.split(' ', 2)
                size = int(size)
            except ValueError:
                continue
            missing_results.discard(path)
            if self._seen.get(path) == (stamp, size):
                continue
            target = self._target(path)
            if target is None or size > MAX_PULL_FILE or self._pulled + size > MAX_PULL_TOTAL:
                self.skipped += 1
                self._seen[path] = (stamp, size)  # not retried at every command
                continue
            try:
                data = self._box.files.read(f'{WORK}/{path}', format='bytes')
            except NotFoundException:  # deleted since the listing
                if path in result_paths:
                    missing_results.add(path)
                continue
            try:
                target.parent.mkdir(parents=True, exist_ok=True)
                part = target.with_name(target.name + '.part')  # so the viewer or a check never reads half a file
                try:
                    part.write_bytes(data)
                    os.replace(part, target)
                finally:
                    part.unlink(missing_ok=True)
            except (OSError, ValueError):  # a name Windows refuses, a file that became a folder, ...
                self.skipped += 1
            else:
                self._pulled += len(data)
                copied += 1
            self._seen[path] = (stamp, size)
        for path in missing_results.intersection(self._seen):
            (self._run_dir / path).unlink(missing_ok=True)
            del self._seen[path]
        return copied

    def _target(self, path):
        """Where a listed VM path goes in run_dir, or None if it is not a plain relative path under scratch/ or output/."""
        parts = path.split('/')
        if (parts[0] not in ('scratch', 'output') or len(parts) < 2 or any(p in ('', '.', '..') for p in parts) or ':' in path or '\\' in path
                or path.startswith('scratch/commands/')):  # the host's own record of the commands must not be overwritten
            return None
        target = self._run_dir / path
        try:
            return target if target.resolve().is_relative_to(self._run_dir.resolve()) else None
        except (OSError, ValueError):
            return None

    # --- running commands --------------------------------------------------------------------------

    def execute(self, command, *, timeout=None):
        # The agent may ask for any timeout; cap it so one command can't outlast the run's time limit.
        timeout = min(timeout or MAX_TIMEOUT, MAX_TIMEOUT)
        if getattr(self._local, 'tool', False):  # a file tool's own command: not part of the agent's record
            return self._run(command, timeout)
        script = self._run_dir / 'scratch' / 'commands' / f'{next(self._count):03d}.sh'
        script.parent.mkdir(parents=True, exist_ok=True)
        original, command = command, RUN_PATH.sub('', command)  # the record keeps what the agent wrote
        note = ''.join(f'# rewritten to run in the run folder: {line}\n' for line in command.split('\n')) if command != original else ''
        script.write_text(original + '\n' + note, encoding='utf-8')
        if note:
            self._log.event('path_rewrite', n=int(script.stem), command=original[:200], to=command[:200], paths=len(RUN_PATH.findall(original)))
        check = CHECK_COMMAND.match(command)
        # a host check is not a call to E2B: its time is `hostMs`, so it is not added to e2bCallsMs (its pull inside is)
        with self._span('execute', 'commands', 'hostMs' if check else 'durMs', n=int(script.stem), command=original[:200], hostCheck=bool(check) or None) as extra:
            result = self._check(check.group(2), timeout) if check else self._run(command, timeout)
            extra.update(exitCode=result.exit_code, timedOut=result.output.startswith('Error: Command timed out'))
        if not check:
            self._pull()
        return result

    def _run(self, command, timeout):
        # The SDK's timeout only drops the connection and leaves the command running in the VM, so `timeout` ends it there
        # (TERM, then KILL 2 s later; exit 124, with the output so far). The SDK's own limit is just a backstop.
        wrapped = f'timeout -k 2 {timeout} bash -c {shlex.quote(command)}'
        started = time.monotonic()
        try:
            done = self._box.commands.run(wrapped, cwd=WORK, envs=self._env, shell=SHELL, timeout=timeout + 15)
        except CommandExitException as failed:  # the SDK raises on a non-zero exit; the exception carries the output
            done = failed
        except (SandboxNotRunningException, SandboxUnreachableException):
            raise  # both are TimeoutExceptions: the VM is gone, which is not the command's timeout
        except TimeoutException:
            return _timed_out(timeout)
        # 124 (TERM) or 137 (the -k KILL) are the wrapper's only when the command ran its whole time; a command may exit 124 itself.
        if done.exit_code in (124, 137) and time.monotonic() - started >= timeout - 1:
            return _timed_out(timeout, _output(done.stdout, done.stderr, 0).output if done.stdout or done.stderr else '')
        return _output(done.stdout, done.stderr, done.exit_code)

    def _check(self, name, timeout):
        """kit/check*.py on the host, which has the pipeline's code, against the copy pulled so far."""
        with self._pull_lock:  # held while the check reads run_dir, so a pull never changes a file under it
            self._pull_locked()
            started = time.monotonic()
            try:
                done = subprocess.run([sys.executable, '-m', f'hazop_agent.harness.{CHECK_MODULES[name]}', str(self._run_dir)],
                                      capture_output=True, text=True, errors='replace', timeout=timeout)
            except subprocess.TimeoutExpired:
                self._log.event('host_check', name=name, hostMs=round((time.monotonic() - started) * 1000), timedOut=True)
                return _timed_out(timeout)
            self._log.event('host_check', name=name, hostMs=round((time.monotonic() - started) * 1000), exitCode=done.returncode)
        return _output(done.stdout, done.stderr, done.returncode)

    @contextmanager
    def _tool(self):
        self._local.tool = True
        try:
            yield
        finally:
            self._local.tool = False

    # --- file tools: translate paths in, strip the VM folder from what comes out ---------------------

    def _call(self, op, path, method, *args, **kwargs):
        with self._span('file_tool', 'fileToolCalls', op=op, path=path), self._tool():
            result = method(*args, **kwargs)
        for item in (getattr(result, 'entries', None) or []) + (getattr(result, 'matches', None) or []):
            item['path'] = self._virtual(item['path'])
        if getattr(result, 'path', None):
            result.path = self._virtual(result.path)
        if getattr(result, 'error', None):
            result.error = result.error.replace(WORK + '/', '/')
        return result

    def ls(self, path):
        return self._call('ls', path, super().ls, self._vm(path))

    def read(self, file_path, offset=0, limit=2000):
        fmt = IMAGE_FORMATS.get(os.path.splitext(file_path)[1].lower())
        if not fmt:
            return self._call('read', file_path, super().read, self._vm(file_path), offset, limit)
        with self._span('file_tool', 'fileToolCalls', op='read', path=file_path):
            return self._read_image(file_path, fmt)

    def _read_image(self, file_path, fmt):
        try:  # BaseSandbox.read would cap a binary file at 500 KiB; a render can be larger, so fetch it whole and scale it down
            size = self._box.files.get_info(self._vm(file_path)).size
            if size > MAX_IMAGE_BYTES:
                return ReadResult(error=f"File '{file_path}' is {size / 2**20:.0f} MiB, over the {MAX_IMAGE_BYTES // 2**20} MiB limit for reading an image: "
                                        'make a smaller copy in the VM (a crop or a lower dpi) and read that')
            raw = bytes(self._box.files.read(self._vm(file_path), format='bytes'))
        except NotFoundException:
            return ReadResult(error=f"File '{file_path}': file_not_found")
        return ReadResult(file_data=FileData(content=cap_image(base64.b64encode(raw).decode('ascii'), fmt), encoding='base64'))

    def _write_preflight(self, file_path):
        return None  # files.write creates the parent folders

    def write(self, file_path, content):
        return self._call('write', file_path, super().write, self._vm(file_path), content)

    def edit(self, file_path, old_string, new_string, replace_all=False):
        return self._call('edit', file_path, super().edit, self._vm(file_path), old_string, new_string, replace_all)

    def delete(self, file_path):
        return self._call('delete', file_path, super().delete, self._vm(file_path))

    def grep(self, pattern, path=None, glob=None, *, max_count=None):
        return self._call('grep', path or '/', super().grep, pattern, self._vm(path or '/'), glob, max_count=max_count)

    def glob(self, pattern, path=None):
        return self._call('glob', path or '/', super().glob, pattern, self._vm(path or '/'))

    # BaseSandbox's async versions call aexecute with untranslated paths; these run the methods above in a thread.
    als, aread, awrite, aedit, adelete, agrep, aglob = (BackendProtocol.als, BackendProtocol.aread, BackendProtocol.awrite,
                                                        BackendProtocol.aedit, BackendProtocol.adelete, BackendProtocol.agrep,
                                                        BackendProtocol.aglob)

    def _outside_tool(self, op, paths):
        """A span for a direct upload or download; none inside a file tool, which is already one span."""
        return nullcontext() if getattr(self._local, 'tool', False) else self._span('file_tool', 'fileToolCalls', op=op, path=paths[0] if paths else None, files=len(paths))

    def upload_files(self, files):
        with self._outside_tool('upload', [p for p, _ in files]):
            return self._upload(files)

    def _upload(self, files):
        out = []
        for path, data in files:
            try:
                self._box.files.write(self._vm(path), data)
                out.append(FileUploadResponse(path=path))
            except Exception as err:  # noqa: BLE001  # reason: the protocol wants a per-file error, not an exception
                out.append(FileUploadResponse(path=path, error=f'{type(err).__name__}: {err}'))
        return out

    def download_files(self, paths):
        with self._outside_tool('download', paths):
            return self._download(paths)

    def _download(self, paths):
        out = []
        for path in paths:
            try:
                out.append(FileDownloadResponse(path=path, content=bytes(self._box.files.read(self._vm(path), format='bytes'))))
            except NotFoundException:
                out.append(FileDownloadResponse(path=path, error='file_not_found'))
            except Exception as err:  # noqa: BLE001  # reason: as in upload_files
                out.append(FileDownloadResponse(path=path, error=f'{type(err).__name__}: {err}'))
        return out
