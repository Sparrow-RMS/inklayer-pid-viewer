import asyncio
import base64
import datetime
import json
import shlex
import subprocess
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pymupdf
import pytest
from deepagents.backends.protocol import BackendProtocol
from e2b import CommandExitException, FileNotFoundException, SandboxNotRunningException, TimeoutException
from fastapi.testclient import TestClient

from hazop_agent import harness_runner
from hazop_agent.harness import __main__ as harness_main
from hazop_agent.harness import e2b_shell
from hazop_agent.harness.e2b_shell import WORK, E2BShell
from hazop_agent.server import app

from .test_harness_runner import make_run, post, start_hanging


class FakeCommands:
    def __init__(self, box):
        self.box = box

    def run(self, cmd, background=None, envs=None, user=None, cwd=None, timeout=60, shell=None, **kw):
        sdk_timeout = timeout
        if cmd.startswith('timeout -k 2 '):  # the shell's own wrapper: record the command and the limit it was given
            _, _, _, limit, _, _, cmd = shlex.split(cmd)
            timeout = int(limit)
        self.box.calls.append({'cmd': cmd, 'cwd': cwd, 'envs': envs, 'timeout': timeout, 'sdk_timeout': sdk_timeout, 'shell': shell})
        self.box.log.append(cmd)
        if cmd.startswith('find scratch output'):
            lines = [f'{self.box.stamp[p]} {len(d)} {p[len(WORK) + 1:]}' for p, d in sorted(self.box.vm.items())
                     if p.startswith((f'{WORK}/scratch/', f'{WORK}/output/'))]
            return SimpleNamespace(stdout=''.join(f'{line}\0' for line in [*lines, *self.box.raw_listing]), stderr='', exit_code=0)
        result = self.box.on_run(cmd)
        if isinstance(result, Exception):
            raise result
        stdout, stderr, code = result
        if code:  # the real SDK raises on a non-zero exit
            raise CommandExitException(stdout=stdout, stderr=stderr, exit_code=code, error=None)
        return SimpleNamespace(stdout=stdout, stderr=stderr, exit_code=0)


class FakeFiles:
    def __init__(self, box):
        self.box = box

    def write(self, path, data):
        self.box.put(path, data)

    def write_files(self, entries):
        for e in entries:
            self.box.put(e['path'], e['data'])

    def get_info(self, path):
        if path not in self.box.vm:
            raise FileNotFoundException(path)
        return SimpleNamespace(size=len(self.box.vm[path]))

    def read(self, path, format='text'):
        assert format == 'bytes'
        self.box.reads.append(path)
        if path not in self.box.vm:
            raise FileNotFoundException(path)
        return bytearray(self.box.vm[path])


class FakeSandbox:
    """The slice of e2b.Sandbox the shell uses: a dict for the VM's files, and a record of every command."""
    instances = []
    create_args = {}
    default_run = staticmethod(lambda cmd: ('', '', 0))  # what an ordinary command prints: (stdout, stderr, exit code), or an exception to raise

    @classmethod
    def create(cls, **kw):
        cls.create_args = kw
        return cls()

    def __init__(self):
        FakeSandbox.instances.append(self)
        self.sandbox_id = f'sbx-{len(FakeSandbox.instances)}'
        self.vm, self.stamp, self.calls, self.reads, self.log, self.killed, self.clock = {}, {}, [], [], [], 0, iter(range(1, 10**6))
        self.commands, self.files = FakeCommands(self), FakeFiles(self)
        self.on_run = FakeSandbox.default_run
        self.raw_listing, self.timeouts = [], []  # listing entries a hostile VM adds, as `find` would print them; set_timeout calls

    def put(self, path, data):  # also how a test plays "the agent's script made a file in the VM"
        self.vm[path] = data.encode() if isinstance(data, str) else bytes(data)
        self.stamp[path] = next(self.clock)

    def get_info(self):
        return SimpleNamespace(cpu_count=2, memory_mb=512, sandbox_domain='e2b.test')

    def set_timeout(self, seconds):
        self.timeouts.append((seconds, len(self.log)))

    def kill(self):
        self.killed += 1


@pytest.fixture
def run_dir(tmp_path):
    d = tmp_path / 'B-20261215T000000Z'
    for sub in ('input', 'kit'):
        (d / sub).mkdir(parents=True)
    (d / 'TASK.md').write_text('task', encoding='utf-8')
    (d / 'REGION.md').write_text('region', encoding='utf-8')
    (d / 'input' / 'drawing.pdf').write_bytes(b'%PDF-1.7')
    (d / 'kit' / 'check.py').write_text('print("stub")', encoding='utf-8')
    return d


@pytest.fixture
def fake(monkeypatch):
    FakeSandbox.instances, FakeSandbox.create_args = [], {}
    monkeypatch.setattr(e2b_shell, 'Sandbox', FakeSandbox)
    monkeypatch.delenv('HARNESS_E2B_TEMPLATE', raising=False)
    return FakeSandbox


@pytest.fixture
def shell(fake, run_dir):
    return E2BShell(run_dir, network=True, minutes=10, packages=['pymupdf', 'numpy'])


def png(width, height):
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, width, height), False)
    pix.clear_with(255)
    return pix.tobytes('png')


# --- the two folders ----------------------------------------------------------------------------

def test_slash_is_the_run_folder_and_mapping_is_idempotent(shell):
    assert shell._vm('/scratch/a.png') == f'{WORK}/scratch/a.png' and shell._vm('scratch/a.png') == f'{WORK}/scratch/a.png'
    assert shell._vm('/') == f'{WORK}/' and shell._vm(WORK) == WORK
    assert shell._vm(shell._vm('/x/y')) == f'{WORK}/x/y'  # a path already in the VM is left alone
    assert shell._virtual(f'{WORK}/x/y') == '/x/y' and shell._virtual(WORK) == '/' and shell._virtual('/tmp/z') == '/tmp/z'
    assert shell._virtual(shell._vm('/x/y')) == '/x/y'
    assert shell._vm('/tmp/.deepagents_edit_ab_old') == '/tmp/.deepagents_edit_ab_old'  # BaseSandbox's big-edit temp files keep their names


