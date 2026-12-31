"""Admin-only, two-step SQLite restore. No uploaded schema is installed."""
import contextlib
import datetime as dt
import json
import os
from pathlib import Path
import secrets
import sqlite3
import tempfile
import threading
import time

MAX_UPLOAD = 256 * 1024 * 1024
TTL = 20 * 60
SQLITE_MAGIC = b'SQLite format 3\x00'


class Busy(Exception):
    pass


class Gate:
    """Ordinary HTTP requests and complete scheduler ticks may overlap.
    A restore drains them before it can replace database contents."""
    def __init__(self):
        self.condition = threading.Condition()
        self.active = 0
        self.exclusive_pending = False

    @contextlib.contextmanager
    def shared(self):
        with self.condition:
            if self.exclusive_pending:
                raise Busy('Pemulihan database sedang berlangsung. Coba lagi nanti.')
            self.active += 1
        try:
            yield
        finally:
            with self.condition:
                self.active -= 1
                self.condition.notify_all()

    @contextlib.contextmanager
    def exclusive(self):
        with self.condition:
            if self.exclusive_pending:
                raise Busy('Pemulihan lain sedang berlangsung.')
            self.exclusive_pending = True
            deadline = time.monotonic() + 30
            try:
                while self.active:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise Busy('Ada transaksi atau pengiriman yang masih berjalan. Coba kembali.')
                    self.condition.wait(remaining)
            except BaseException:
                self.exclusive_pending = False
                self.condition.notify_all()
                raise
        try:
            yield
        finally:
            with self.condition:
                self.exclusive_pending = False
                self.condition.notify_all()


stage_lock = threading.Lock()
staged = None


def clear_stage():
    global staged
    if staged:
        staged['path'].unlink(missing_ok=True)
        staged = None


def folder(ctx):
    p = ctx.DB.parent / '.restore-staging'
    p.mkdir(mode=0o700, exist_ok=True)
    return p


def cleanup_start(ctx):
    """Only files owned by this feature, after the volume lock is acquired."""
    if not (ctx.DB.parent / '.restore-staging').is_dir():
        return
    for p in folder(ctx).glob('restore-*.db'):
        if p.is_file() and not p.is_symlink():
            p.unlink()


def new_temp(ctx):
    fd, path = tempfile.mkstemp(prefix='restore-', suffix='.db', dir=folder(ctx))
    os.close(fd)
    return Path(path)


def ro(path):
    c = sqlite3.connect(path.resolve().as_uri() + '?mode=ro&immutable=1', uri=True, timeout=15)
    c.row_factory = sqlite3.Row
    c.execute('PRAGMA trusted_schema=OFF')
    c.execute('PRAGMA query_only=ON')
    return c


def counts(c, ctx):
    result = {'users': c.execute('SELECT COUNT(*) FROM users').fetchone()[0],
              'transactions': 0, 'returns': c.execute('SELECT COUNT(*) FROM return_receipts').fetchone()[0],
              'outstanding': 0, 'archived': c.execute('SELECT COUNT(*) FROM tx_admin_archive').fetchone()[0]}
    for row in c.execute('SELECT * FROM tx'):
        data = ctx.public(row)
        if not isinstance(data['tanggal'], str):
            raise ValueError('Tanggal transaksi tidak valid.')
        dt.date.fromisoformat(data['tanggal'])
        if data['jumlah'] < 0 or not 0 <= data['returned'] <= data['jumlah']:
            raise ValueError('Saldo transaksi tidak valid.')
        result['transactions'] += 1
        result['outstanding'] += data['jumlah'] - data['returned']
    return result


