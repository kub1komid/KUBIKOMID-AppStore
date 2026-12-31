"""One-time setup for Store deployments. Never embed or print the secret."""
import os
import secrets
import stat
import hmac
from pathlib import Path

def enabled():
    return os.environ.get('SBI_DOCKER') == '1' and os.environ.get('SBI_STORE') == '1'

def code_path(db):
    return Path(db).parent / '.setup-code'

def read_code(db):
    path = code_path(db)
    flags = os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0)
    fd = os.open(path, flags)
    with os.fdopen(fd, 'r', encoding='ascii') as f:
        mode = os.fstat(f.fileno()).st_mode
        if not stat.S_ISREG(mode) or mode & 0o077:
            raise RuntimeError('Izin file kode setup tidak aman.')
        token = f.read(128).strip()
    if len(token) != 32 or not all(c.isascii() and (c.isalnum() or c in '-_') for c in token):
        raise RuntimeError('Kode setup rusak; hubungi pengelola server.')
    return token

def ensure_code(db):
    path = code_path(db)
    if path.exists():
        read_code(db)
        return
    token = secrets.token_urlsafe(24)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_NOFOLLOW', 0), 0o600)
    try:
        with os.fdopen(fd, 'w', encoding='ascii') as f:
            f.write(token+'\n')
            f.flush()
            os.fsync(f.fileno())
    except BaseException:
        path.unlink(missing_ok=True)
        raise

def valid(db, supplied):
    if not isinstance(supplied, str) or len(supplied) != 32 or not supplied.isascii():
        return False
    try:
        return hmac.compare_digest(read_code(db), supplied)
    except (OSError, ValueError, RuntimeError):
        return False

def consume(db):
    try:
        code_path(db).unlink(missing_ok=True)
    except OSError:
        # Setup is still blocked by the persistent users table.
        print('PERINGATAN: file kode lama belum dapat dihapus; setup sudah terkunci oleh akun.', flush=True)