def test_file_tools_send_vm_paths_and_return_run_folder_paths(shell):
    box = shell._box
    setup_commands = len(box.log)
    assert shell.write('/scratch/a.py', 'x = 1').path == '/scratch/a.py'
    assert box.vm[f'{WORK}/scratch/a.py'] == b'x = 1'
    assert len(box.log) == setup_commands  # no mkdir command: files.write makes the folders

    box.on_run = lambda cmd: (f'{{"path": "{WORK}/scratch", "is_dir": true}}\n{{"path": "{WORK}/a.txt", "is_dir": false}}\n', '', 0)
    assert [e['path'] for e in shell.ls('/').entries] == ['/scratch', '/a.txt']
    assert base64.b64encode(f'{WORK}/'.encode()).decode() in box.calls[-1]['cmd']  # the command asked for the VM folder

    box.on_run = lambda cmd: (f'{{"error": "path_not_found"}}\n', '', 0)
    assert shell.ls('/nope').error == "Path '/nope': path_not_found"  # the VM folder is not shown in errors

    box.on_run = lambda cmd: (json.dumps({'error': 'file_not_found'}), '', 0)
    assert shell.read('/input/x.txt').error == "File '/input/x.txt': file_not_found"
    assert base64.b64encode(f'{WORK}/input/x.txt'.encode()).decode() in box.calls[-1]['cmd']


def test_file_tools_are_not_recorded_or_pulled(shell, run_dir):
    shell.write('/scratch/a.py', 'x')
    shell._box.on_run = lambda cmd: ('{"error": "path_not_found"}', '', 0)
    shell.ls('/')
    assert not (run_dir / 'scratch' / 'commands').exists()
    assert not any(c.startswith('find ') for c in shell._box.log[1:])  # only setup's commands ran, no pull


async def test_async_file_tools_use_the_translating_methods(shell):
    assert type(shell).als is BackendProtocol.als and type(shell).aglob is BackendProtocol.aglob
    assert (await shell.awrite('/scratch/b.py', 'y')).path == '/scratch/b.py'
    assert shell._box.vm[f'{WORK}/scratch/b.py'] == b'y'
    shell._box.on_run = lambda cmd: (f'{{"path": "{WORK}/scratch/b.py", "is_dir": false}}\n', '', 0)
    assert [e['path'] for e in (await shell.als('/scratch')).entries] == ['/scratch/b.py']


def test_download_and_upload_files(shell):
    assert [r.error for r in shell.upload_files([('/scratch/a.bin', b'\x00\x01')])] == [None]
    assert shell.download_files(['/scratch/a.bin', '/scratch/none'])[0].content == b'\x00\x01'
    assert shell.download_files(['/scratch/none'])[0].error == 'file_not_found'


def test_png_reads_are_capped_like_the_local_backend(shell):
    shell._box.put(f'{WORK}/scratch/big.png', png(3200, 1000))
    data = shell.read('/scratch/big.png').file_data
    pix = pymupdf.Pixmap(base64.b64decode(data['content']))
    assert data['encoding'] == 'base64' and (pix.width, pix.height) == (1600, 500)
    assert shell.read('/scratch/none.png').error == "File '/scratch/none.png': file_not_found"


# --- commands ---------------------------------------------------------------------------------------

def test_execute_runs_in_the_run_folder_and_records_the_command(shell, run_dir):
    shell._box.on_run = lambda cmd: ('hello\n', '', 0)
    out = shell.execute('echo hello')
    assert (out.output, out.exit_code) == ('hello\n', 0)
    call = shell._box.calls[[c['cmd'] for c in shell._box.calls].index('echo hello')]
    assert call['cwd'] == WORK and call['shell'] == ['/bin/bash', '-c']
    assert call['envs']['PATH'].startswith(f'{WORK}/.venv/bin:') and call['envs']['TMPDIR'] == f'{WORK}/tmp'
    assert call['envs']['PYTHONIOENCODING'] == 'utf-8' and not [k for k in call['envs'] if 'KEY' in k or 'TOKEN' in k]
    shell.execute('echo two')
    assert (run_dir / 'scratch' / 'commands' / '001.sh').read_text(encoding='utf-8').strip() == 'echo hello'
    assert (run_dir / 'scratch' / 'commands' / '002.sh').read_text(encoding='utf-8').strip() == 'echo two'


def test_execute_caps_the_timeout(shell):
    def seen(**kw):
        shell.execute('true', **kw)
        return [c['timeout'] for c in shell._box.calls if c['cmd'] == 'true'][-1]
    assert seen() == 120 and seen(timeout=900) == 120 and seen(timeout=30) == 30


def test_execute_reports_exit_codes_stderr_and_timeouts(shell, monkeypatch):
    shell._box.on_run = lambda cmd: ('out\n', 'bad\n', 3)
    out = shell.execute('false')
    assert out.exit_code == 3 and out.output == 'out\n\n[stderr] bad\n\nExit code: 3'
    shell._box.on_run = lambda cmd: ('', '', 0)
    assert shell.execute('true').output == '<no output>'
    clock = [0]
    monkeypatch.setattr(e2b_shell, 'time', SimpleNamespace(monotonic=lambda: clock[0]))

    def ended_by_timeout(cmd):  # `timeout` in the VM ended the command, after its whole time
        clock[0] += 120
        return ('partial\n', '', 124)
    shell._box.on_run = ended_by_timeout
    out = shell.execute('sleep 999')
    assert out.exit_code == 124 and 'timed out after 120 seconds' in out.output and out.output.endswith('Output before the timeout:\npartial\n')
    assert [c['sdk_timeout'] for c in shell._box.calls if c['cmd'] == 'sleep 999'] == [135]  # the SDK's limit comes later
    shell._box.on_run = lambda cmd: TimeoutException('deadline')  # the backstop
    assert shell.execute('sleep 999').exit_code == 124
    shell._box.on_run = lambda cmd: SandboxNotRunningException('gone')
    with pytest.raises(SandboxNotRunningException):  # a dead VM is not a command timeout
        shell.execute('true')
    shell._box.on_run = lambda cmd: ('x' * 200000, '', 0)
    out = shell.execute('yes')
    assert out.truncated and len(out.output) < 100100


def test_pull_downloads_only_changed_files_under_scratch_and_output(shell, run_dir):
    box = shell._box
    box.put(f'{WORK}/scratch/a.png', b'one')
    box.put(f'{WORK}/output/entities.json', b'{}')
    box.put(f'{WORK}/other/skip.txt', b'x')
    box.reads.clear()
    shell.execute('true')
    assert (run_dir / 'scratch' / 'a.png').read_bytes() == b'one' and (run_dir / 'output' / 'entities.json').read_bytes() == b'{}'
    assert not (run_dir / 'other').exists() and sorted(box.reads) == [f'{WORK}/output/entities.json', f'{WORK}/scratch/a.png']
    assert "find scratch output -type f -printf '%T@ %s %p\\0'" in box.log
    box.reads.clear()
    shell.execute('true')
    assert box.reads == []  # nothing changed
    box.put(f'{WORK}/scratch/a.png', b'two!')
    shell.execute('true')
    assert box.reads == [f'{WORK}/scratch/a.png'] and (run_dir / 'scratch' / 'a.png').read_bytes() == b'two!'


