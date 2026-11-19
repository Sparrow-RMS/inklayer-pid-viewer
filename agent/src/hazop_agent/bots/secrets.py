"""Encryption for the credentials Bots and MCP servers are given (authorization headers).

They are stored encrypted and never sent back to the viewer: the API says only
whether one is set. The key is BOTS_SECRET_KEY (a Fernet key) when set, which is
what a deployment should do; otherwise one is generated on first use and kept in
<jobs root>/.bots-secret.key, readable by this user only. Losing that file loses
the stored credentials, not the Bots: each is then reported as needing its
credential entered again.
"""
import os

from cryptography.fernet import Fernet, InvalidToken

from ..pipeline import jobs


def _key():
    env = os.environ.get('BOTS_SECRET_KEY')
    if env:
        return env.encode()
    path = jobs.jobs_root() / '.bots-secret.key'
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, 'wb') as f:
            f.write(Fernet.generate_key())
    return path.read_bytes().strip()


def encrypt(value: str) -> bytes:
    return Fernet(_key()).encrypt(value.encode())


def decrypt(token: bytes | None) -> str | None:
    """The stored value, or None when there is none or it no longer decrypts."""
    if not token:
        return None
    try:
        return Fernet(_key()).decrypt(token).decode()
    except InvalidToken:
        return None