def normalize(source, target, ctx):
    """Read only data from recognized tables into a newly created trusted schema."""
    with contextlib.closing(ro(source)) as src, contextlib.closing(sqlite3.connect(target)) as dst:
        if [tuple(r) for r in src.execute('PRAGMA integrity_check')] != [('ok',)]:
            raise ValueError('Database rusak: pemeriksaan integritas gagal.')
        dst.row_factory = sqlite3.Row
        dst.executescript(ctx.schema)
        ctx.adv.init(dst)
        ctx.atx.init(dst)
        dst.execute('DELETE FROM settings')  # remove empty master seed
        allowed = {r[0] for r in dst.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
        objects = list(src.execute("SELECT name,type,sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'"))
        source_tables = {r['name'] for r in objects if r['type']=='table'}
        if not {'users', 'tx'}.issubset(source_tables) or not source_tables.issubset(allowed):
            raise ValueError('Struktur backup tidak sesuai dengan SBI Pallet yang didukung.')
        if any(r['type'] not in ('table','index') or (r['type']=='table' and not (r['sql'] or '').lstrip().upper().startswith('CREATE TABLE')) for r in objects):
            raise ValueError('Backup berisi struktur SQLite yang tidak didukung.')
        for table in sorted(source_tables):
            expected = [r[1] for r in dst.execute(f'PRAGMA table_info("{table}")')]
            actual = [r[1] for r in src.execute(f'PRAGMA table_xinfo("{table}")')]
            if set(expected) != set(actual) or len(expected) != len(actual):
                raise ValueError('Kolom tabel '+table+' tidak kompatibel.')
            cols = ','.join('"'+name+'"' for name in expected)
            insert = f'INSERT INTO "{table}" ({cols}) VALUES ('+','.join('?' for _ in expected)+')'
            dst.executemany(insert, (tuple(row) for row in src.execute(f'SELECT {cols} FROM "{table}"')))
        ctx.adv.init(dst)
        ctx.atx.init(dst)
        if not dst.execute("SELECT 1 FROM users WHERE role='admin' LIMIT 1").fetchone():
            raise ValueError('Backup tidak memiliki akun Admin.')
        if dst.execute("SELECT 1 FROM users WHERE role NOT IN ('admin','leader','petugas') OR role IS NULL OR name IS NULL OR password IS NULL LIMIT 1").fetchone():
            raise ValueError('Data akun backup tidak valid.')
        summary = counts(dst, ctx)
        # Never replay prior notifications from a snapshot.
        settings = ctx.adv.settings(dst)
        settings['reminderEnabled'] = False
        ctx.adv.store(dst, 'v360_settings', settings)
        dst.execute('UPDATE approval_contacts SET auto_enabled=0')
        dst.execute("UPDATE approval_notifications SET status='uncertain',detail='Dipulihkan dari backup; periksa chat sebelum mengirim ulang' WHERE status IN ('queued','sending')")
        dst.execute("UPDATE reminder_logs SET status='uncertain' WHERE status='sending'")
        dst.execute("UPDATE wa_log SET status='uncertain' WHERE status='processing'")
        dst.commit()
        if dst.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
            raise ValueError('Salinan backup tidak lolos pemeriksaan.')
        return summary


def receive(h, ctx):
    ctype = h.headers.get('Content-Type','').split(';')[0]
    ctx.require(ctype in ('application/octet-stream','application/x-sqlite3','application/vnd.sqlite3'), 'Pilih file backup SQLite .db.',415)
    try:
        size = int(h.headers.get('Content-Length','0'))
    except ValueError:
        raise ctx.APIError('Ukuran file tidak valid.')
    ctx.require(16 <= size <= MAX_UPLOAD, 'Ukuran file harus maksimal 256 MB dan tidak kosong.',413)
    raw = new_temp(ctx)
    clean = new_temp(ctx)
    try:
        with raw.open('wb') as f:
            first = h.rfile.read(16)
            ctx.require(first == SQLITE_MAGIC, 'File bukan backup database SQLite.')
            f.write(first)
            remaining = size-16
            while remaining:
                chunk = h.rfile.read(min(remaining,1024*1024))
                ctx.require(bool(chunk),'Upload terputus. Pilih kembali file backup.')
                f.write(chunk)
                remaining -= len(chunk)
        try:
            summary = normalize(raw, clean, ctx)
        except (ValueError, sqlite3.Error, KeyError, TypeError, OverflowError, AttributeError) as e:
            # Do not expose uploaded database content or arbitrary SQL errors.
            msg = str(e) if isinstance(e, ValueError) and str(e).startswith(('Database rusak','Struktur backup','Backup berisi','Kolom tabel','Backup tidak','Data akun','Saldo transaksi','Tanggal transaksi','Salinan backup')) else 'Backup rusak, tidak lengkap, atau skema tidak kompatibel.'
            raise ctx.APIError(msg,422)
        with ctx.db() as c:
            current = counts(c,ctx)
        return clean, summary, current, size
    except BaseException:
        clean.unlink(missing_ok=True)
        raise
    finally:
        raw.unlink(missing_ok=True)


def transfer(ctx, path):
    deadline = time.monotonic()+30
    def progress(status, remaining, total):
        if time.monotonic() > deadline:
            raise Busy('Database sedang terkunci. Coba kembali.')
    with contextlib.closing(sqlite3.connect(path)) as src, contextlib.closing(sqlite3.connect(ctx.DB, timeout=15)) as dst:
        src.backup(dst, pages=128, progress=progress, sleep=.1)
        if dst.execute('PRAGMA quick_check').fetchone()[0] != 'ok':
            raise RuntimeError('Pemulihan gagal pemeriksaan integritas.')


def route(h, op, get, user, role, ctx):
    global staged
    if op not in ('restore-preview','restore-apply','restore-cancel'):
        return False
    ctx.require(role=='admin','Hanya administrator.',403)
    ctx.require(not get,'Metode permintaan tidak diizinkan.',405)
    if not stage_lock.acquire(blocking=False):
        raise ctx.APIError('Pemulihan lain sedang diproses.',409)
    try:
        if staged and (staged['db']!=ctx.DB or time.monotonic()>staged['expires']):
            clear_stage()
        if op=='restore-preview':
            if staged:
                ctx.require(staged['owner']==h.token(),'Admin lain sedang memeriksa backup. Tunggu atau coba kembali.',409)
                clear_stage()
            try:
                path, summary, current, size = receive(h,ctx)
            except (OSError, TimeoutError):
                raise ctx.APIError('Upload gagal. Periksa koneksi dan ruang penyimpanan server.',400)
            token = secrets.token_urlsafe(32)
            staged = dict(path=path, db=ctx.DB, owner=h.token(), token=token,
                          expires=time.monotonic()+TTL, attempts=0)
            return h.send(200,dict(token=token,backup=summary,current=current,size=size,expiresMinutes=TTL//60))
        d = h.body()
        ctx.require(staged and staged['owner']==h.token() and d.get('token')==staged['token'],'Pratinjau backup kedaluwarsa. Upload ulang.',409)
        if op=='restore-cancel':
            clear_stage()
            return h.send(200,{'ok':True})
        ctx.require(d.get('confirm')=='PULIHKAN','Ketik PULIHKAN untuk mengonfirmasi.')
        staged['attempts']+=1
        if staged['attempts']>5:
            clear_stage()
            raise ctx.APIError('Terlalu banyak percobaan. Upload ulang backup.',429)
        current_pw, old_pw, old_name = d.get('password'),d.get('backupPassword'),d.get('backupAdmin')
        ctx.require(all(isinstance(p,str) and 0<len(p)<=128 for p in (current_pw,old_pw,old_name)),'Lengkapi kredensial Admin.')
        with ctx.db() as c:
            active=c.execute("SELECT password FROM users WHERE name=? AND role='admin'",(user,)).fetchone()
        ctx.require(active and ctx.check_password(active[0],current_pw),'Password Admin saat ini tidak sesuai.',403)
        with contextlib.closing(sqlite3.connect(staged['path'])) as src:
            previous=src.execute("SELECT password FROM users WHERE name=? AND role='admin'",(old_name,)).fetchone()
            ctx.require(previous and ctx.check_password(previous[0],old_pw),'Akun Admin pada backup tidak sesuai.',403)
            name='pallet-manual-'+dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%S%f')+'.db'
            # Record restored audit in trusted, staged file before copying.
            ctx.event(src,'database','restore','Restore oleh Admin '+user+'; backup sebelum restore: '+name,old_name)
            src.commit()
        try:
            saved=ctx.adv.snapshot(ctx,name)
            ctx.check_database(saved)
        except (OSError,RuntimeError,sqlite3.Error):
            raise ctx.APIError('Backup database aktif gagal. Restore dibatalkan tanpa mengubah data.',500)
        try:
            transfer(ctx,staged['path'])
        except BaseException:
            # SQLite backup is transactional; also explicitly recover from the verified snapshot
            # if the post-copy verification failed.
            try:
                transfer(ctx,saved)
            except BaseException:
                print('[RESTORE] Pemulihan otomatis gagal; snapshot aman: '+saved.name,flush=True)
                raise ctx.APIError('Restore gagal. Hubungi pengelola server; backup aktif tersimpan.',500)
            raise ctx.APIError('Restore gagal; database aktif dipulihkan dari backup pengaman.',500)
        clear_stage()
        with ctx.lock:
            ctx.sessions.clear()
            ctx.attempts.clear()
        return h.send(200,{'ok':True,'safetyBackup':name,'loginRequired':True},
                      extra={'Set-Cookie':'sbi_session=; HttpOnly; SameSite=Strict; Path=/; Max-Age=0'})
    finally:
        stage_lock.release()