def test_check_commands_run_on_the_host_after_a_pull(shell, run_dir, monkeypatch):
    box, argvs = shell._box, []

    def fake_run(argv, **kw):
        argvs.append(argv)
        box.log.append('HOST')
        return subprocess.CompletedProcess(argv, 1, stdout='1 error\n', stderr='')
    monkeypatch.setattr(e2b_shell.subprocess, 'run', fake_run)
    box.put(f'{WORK}/output/entities.json', b'{}')
    before = len(box.log)
    out = shell.execute('python kit/check.py')
    assert (out.exit_code, out.output) == (1, '1 error\n\nExit code: 1')
    assert argvs == [[sys.executable, '-m', 'hazop_agent.harness.check_entities', str(run_dir)]]
    assert (run_dir / 'output' / 'entities.json').read_bytes() == b'{}'  # pulled before the check read it
    assert box.log[before:] == ["find scratch output -type f -printf '%T@ %s %p\\0'", 'HOST']  # and nothing ran in the VM
    shell.execute('  python3 ./kit\\check_nodes.py  ')
    assert argvs[-1][2] == 'hazop_agent.harness.check_nodes'


@pytest.mark.parametrize('command', ['python kit/check.py | tail -5', 'python kit/check.py && echo ok', 'cd scratch; python kit/check.py',
                                     'python kit/check.py --x', 'python kit/render.py 0 0 1 1'])
def test_other_commands_run_in_the_vm(shell, monkeypatch, command):
    monkeypatch.setattr(e2b_shell.subprocess, 'run', lambda *a, **k: pytest.fail('ran on the host'))
    shell.execute(command)
    assert command in shell._box.log


def test_check_timeout_is_reported_as_124(shell, monkeypatch):
    def slow(argv, **kw):
        raise subprocess.TimeoutExpired(argv, kw['timeout'])
    monkeypatch.setattr(e2b_shell.subprocess, 'run', slow)
    assert shell.execute('python kit/check.py').exit_code == 124


# --- the VM's life -------------------------------------------------------------------------------------

def test_creates_a_vm_with_the_run_s_network_lifetime_and_files(fake, run_dir, capsys):
    shell = E2BShell(run_dir, network=False, minutes=10, packages=['pymupdf'])
    args = fake.create_args
    assert args['allow_internet_access'] is False and args['timeout'] == 10 * 60 + 600 and args['metadata'] == {'run': run_dir.name}
    assert args['template'] is None and shell.id == 'sbx-1'
    assert 'e2b sandbox: sbx-1' in capsys.readouterr().out
    vm = shell._box.vm
    assert vm[f'{WORK}/TASK.md'] == b'task' and vm[f'{WORK}/input/drawing.pdf'] == b'%PDF-1.7' and vm[f'{WORK}/kit/check.py'] == b'print("stub")'
    setup = shell._box.log[0]
    assert 'mkdir -p scratch output tmp' in setup and 'venv --system-site-packages .venv' in setup and 'pip install' not in setup  # offline: no pip
    assert FakeSandbox.create_args['allow_internet_access'] is False


def test_online_setup_installs_the_packages_and_template_comes_from_the_environment(fake, run_dir, monkeypatch):
    monkeypatch.setenv('HARNESS_E2B_TEMPLATE', 'pid-harness')
    shell = E2BShell(run_dir, network=True, minutes=10, packages=['pymupdf', 'opencv-python-headless'])
    assert fake.create_args['template'] == 'pid-harness' and fake.create_args['allow_internet_access'] is True
    assert '.venv/bin/python -m pip install --quiet pymupdf opencv-python-headless' in shell._box.log[1]


def test_a_failed_setup_kills_the_vm_and_raises(fake, run_dir, monkeypatch):
    monkeypatch.setattr(FakeSandbox, 'default_run', staticmethod(lambda cmd: ('', 'no venv', 1)))
    with pytest.raises(CommandExitException):
        E2BShell(run_dir, network=True, minutes=10, packages=['pymupdf'])
    assert fake.instances[0].killed == 1


def test_close_pulls_then_kills_once_and_never_raises(shell, run_dir):
    shell._box.put(f'{WORK}/scratch/late.png', b'late')
    shell.close()
    shell.close()
    assert (run_dir / 'scratch' / 'late.png').read_bytes() == b'late' and shell._box.killed == 1

    def boom(*a, **k):
        raise RuntimeError('network down')
    shell._closed = False
    shell._box.commands.run, shell._box.kill = boom, boom
    shell.close()  # no exception


def test_freeze_lists_the_venv_and_survives_a_dead_vm(shell):
    shell._box.on_run = lambda cmd: ('numpy==2.0\npymupdf==1.27\n\n', '', 0)
    assert shell.freeze() == ['numpy==2.0', 'pymupdf==1.27']
    shell._box.on_run = lambda cmd: SandboxNotRunningException('gone')
    assert shell.freeze() == []


def test_kill_sandbox_is_best_effort(monkeypatch):
    killed = []
    monkeypatch.setattr(e2b_shell, 'Sandbox', SimpleNamespace(kill=killed.append))
    e2b_shell.kill_sandbox('sbx-9')
    assert killed == ['sbx-9']

    def boom(sandbox_id):
        raise RuntimeError('offline')
    monkeypatch.setattr(e2b_shell, 'Sandbox', SimpleNamespace(kill=boom))
    e2b_shell.kill_sandbox('sbx-9')  # no exception


# --- the harness: prompts, kit stubs, guards ----------------------------------------------------------

def test_bash_prompts_on_a_windows_host(monkeypatch):
    task = (harness_main.HERE / 'TASK.md').read_text(encoding='utf-8')
    monkeypatch.setattr(harness_main.os, 'name', 'nt')
    assert harness_main.for_platform(task) == task  # the local Windows sandbox runs PowerShell
    vm = harness_main.for_platform(task + ' ' + harness_main.SYSTEM, bash=True)
    assert 'PowerShell' not in vm and 'kit\\' not in vm and 'scratch\\' not in vm and 'kit/check.py' in vm


