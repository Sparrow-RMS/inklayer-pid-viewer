import base64

import pymupdf

from hazop_agent.harness.sandbox import MAX_IMAGE_PX, cap_image


def png(width, height):
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, width, height), False)
    pix.clear_with(255)
    return base64.b64encode(pix.tobytes('png')).decode('ascii')


def size(b64):
    pix = pymupdf.Pixmap(base64.b64decode(b64))
    return pix.width, pix.height


def test_large_images_are_capped_on_the_long_side_keeping_their_shape():
    assert size(cap_image(png(3200, 1000), 'png')) == (MAX_IMAGE_PX, 500)
    assert size(cap_image(png(900, 2400), 'png')) == (600, MAX_IMAGE_PX)


def test_images_within_the_cap_are_passed_through_unchanged():
    small = png(1600, 1200)
    assert cap_image(small, 'png') is small


# --- the Linux sandbox (bubblewrap) ----------------------------------------------------------

import os
import shutil
import sys

import pytest

from hazop_agent.harness import __main__ as harness_main
from hazop_agent.harness.sandbox import SandboxedShell, bwrap_command, landlock_command, host_python_paths, linux_env


def _cmd(network, **kw):
    return bwrap_command('/usr/bin/bwrap', '/run/x', '/run/x/scratch/commands/001.sh', linux_env('/run/x'), network,
                         exists=lambda p: True, islink=lambda p: p in ('/bin', '/lib'), readlink=lambda p: 'usr' + p, **kw)


def test_bwrap_command_writes_only_in_the_run_folder_and_hides_the_rest():
    argv = _cmd(False, host_paths=['/srv/agent/.venv', '/srv/agent/src'])
    assert argv[0] == '/usr/bin/bwrap' and '--die-with-parent' in argv and '--clearenv' in argv
    binds = [argv[i + 1] for i, a in enumerate(argv) if a == '--bind']
    assert binds == ['/run/x']  # the only writable host path
    ro = {argv[i + 1] for i, a in enumerate(argv) if a == '--ro-bind'}
    assert '/srv/agent/src' in ro and '/srv/agent/.venv' in ro and '/srv/agent' not in ro  # agent/.env stays hidden
    assert argv[-4:] == ['/bin/bash', '--noprofile', '--norc', '/run/x/scratch/commands/001.sh']


def test_bwrap_command_network_only_when_allowed():
    assert '--unshare-net' in _cmd(False) and '/etc/resolv.conf' not in _cmd(False)
    assert '--unshare-net' not in _cmd(True) and '/etc/resolv.conf' in _cmd(True)


def test_linux_env_has_no_secrets():
    env = linux_env('/run/x')
    assert not [k for k in env if 'KEY' in k or 'TOKEN' in k or 'SECRET' in k]
    assert env['PATH'].startswith('/run/x/.venv/bin')


def test_host_python_paths_skip_the_system_and_nested_paths():
    paths = host_python_paths()
    assert all(not str(p).startswith('/usr') for p in paths)
    assert not [p for p in paths for q in paths if q != p and q in p.parents]


def test_prompts_say_bash_on_linux(monkeypatch):
    task = (harness_main.HERE / 'TASK.md').read_text(encoding='utf-8')
    assert 'Windows PowerShell' in task
    monkeypatch.setattr(harness_main.os, 'name', 'posix')
    linux = harness_main.for_platform(task + ' ' + harness_main.SYSTEM)
    assert 'PowerShell' not in linux and 'kit\\' not in linux and 'scratch\\' not in linux and 'kit/check.py' in linux


@pytest.mark.skipif(os.name == 'nt' or not shutil.which('bwrap'), reason='needs Linux with bubblewrap')
def test_linux_sandbox_isolates_a_real_command(tmp_path, monkeypatch):
    monkeypatch.setenv('OPENAI_API_KEY', 'sk-test-should-not-leak')
    (tmp_path / 'scratch').mkdir()
    sh = SandboxedShell(tmp_path, network=False)
    out = sh.execute('echo hello; echo "key=[$OPENAI_API_KEY]"; touch /usr/should-fail 2>&1 | tail -1; touch ok.txt; ls /home 2>&1 | head -1; '
                     'python3 -c "import socket; socket.create_connection((\'1.1.1.1\', 53), 1)" 2>&1 | tail -1')
    assert 'hello' in out.output and 'key=[]' in out.output and 'sk-test' not in out.output
    assert (tmp_path / 'ok.txt').exists() and not os.path.exists('/usr/should-fail')
    assert 'Read-only' in out.output or 'denied' in out.output.lower()
    assert 'unreachable' in out.output.lower() or 'refused' in out.output.lower() or 'error' in out.output.lower()


def test_landlock_command_has_one_writable_path_and_no_net_by_default():
    argv = landlock_command('/run/x', '/run/x/scratch/commands/001.sh', False, ['/srv/agent/src'], exists=lambda p: True)
    assert argv[argv.index('--rw') + 1] == '/run/x' and argv.count('--rw') == 1
    assert '--net' not in argv and '/srv/agent/src' in argv and '/srv/agent' not in argv
    assert '--net' in landlock_command('/run/x', 's.sh', True, exists=lambda p: True)
    assert argv[-4:] == ['/bin/bash', '--noprofile', '--norc', '/run/x/scratch/commands/001.sh']


def test_landlock_plan_refuses_offline_when_tcp_cannot_be_blocked():
    from hazop_agent.harness.landlock_exec import Unsupported, plan
    with pytest.raises(Unsupported):
        plan(3, False)
    assert plan(3, True)[1] == 0 and plan(8, False)[1] != 0 and plan(8, False)[3] is True and plan(9, False)[3] is False
    with pytest.raises(Unsupported):
        plan(0, True)
