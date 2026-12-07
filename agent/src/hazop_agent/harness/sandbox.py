"""Deep Agents shell backend that runs every command inside Codex's Windows sandbox.

deepagents' LocalShellBackend runs the agent's commands on the host with no
isolation. Here each command is first written to scratch/commands/NNN.ps1 (which
also keeps every command as part of the run's record) and then run by
`codex sandbox`: a restricted token that can write only inside the run folder,
with network access only when the run allows it. The shell sees a minimal
environment with no API keys.

Every image the agent reads is capped at MAX_IMAGE_PX on its long side before it
reaches the model, whatever script made it: image tokens grow with pixel count.
"""
import base64
import os
import shutil
from pathlib import Path

import pymupdf
from deepagents.backends import LocalShellBackend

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
        self._codex = shutil.which('codex')
        if not self._codex:
            raise RuntimeError('codex CLI not found on PATH: it provides the Windows sandbox')
        super().__init__(root_dir=root, virtual_mode=True, timeout=timeout, env=self._env(root))
        self._root, self._network, self._count = root, network, 0

    def _env(self, root):
        system = os.environ.get('SystemRoot', r'C:\Windows')
        path = [str(root / '.venv' / 'Scripts'), str(Path(self._codex).parent), str(Path(shutil.which('node') or '').parent),
                rf'{system}\System32', system, rf'{system}\System32\WindowsPowerShell\v1.0']
        env = {k: os.environ[k] for k in PASS_THROUGH if k in os.environ}
        (root / 'tmp').mkdir(exist_ok=True)
        return {**env, 'PATH': ';'.join(p for p in path if p and p != '.'), 'TEMP': str(root / 'tmp'), 'TMP': str(root / 'tmp'),
                'VIRTUAL_ENV': str(root / '.venv'), 'PYTHONIOENCODING': 'utf-8'}

    def execute(self, command, *, timeout=None):
        # The agent may ask for any timeout; cap it so one command can't outlast the run's time limit.
        timeout = min(timeout or self._default_timeout, self._default_timeout)
        self._count += 1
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