def test_prepare_for_e2b_writes_kit_stubs_and_no_host_venv(tmp_path, monkeypatch):
    doc = pymupdf.open()
    doc.new_page(width=842, height=595)
    pdf = tmp_path / 'blank.pdf'
    doc.save(pdf)
    monkeypatch.setattr(harness_main.subprocess, 'run', lambda *a, **k: pytest.fail('built a host venv'))
    run = tmp_path / 'run'
    harness_main.prepare(run, pdf, 'B', 10, ['pymupdf'], e2b=True)
    monkeypatch.undo()
    for name in ('check.py', 'check_nodes.py'):
        stub = subprocess.run([sys.executable, str(run / 'kit' / name)], capture_output=True, text=True)
        assert stub.returncode == 2 and f'run `python kit/{name}` as a command on its own (no pipes or &&)' in stub.stdout
    assert 'pymupdf' in (run / 'kit' / 'render.py').read_text(encoding='utf-8') and not (run / '.venv').exists()
    task = (run / 'TASK.md').read_text(encoding='utf-8')
    assert 'PowerShell' not in task and 'kit/check.py' in task and '{minutes}' not in task


def test_guards_stop_before_anything_is_created(tmp_path, monkeypatch):
    monkeypatch.setattr(harness_main.cli, '_load_env', lambda: None)
    monkeypatch.setenv('OPENAI_API_KEY', 'sk-test')
    monkeypatch.delenv('HARNESS_E2B_TEMPLATE', raising=False)
    pdf = tmp_path / 'd.pdf'
    pdf.write_bytes(b'%PDF')

    def run(*flags, sandbox='e2b'):
        monkeypatch.setenv('HARNESS_SANDBOX', sandbox)
        with pytest.raises(SystemExit) as stop:
            harness_main.main([str(pdf), '--variant', 'B', *flags])
        return str(stop.value)
    assert 'at most 50' in run('--minutes', '51')
    assert 'HARNESS_E2B_TEMPLATE' in run('--offline')
    assert 'local or e2b' in run(sandbox='docker')
    assert not (tmp_path / 'runs').exists()



# --- what a hostile or odd VM can make _pull do -----------------------------------------------------------

def test_a_command_that_exits_124_itself_is_not_a_timeout(shell, monkeypatch):
    clock = [0]
    monkeypatch.setattr(e2b_shell, 'time', SimpleNamespace(monotonic=lambda: clock[0]))
    shell._box.on_run = lambda cmd: ('', 'mine\n', 124)  # no time passed: the command chose this code
    out = shell.execute('exit 124')
    assert out.exit_code == 124 and 'timed out' not in out.output and out.output.endswith('Exit code: 124')

    def killed_after_the_limit(cmd):
        clock[0] += 31
        return ('', '', 137)  # the wrapper's `-k` KILL
    shell._box.on_run = killed_after_the_limit
    assert 'timed out after 30 seconds' in shell.execute('sleep 99', timeout=30).output
    shell._box.on_run = lambda cmd: ('', '', 137)
    assert 'timed out' not in shell.execute('kill -9 $$').output


def test_pull_never_writes_outside_the_run_folder(shell, run_dir):
    box = shell._box
    (run_dir / 'scratch' / 'commands').mkdir(parents=True)
    (run_dir / 'scratch' / 'commands' / '001.sh').write_text('host record', encoding='utf-8')
    box.put(f'{WORK}/scratch/commands/001.sh', 'evil')  # the host's own record of the commands
    box.put(f'{WORK}/scratch/a\n1 2 ../x/y/z.bat', 'newline in a name')  # one NUL entry, not two lines
    box.raw_listing = ['1 2 ../x/y/z.bat', '1 2 /abs/z.bat', '1 2 scratch/../../z.bat', '1 2 output/..', '1 2 other/z.bat', '1 2 scratch//z.bat',
                       '1 2 scratch/./z.bat', '1 2 scratch\\..\\z.bat', '1 2 scratch/a:b', '1 2 outputs/z.bat', '1 2 scratch', 'junk', 'x y z', '1 two scratch/z.bat']
    box.reads.clear()
    shell.execute('true')
    assert [p.name for p in run_dir.parent.iterdir()] == [run_dir.name]  # nothing beside the run folder
    assert not [p for p in run_dir.parent.rglob('*') if p.name.endswith('z.bat')]
    assert (run_dir / 'scratch' / 'commands' / '001.sh').read_text(encoding='utf-8').strip() == 'true'  # the command recorded by execute, not 'evil'
    assert box.reads in ([], [f'{WORK}/scratch/a\n1 2 ../x/y/z.bat'])  # only the real file may be read, and a host that refuses its name skips it
    assert shell.skipped >= 11


def test_pull_skips_files_the_host_cannot_store_and_goes_on(shell, run_dir):
    box = shell._box
    (run_dir / 'scratch' / 'is_a_folder').mkdir(parents=True)  # the VM's file of that name cannot replace a folder here
    (run_dir / 'scratch' / 'was_a_file').write_text('x', encoding='utf-8')  # and this name was a file here
    box.put(f'{WORK}/scratch/is_a_folder', 'f')
    box.put(f'{WORK}/scratch/was_a_file/inner.txt', 'f')
    box.put(f'{WORK}/scratch/what?.txt', 'illegal on Windows')
    box.put(f'{WORK}/scratch/trailing.', 'dot')
    box.put(f'{WORK}/scratch/zz.png', 'fine')
    out = shell.execute('true')
    assert out.exit_code == 0 and (run_dir / 'scratch' / 'zz.png').read_bytes() == b'fine'
    assert shell.skipped >= 2
    box.reads.clear()
    shell.execute('true')
    assert box.reads == []  # a skipped file is not fetched again at every command
    assert not list((run_dir / 'scratch').rglob('*.part'))


def test_a_dead_vm_still_ends_the_pull(shell):
    shell._box.on_run = lambda cmd: SandboxNotRunningException('gone')
    shell._box.commands.run = lambda *a, **k: (_ for _ in ()).throw(SandboxNotRunningException('gone'))
    with pytest.raises(SandboxNotRunningException):
        shell.execute('true')


def test_pull_size_limits(shell, run_dir, monkeypatch):
    monkeypatch.setattr(e2b_shell, 'MAX_PULL_FILE', 10)
    monkeypatch.setattr(e2b_shell, 'MAX_PULL_TOTAL', 15)
    box = shell._box
    box.put(f'{WORK}/scratch/a_big.bin', b'x' * 11)
    box.put(f'{WORK}/scratch/b.bin', b'y' * 8)
    box.put(f'{WORK}/scratch/c.bin', b'z' * 8)  # 8 + 8 would pass the run's total
    box.reads.clear()
    shell.execute('true')
    assert box.reads == [f'{WORK}/scratch/b.bin'] and shell.skipped == 2
    assert [p.name for p in (run_dir / 'scratch').glob('*.bin')] == ['b.bin']


def test_png_over_the_limit_is_refused_without_downloading(shell, monkeypatch):
    monkeypatch.setattr(e2b_shell, 'MAX_IMAGE_BYTES', 100)
    shell._box.put(f'{WORK}/scratch/huge.png', png(2000, 2000))
    shell._box.reads.clear()
    error = shell.read('/scratch/huge.png').error
    assert "File '/scratch/huge.png'" in error and 'MiB limit' in error and 'smaller copy' in error
    assert shell._box.reads == []


def test_pull_writes_atomically(shell, run_dir, monkeypatch):
    shell._box.put(f'{WORK}/scratch/a.png', b'one')

    def refuse(src, dst):
        raise PermissionError('in use')
    monkeypatch.setattr(e2b_shell.os, 'replace', refuse)
    shell.execute('true')  # a viewer holding the file open must not fail the command
    assert not (run_dir / 'scratch' / 'a.png').exists() and not list((run_dir / 'scratch').glob('*.part')) and shell.skipped == 1


def test_check_holds_the_pull_lock_while_it_reads_the_run_folder(shell, monkeypatch):
    held = []

    def fake_run(argv, **kw):
        held.append(shell._pull_lock.locked())
        return subprocess.CompletedProcess(argv, 0, stdout='ok', stderr='')
    monkeypatch.setattr(e2b_shell.subprocess, 'run', fake_run)
    shell.execute('python kit/check.py')
    assert held == [True] and not shell._pull_lock.locked()


# --- the VM's lifetime and what run.json learns about it -------------------------------------------------------

def test_lifetime_counts_from_after_setup(fake, run_dir):
    shell = E2BShell(run_dir, network=True, minutes=10, packages=['pymupdf'])
    assert shell._box.timeouts == [(10 * 60 + 600, 2)]  # after the venv and pip commands, in seconds from now


def test_a_failed_setup_does_not_extend_the_lifetime(fake, run_dir, monkeypatch):
    monkeypatch.setattr(FakeSandbox, 'default_run', staticmethod(lambda cmd: ('', 'no venv', 1)))
    with pytest.raises(CommandExitException):
        E2BShell(run_dir, network=True, minutes=10, packages=['pymupdf'])
    assert fake.instances[0].timeouts == []


def test_close_records_whether_the_final_pull_worked(shell, fake, run_dir):
    assert shell.final_pull_ok is False
    shell.close()
    assert shell.final_pull_ok is True and not shell.freeze_failed
    second = E2BShell(run_dir, network=True, minutes=10, packages=['pymupdf'])
    second._box.commands.run = lambda *a, **k: (_ for _ in ()).throw(SandboxNotRunningException('gone'))
    second.freeze()
    second.close()
    assert second.final_pull_ok is False and second.freeze_failed is True and second._box.killed == 1



# --- the sandbox's own record: trace/sandbox.jsonl, run.json's timing and cost, the credit ledger -----------------

def events_of(run_dir):
    return [json.loads(line) for line in (run_dir / 'trace' / 'sandbox.jsonl').read_text(encoding='utf-8').splitlines()]


def test_every_sandbox_event_is_logged_with_a_timestamp(shell, run_dir, monkeypatch):
    monkeypatch.setattr(e2b_shell.subprocess, 'run', lambda argv, **kw: subprocess.CompletedProcess(argv, 1, stdout='1 error', stderr=''))
    shell.write('/scratch/a.py', 'x')
    shell.execute('echo ' + 'x' * 300)
    shell._box.on_run = lambda cmd: ('', '', 3)
    shell.execute('false')
    shell.execute('python kit/check.py')
    shell.close()
    log = events_of(run_dir)
    by = {}
    for e in log:
        datetime.datetime.fromisoformat(e['ts'])  # ISO, and it has the UTC offset
        assert e['ts'].endswith('+00:00')
        by.setdefault(e['event'], []).append(e)
    assert [e['event'] for e in log[:7]] == ['sandbox_created', 'sandbox_info', 'setup_upload', 'setup_venv', 'setup_pip', 'set_timeout', 'file_tool']
    assert by['sandbox_created'][0]['template'] == 'default' and by['sandbox_created'][0]['network'] is True and 'durMs' in by['sandbox_created'][0]
    assert (by['sandbox_info'][0]['cpu'], by['sandbox_info'][0]['memoryMb'], by['sandbox_info'][0]['domain']) == (2, 512, 'e2b.test')
    assert by['setup_upload'][0]['files'] == 4 and by['setup_upload'][0]['bytes'] > 0 and by['setup_pip'][0]['packages'] == ['pymupdf', 'numpy']
    assert by['set_timeout'][0]['seconds'] == 10 * 60 + 600
    assert (by['file_tool'][0]['op'], by['file_tool'][0]['path']) == ('write', '/scratch/a.py')
    first, second, check = by['execute']
    assert (first['n'], first['exitCode'], first['timedOut']) == (1, 0, False) and len(first['command']) == 200 and 'durMs' in first
    assert (second['n'], second['exitCode']) == (2, 3) and check['hostCheck'] is True and check['exitCode'] == 1 and 'durMs' not in check
    assert by['host_check'][0]['name'] == 'check' and by['host_check'][0]['exitCode'] == 1 and 'hostMs' in by['host_check'][0]
    assert all({'files', 'bytes', 'skipped', 'durMs'} <= set(p) for p in by['pull'])
    assert by['close'][0]['finalPullOk'] is True and 'durMs' in by['sandbox_killed'][0]


def test_a_timed_out_command_is_logged_as_timed_out(shell, run_dir):
    shell._box.on_run = lambda cmd: TimeoutException('deadline')
    shell.execute('sleep 999')
    assert [e['timedOut'] for e in events_of(run_dir) if e['event'] == 'execute'] == [True]


def test_file_tools_are_logged_once_each_and_count_apart_from_commands(shell, run_dir):
    shell.write('/scratch/a.py', 'x')  # BaseSandbox.write uploads inside: that is not a second call
    shell._box.on_run = lambda cmd: ('{"error": "path_not_found"}', '', 0)
    shell.ls('/')
    shell.upload_files([('/scratch/b.bin', b'1')])
    shell.download_files(['/scratch/b.bin'])
    shell.execute('true')
    ops = [e['op'] for e in events_of(run_dir) if e['event'] == 'file_tool']
    assert ops == ['write', 'ls', 'upload', 'download']
    totals = shell.summary()
    assert (totals['commands'], totals['fileToolCalls'], totals['pulls']) == (1, 4, 1)


def test_logging_is_thread_safe_and_never_raises(tmp_path):
    log = e2b_shell.SandboxLog(tmp_path / 'trace' / 'sandbox.jsonl')
    threads = [threading.Thread(target=lambda i=i: [log.event('x', 'commands', n=i, durMs=2, note='é' * 50) for _ in range(50)]) for i in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    lines = (tmp_path / 'trace' / 'sandbox.jsonl').read_text(encoding='utf-8').splitlines()
    assert len(lines) == 400 and all(json.loads(line)['event'] == 'x' for line in lines)
    assert log.totals['commands'] == 400 and log.totals['e2bCallsMs'] == 800
    (tmp_path / 'afile').write_text('x', encoding='utf-8')
    broken = e2b_shell.SandboxLog(tmp_path / 'afile' / 'sandbox.jsonl')  # cannot be created: the call must still return
    broken.event('x', 'commands', durMs=5, bad=object())
    assert broken.totals['commands'] == 1


def test_the_vm_size_comes_from_the_sdk_or_falls_back_to_the_default_template(fake, run_dir, monkeypatch):
    monkeypatch.setattr(FakeSandbox, 'get_info', lambda self: SimpleNamespace(cpu_count=4, memory_mb=2048, sandbox_domain=None))
    big = E2BShell(run_dir, network=True, minutes=1, packages=['pymupdf'])
    assert (big.cpu, big.memory_mb) == (4, 2048)
    monkeypatch.setattr(FakeSandbox, 'get_info', lambda self: (_ for _ in ()).throw(RuntimeError('no info')))
    guessed = E2BShell(run_dir, network=True, minutes=1, packages=['pymupdf'])
    assert (guessed.cpu, guessed.memory_mb) == (2, 512)
    assert [e for e in events_of(run_dir) if e['event'] == 'sandbox_info'][-1]['assumed'] is True


def test_cost_estimate_uses_the_published_rates():
    assert e2b_shell.e2b_usd(3600) == pytest.approx(3600 * (2 * 0.000014 + 0.5 * 0.0000045), abs=1e-6)  # default 2 vCPU, 512 MiB
    assert e2b_shell.e2b_usd(100, cpu=4, memory_mb=2048) == pytest.approx(100 * (4 * 0.000014 + 2 * 0.0000045), abs=1e-6)


def test_summary_counts_from_create_to_kill(shell):
    shell._box.on_run = lambda cmd: (time.sleep(0.03), ('', '', 0))[1]  # a call that takes measurable time
    shell.execute('true')
    assert shell.summary()['sandboxSeconds'] >= 0 and shell.summary()['sandboxSetupSeconds'] is not None
    shell.close()
    done = shell.summary()
    assert done['e2bUsd'] == e2b_shell.e2b_usd(done['sandboxSeconds'], 2, 512) and done['e2bCallsMs'] > 0 and shell.summary() == done  # fixed once killed


def test_keys_in_the_environment_never_reach_the_log(shell, run_dir, monkeypatch):
    monkeypatch.setenv('E2B_API_KEY', 'e2b_fake_key_0123456789')
    shell.execute('echo e2b_fake_key_0123456789')
    log = (run_dir / 'trace' / 'sandbox.jsonl').read_text(encoding='utf-8')
    assert 'e2b_fake_key_0123456789' not in log and '***' in log


def test_ledger_adds_up_and_survives_damage(tmp_path):
    path = tmp_path / 'harness-runs' / 'e2b-ledger.jsonl'
    assert e2b_shell.ledger_spent(path) == 0
    e2b_shell.ledger_append(path, {'run': 'a', 'e2bUsd': 1.5})
    e2b_shell.ledger_append(path, {'run': 'b', 'e2bUsd': 2.25})
    with open(path, 'a', encoding='utf-8') as f:
        f.write('not json\n[1]\n{"e2bUsd": null}\n')
    assert e2b_shell.ledger_spent(path) == 3.75
    (tmp_path / 'afile').write_text('x', encoding='utf-8')
    e2b_shell.ledger_append(tmp_path / 'afile' / 'x' / 'l.jsonl', {})  # a path that cannot be made: no error


def test_timing_and_cost_for_local_and_e2b_runs(shell, tmp_path):
    record = {'costUsd': 0.4, 'wallSeconds': 30.0}
    timing, cost = harness_main.timing_and_cost(record, None, 1000.0, 1010.0, 1050.0)
    assert (timing['startedAt'], timing['wallSeconds'], timing['setupSeconds'], timing['agentSeconds'], timing['sandboxSeconds'], timing['commands']) == (
        '1970-01-01T00:16:40+00:00', 50.0, 10.0, 30.0, None, None)
    assert (cost['modelUsd'], cost['e2bUsd'], cost['totalUsd'], cost['e2bSpentUsdTotal']) == (0.4, 0, 0.4, None)
    shell._box.on_run = lambda cmd: (time.sleep(0.03), ('', '', 0))[1]
    shell.execute('true')
    shell.close()
    ledger = tmp_path / 'e2b-ledger.jsonl'
    e2b_shell.ledger_append(ledger, {'e2bUsd': 3.0})
    e2b_shell.ledger_append(ledger, {'e2bUsd': shell.summary()['e2bUsd']})
    timing, cost = harness_main.timing_and_cost(record, shell, 1000.0, 1010.0, 1050.0, ledger)
    assert timing['sandboxSeconds'] == shell.summary()['sandboxSeconds'] and timing['commands'] == 1 and timing['pulls'] >= 2 and timing['e2bCallsMs'] > 0
    assert cost['e2bUsd'] == shell.summary()['e2bUsd'] and cost['totalUsd'] == round(0.4 + cost['e2bUsd'], 4) and cost['e2bBasis'] == e2b_shell.E2B_BASIS
    assert cost['e2bSpentUsdTotal'] == round(3.0 + cost['e2bUsd'], 6) and cost['e2bCreditRemainingEstimateUsd'] == round(100 - cost['e2bSpentUsdTotal'], 4)


def run_main(tmp_path, monkeypatch, fake, agent):
    """The harness's main() with the model, the PDF work and the assembly stubbed out, on the fake VM."""
    fake_key, ledger = 'e2b_fake_key_0123456789', tmp_path / 'harness-runs' / 'e2b-ledger.jsonl'
    for name, value in (('OPENAI_API_KEY', 'sk-fake-openai-0123456789'), ('E2B_API_KEY', fake_key), ('HARNESS_SANDBOX', 'e2b'), ('HARNESS_LEDGER', str(ledger))):
        monkeypatch.setenv(name, value)
    pdf = tmp_path / 'd.pdf'
    pdf.write_bytes(b'%PDF')

    def prepare(run, *a, **k):
        for sub in ('input', 'kit', 'trace', 'scratch', 'output'):
            (run / sub).mkdir(parents=True)
        (run / 'TASK.md').write_text('task', encoding='utf-8')
        (run / 'REGION.md').write_text('region', encoding='utf-8')
    for name, value in (('prepare', prepare), ('run_agent', agent), ('assemble', lambda *a: {'status': 'stub'}), ('check_langsmith', lambda *a: {}),
                        ('_load_env', None)):
        monkeypatch.setattr(harness_main.cli if name == '_load_env' else harness_main, name, value or (lambda: None))
    try:
        harness_main.main([str(pdf), '--variant', 'B'])
    finally:
        run_dir = next((tmp_path / 'runs').glob('B-*'))
    return run_dir, ledger, fake_key


def test_main_records_timing_cost_ledger_and_no_keys(tmp_path, monkeypatch, fake):
    def agent(run, args, shell):
        shell.execute('echo hi')
        shell.write('/output/entities.json', '{}')
        return {'runId': 'r1', 'stopReason': 'finished', 'error': None, 'usage': {}, 'costUsd': 0.5}
    run_dir, ledger, key = run_main(tmp_path, monkeypatch, fake, agent)
    rec = json.loads((run_dir / 'run.json').read_text(encoding='utf-8'))
    assert rec['sandbox'] == {'kind': 'e2b', 'id': 'sbx-1', 'finalPull': 'ok', 'freeze': 'ok'}
    assert rec['timing']['commands'] == 1 and rec['timing']['fileToolCalls'] == 1 and rec['timing']['sandboxSeconds'] is not None
    assert rec['timing']['wallSeconds'] >= rec['timing']['agentSeconds'] >= 0 and rec['timing']['startedAt'] <= rec['timing']['endedAt']
    lines = [json.loads(x) for x in ledger.read_text(encoding='utf-8').splitlines()]
    assert len(lines) == 1 and lines[0]['sandboxId'] == 'sbx-1' and lines[0]['runId'] == 'r1' and lines[0]['modelUsd'] == 0.5 and lines[0]['run'] == run_dir.name
    assert rec['cost']['modelUsd'] == 0.5 and rec['cost']['e2bUsd'] == lines[0]['e2bUsd'] and rec['cost']['e2bSpentUsdTotal'] == lines[0]['e2bUsd']
    assert rec['cost']['e2bCreditRemainingEstimateUsd'] == round(100 - lines[0]['e2bUsd'], 4)
    assert (run_dir / 'output' / 'entities.json').read_text(encoding='utf-8') == '{}' and fake.instances[0].killed == 1
    for f in run_dir.rglob('*'):  # the trace, run.json and everything else main wrote: no key, whatever its name
        if f.is_file():
            text = f.read_bytes().decode('utf-8', 'replace')
            assert key not in text and 'sk-fake-openai-0123456789' not in text, f


def test_main_writes_the_ledger_line_and_kills_the_vm_when_the_agent_crashes(tmp_path, monkeypatch, fake):
    def agent(run, args, shell):
        raise RuntimeError('model down')
    with pytest.raises(RuntimeError):
        run_main(tmp_path, monkeypatch, fake, agent)
    assert fake.instances[0].killed == 1
    assert len((tmp_path / 'harness-runs' / 'e2b-ledger.jsonl').read_text(encoding='utf-8').splitlines()) == 1



# --- `/scratch/x` in a shell command: the shell's `/` is the VM root, the file tools' `/` is the run folder ------------------

def test_shell_commands_with_run_folder_paths_are_rewritten_and_the_original_is_recorded(shell, run_dir):
    command = 'mkdir -p /scratch/regions && python /kit/render.py 0 0 1 1 --out=/scratch/a.png; cat "/input/page.json" /TASK.md'
    shell.execute(command)
    ran = [c['cmd'] for c in shell._box.calls if 'render.py' in c['cmd']]
    assert ran == ['mkdir -p scratch/regions && python kit/render.py 0 0 1 1 --out=scratch/a.png; cat "input/page.json" TASK.md']
    record = (run_dir / 'scratch' / 'commands' / '001.sh').read_text(encoding='utf-8')
    assert record.startswith(command + '\n') and record.endswith(f'# rewritten to run in the run folder: {ran[0]}\n')
    event = next(e for e in events_of(run_dir) if e['event'] == 'path_rewrite')
    assert event['n'] == 1 and event['command'] == command and event['to'] == ran[0] and event['paths'] == 5
    assert next(e for e in events_of(run_dir) if e['event'] == 'execute')['command'] == command  # logged as the agent wrote it


@pytest.mark.parametrize('command', ['/usr/bin/env python3 -V', 'ls /home/user/run/scratch/x', 'cat /tmp/.deepagents_edit_ab_old', 'echo a/scratch/x',
                                     'ls /scratchy /outputs', 'python scratch/a.py'])
def test_other_paths_are_left_alone(shell, run_dir, command):
    shell.execute(command)
    assert [c['cmd'] for c in shell._box.calls if c['cmd'] == command] == [command]
    assert (run_dir / 'scratch' / 'commands' / '001.sh').read_text(encoding='utf-8') == command + '\n'
    assert not [e for e in events_of(run_dir) if e['event'] == 'path_rewrite']


def test_a_check_with_a_leading_slash_still_runs_on_the_host(shell, monkeypatch):
    ran = []
    monkeypatch.setattr(e2b_shell.subprocess, 'run', lambda argv, **kw: ran.append(argv) or subprocess.CompletedProcess(argv, 0, stdout='', stderr=''))
    shell.execute('python /kit/check.py')
    assert ran and ran[0][2] == 'hazop_agent.harness.check_entities' and 'python /kit/check.py' not in shell._box.log


def test_file_tool_commands_are_never_rewritten(shell):
    shell._box.on_run = lambda cmd: ('{"error": "path_not_found"}', '', 0)
    shell.ls('/scratch')  # BaseSandbox's own command holds base64, but a large edit's names must stay too
    assert not [c for c in shell._box.calls if 'path_rewrite' in c['cmd']]


def test_prompts_say_how_to_write_paths_only_for_an_e2b_run(monkeypatch):
    task = (harness_main.HERE / 'TASK.md').read_text(encoding='utf-8')
    region = (harness_main.HERE / 'REGION.md').read_text(encoding='utf-8')
    for text in (task, region):
        monkeypatch.setattr(harness_main.os, 'name', 'nt')
        assert harness_main.E2B_PATHS not in harness_main.for_platform(text, bash=True)  # a local Linux run is not changed
        assert harness_main.for_platform(text) == text  # nor Windows
        vm = harness_main.for_platform(text, e2b=True)  # even on a Windows host
        assert harness_main.E2B_PATHS in vm and 'never a leading slash' in vm and 'PowerShell' not in vm
        assert vm.count(harness_main.E2B_PATHS) == 1
        monkeypatch.setattr(harness_main.os, 'name', 'posix')
        assert harness_main.E2B_PATHS not in harness_main.for_platform(text)


def test_the_system_prompt_and_langsmith_setup_of_an_e2b_run(tmp_path, monkeypatch, shell, run_dir):
    import deepagents
    import langchain_openai
    seen, hid = {}, []
    class FakeAgent:
        def stream(self, *a, **k):
            return iter(())
    monkeypatch.setattr(deepagents, 'create_deep_agent', lambda **kw: seen.update(kw) or FakeAgent())
    monkeypatch.setattr(langchain_openai, 'ChatOpenAI', lambda **kw: object())
    monkeypatch.setattr(harness_main, 'hide_images_in_langsmith', lambda: hid.append(1))
    args = SimpleNamespace(model='gpt-6-luna', effort='low', variant='B', minutes=1, max_usd=1, pdf=Path('d.pdf'))
    harness_main.run_agent(run_dir, args, shell)
    assert harness_main.E2B_PATHS in seen['system_prompt'] and 'kit/check.py' in seen['system_prompt'] and seen['backend'] is shell and hid == [1]


# --- the app: following and stopping a run's VM -------------------------------------------------------

def test_runner_stores_the_sandbox_id_and_cancel_kills_the_vm(jobs_dir, monkeypatch):
    killed = []
    monkeypatch.setattr(e2b_shell, 'kill_sandbox', killed.append)
    monkeypatch.setenv('FAKE_HARNESS_SANDBOX', '1')
    with TestClient(app) as client:
        run_id, t, out = start_hanging(client, monkeypatch)
        end = time.time() + 10
        while time.time() < end and not harness_runner.RUNS[run_id].get('sandboxId'):
            time.sleep(0.1)
        assert harness_runner.RUNS[run_id]['sandboxId'] == 'sbx-test'
        assert client.post(f'/agent/harness/runs/{run_id}/cancel').json() == {'status': 'cancelled'}
        t.join(20)
    assert killed == ['sbx-test']
    status = next((jobs_dir / 'harness-runs').glob(f'*/{run_id}.status.json'))
    assert json.loads(status.read_text(encoding='utf-8'))['sandboxId'] == 'sbx-test'
    # what the harness printed is kept in the run folder too, after a cancel, and it was told where the credit ledger is
    log = (Path(harness_runner.RUNS[run_id]['runDir']) / 'trace' / 'stdout.log').read_text(encoding='utf-8')
    ledger = jobs_dir / 'harness-runs' / 'e2b-ledger.jsonl'
    assert 'run folder:' in log and 'e2b sandbox: sbx-test' in log and f'ledger: {ledger}' in log
    # a killed harness cannot write its own ledger line, so the app writes an estimated one
    line = json.loads(ledger.read_text(encoding='utf-8').splitlines()[-1])
    assert line['appRunId'] == run_id and line['sandboxId'] == 'sbx-test' and line['estimated'] is True and line['e2bUsd'] >= 0


def test_failed_run_keeps_its_stdout_in_the_run_folder(jobs_dir, monkeypatch):
    monkeypatch.setenv('HARNESS_COMMAND', f'{sys.executable} {harness_runner.AGENT_ROOT / "tests" / "fixtures" / "fake_trace_harness.py"}')
    monkeypatch.delenv('FAKE_HARNESS_HANG', raising=False)
    harness_runner.RUNS.clear()
    with TestClient(app) as client:
        events = [json.loads(x) for x in post(client).text.splitlines() if x]
    assert events[-1]['type'] == 'error'
    run_dir = Path(next(iter(harness_runner.RUNS.values()))['runDir'])
    assert 'run folder:' in (run_dir / 'trace' / 'stdout.log').read_text(encoding='utf-8')


def test_status_and_trace_routes_carry_timing_and_cost_once_run_json_exists(jobs_dir, monkeypatch):
    run_dir = make_run(jobs_dir, trace_lines=[])
    st = json.loads(next((jobs_dir / 'harness-runs' / 'k').glob('*.status.json')).read_text(encoding='utf-8'))
    assert 'timing' not in harness_runner._public(st) and 'cost' not in harness_runner._public(st)  # no run.json yet: the old shape
    (run_dir / 'run.json').write_text(json.dumps({'timing': {'wallSeconds': 5}, 'cost': {'totalUsd': 0.1}, 'settings': {'secret': 'x'}}), encoding='utf-8')
    public = harness_runner._public(st)
    assert public['timing'] == {'wallSeconds': 5} and public['cost'] == {'totalUsd': 0.1} and 'settings' not in public and public['runId'] == 'abc123abc123'
    with TestClient(app) as client:
        body = client.get('/agent/harness/runs/abc123abc123/trace').json()
        assert body['timing'] == {'wallSeconds': 5} and body['cost'] == {'totalUsd': 0.1} and body['status'] == 'done'
        assert client.get('/agent/harness/runs/abc123abc123').json()['cost'] == {'totalUsd': 0.1}


def test_runner_without_a_vm_does_not_touch_e2b(jobs_dir, monkeypatch):
    monkeypatch.setattr(e2b_shell, 'kill_sandbox', lambda sandbox_id: pytest.fail('no VM was started'))
    monkeypatch.delenv('FAKE_HARNESS_SANDBOX', raising=False)
    with TestClient(app) as client:
        run_id, t, out = start_hanging(client, monkeypatch)
        assert client.post(f'/agent/harness/runs/{run_id}/cancel').json() == {'status': 'cancelled'}
        t.join(20)
