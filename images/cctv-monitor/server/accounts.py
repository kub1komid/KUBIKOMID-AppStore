"""Persistent account database and revocable server-side browser sessions."""
import contextlib
import datetime as dt
import hashlib
import hmac
import os
import re
import secrets
import sqlite3
import stat
import tempfile
import threading
import time
import uuid
from collections import OrderedDict
import core

DB = core.DATA / "users.sqlite3"
STORE = os.getenv("CCTV_STORE", "0") == "1"
COOKIE = "cctv_store_session" if STORE else "cctv_session"
SETUP_CODE = core.DATA / ".setup-code"
SETUP_KEY = "store_setup_pending"
TTL = 12 * 60 * 60
ITERATIONS = 600_000
MAX_USERS = 128
MAX_SESSIONS = 1024
LOCK = threading.RLock()
SESSIONS = {}
ATTEMPTS = OrderedDict()
HASH_SLOTS = threading.BoundedSemaphore(2)

class AccountError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status

@contextlib.contextmanager
def db(write=False):
    c = sqlite3.connect(DB, timeout=10)
    c.row_factory = sqlite3.Row
    try:
        if write:
            c.execute("BEGIN IMMEDIATE")
        yield c
        if write:
            c.commit()
    except BaseException:
        if write:
            c.rollback()
        raise
    finally:
        c.close()

def now():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")

def normalize(value):
    if not isinstance(value, str): raise AccountError("Username tidak valid.")
    name = value.strip().lower()
    if not re.fullmatch(r"[a-z0-9][a-z0-9_.-]{2,31}", name):
        raise AccountError("Username 3–32 karakter: huruf, angka, titik, garis bawah, atau strip.")
    return name

def password_valid(value):
    if not isinstance(value, str) or not 12 <= len(value) <= 128:
        raise AccountError("Password baru harus 12–128 karakter.")
    if not value.strip(): raise AccountError("Password tidak boleh kosong.")
    return value

def derive(password, salt):
    with HASH_SLOTS:
        return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, ITERATIONS)

def secret(password):
    salt = secrets.token_bytes(32)
    return salt, derive(password, salt)

def public(row):
    return {k:row[k] for k in ("id","username","role","enabled","created_at","updated_at")}

def by_id(c, uid):
    row = c.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
    if not row: raise AccountError("Akun tidak ditemukan.", 404)
    return row

def checked_actor(c, actor, admin=False):
    row = c.execute("SELECT * FROM users WHERE id=?", (actor["id"],)).fetchone()
    if not row or not row["enabled"] or row["version"] != actor["version"]:
        raise AccountError("Sesi berakhir. Login kembali.", 401)
    if admin and row["role"] != "admin":
        raise AccountError("Hanya Administrator.", 403)
    return row

def insert(c, name, password, role):
    salt, digest = secret(password)
    uid = uuid.uuid4().hex
    date = now()
    c.execute("INSERT INTO users VALUES(?,?,?,?,?,?,?,?,?)",
        (uid,name,role,1,salt,digest,1,date,date))
    return public(by_id(c, uid))

def pending(c):
    row = c.execute("SELECT value FROM account_settings WHERE key=?", (SETUP_KEY,)).fetchone()
    return row[0] if row else None

def setup_required():
    with db() as c:
        return pending(c) is not None

def initial_setup_code():
    """Create a private, restart-safe, high-entropy code; never log or serve it."""
    if not SETUP_CODE.exists():
        fd, temp = tempfile.mkstemp(prefix=".setup-code-", dir=core.DATA)
        try:
            with os.fdopen(fd, "w") as f:
                f.write(secrets.token_urlsafe(32)+"\n")
                f.flush()
                os.fsync(f.fileno())
            try:
                os.link(temp, SETUP_CODE)
            except FileExistsError:
                pass
        finally:
            os.unlink(temp)
    fd = os.open(SETUP_CODE, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd, "r") as f:
        meta = os.fstat(f.fileno())
        if not stat.S_ISREG(meta.st_mode) or meta.st_uid != os.geteuid() or stat.S_IMODE(meta.st_mode) != 0o600:
            raise RuntimeError("Setup code file must be private and owned by the application user.")
        code = f.read(128).strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{43}", code):
        raise RuntimeError("Setup code invalid; contact server administrator.")
    return code

def remove_setup_code():
    # DB is authoritative: even if unlink fails, a consumed code cannot be used.
    try:
        SETUP_CODE.unlink(missing_ok=True)
    except OSError:
        pass

def complete_setup(body, ip):
    throttle(("setup", ip))
    if not isinstance(body, dict):
        raise AccountError("Data setup tidak valid.")
    code = body.get("code")
    if not isinstance(code, str) or not re.fullmatch(r"[A-Za-z0-9_-]{43}", code):
        raise AccountError("Kode setup salah.", 403)
    pw = password_valid(body.get("password"))
    if body.get("confirm_password") != pw:
        raise AccountError("Konfirmasi password tidak sama.")
    if pw == code:
        raise AccountError("Password harus berbeda dari kode setup.")
    with LOCK, db(True) as c:
        uid = pending(c)
        if not uid:
            raise AccountError("Setup sudah selesai.", 409)
        row = by_id(c, uid)
        if not hmac.compare_digest(derive(code, row["salt"]), row["digest"]):
            raise AccountError("Kode setup salah.", 403)
        salt, digest = secret(pw)
        c.execute("UPDATE users SET salt=?,digest=?,version=version+1,updated_at=? WHERE id=?", (salt,digest,now(),uid))
        c.execute("DELETE FROM account_settings WHERE key=?", (SETUP_KEY,))
    # Commit before removing the recovery material.
    remove_setup_code()
    revoke(uid)

def init():
    core.DATA.mkdir(parents=True, exist_ok=True)
    # Create the account store with private permissions from the start.
    fd = os.open(DB, os.O_CREAT | os.O_RDWR, 0o600)
    os.close(fd)
    os.chmod(DB,0o600)
    with LOCK, db(True) as c:
        c.execute("""CREATE TABLE IF NOT EXISTS users (
            id TEXT PRIMARY KEY, username TEXT UNIQUE COLLATE NOCASE NOT NULL,
            role TEXT NOT NULL CHECK(role IN ('admin','viewer')),
            enabled INTEGER NOT NULL CHECK(enabled IN (0,1)),
            salt BLOB NOT NULL, digest BLOB NOT NULL, version INTEGER NOT NULL,
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL
            )""")
        c.execute("CREATE TABLE IF NOT EXISTS account_settings(key TEXT PRIMARY KEY,value TEXT NOT NULL)")
        if not c.execute("SELECT 1 FROM account_settings WHERE key='bootstrap_v1'").fetchone():
            if not c.execute("SELECT 1 FROM users LIMIT 1").fetchone():
                admin = os.getenv("CCTV_ADMIN_PASSWORD","")
                viewer = os.getenv("CCTV_VIEWER_PASSWORD","")
                if STORE and not admin:
                    account = insert(c,"admin",initial_setup_code(),"admin")
                    c.execute("INSERT INTO account_settings VALUES (?,?)", (SETUP_KEY, account["id"]))
                else:
                    if len(admin)<12: raise RuntimeError("Set CCTV_ADMIN_PASSWORD (minimum 12 characters) for initial migration")
                    insert(c,"admin",admin,"admin")
                    if viewer: insert(c,"viewer",viewer,"viewer")
            c.execute("INSERT INTO account_settings VALUES ('bootstrap_v1','1')")
        if not c.execute("SELECT 1 FROM users WHERE enabled=1 AND role='admin'").fetchone():
            raise RuntimeError("Account database has no active administrator; restore backup.")
    if STORE and not setup_required():
        remove_setup_code()
    with LOCK:
        SESSIONS.clear()
        ATTEMPTS.clear()

def throttle(key):
    """Bound attempt-rate state, including unknown usernames. Check before hashing."""
    t=time.monotonic()
    with LOCK:
        # Fixed, short window counts attempts (including successful login).
        start,count=ATTEMPTS.get(key,(t,0))
        if t-start>=60:start,count=t,0
        if count>=8:raise AccountError("Terlalu banyak percobaan. Coba lagi dalam satu menit.",429)
        ATTEMPTS[key]=(start,count+1)
        ATTEMPTS.move_to_end(key)
        while len(ATTEMPTS)>4096:ATTEMPTS.popitem(last=False)

def login(username,password,ip):
    throttle(("login",ip))
    if setup_required():
        raise AccountError("Selesaikan setup Administrator terlebih dahulu.", 403)
    if not isinstance(password,str) or not 1<=len(password)<=1024:
        raise AccountError("Username atau password salah.",401)
    name = username.strip().lower() if isinstance(username,str) and len(username)<=64 else ""
    with db() as c:
        row=c.execute("SELECT * FROM users WHERE username=?", (name,)).fetchone()
    salt=row["salt"] if row else b"\x00"*32
    digest=derive(password,salt)
    if not row or not hmac.compare_digest(digest,row["digest"]) or not row["enabled"]:
        raise AccountError("Username atau password salah.",401)
    with LOCK, db() as c:
        # Check again after hashing, to avoid a password-reset/login race.
        actor=checked_actor(c,dict(row))
        token=secrets.token_urlsafe(32)
        key=hashlib.sha256(token.encode()).digest()
        t=time.monotonic()
        for k,v in list(SESSIONS.items()):
            if v[2]<=t:SESSIONS.pop(k,None)
        while len(SESSIONS)>=MAX_SESSIONS:SESSIONS.pop(next(iter(SESSIONS)))
        SESSIONS[key]=(actor["id"],actor["version"],t+TTL)
        return token,public(actor)

def session(token):
    if not isinstance(token,str) or not 20<=len(token)<=128:return None
    key=hashlib.sha256(token.encode()).digest()
    with LOCK:
        rec=SESSIONS.get(key)
        if not rec:return None
        uid,ver,expires=rec
        if time.monotonic()>=expires:
            SESSIONS.pop(key,None);return None
        with db() as c:
            row=c.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
        if not row or not row["enabled"] or row["version"]!=ver:
            SESSIONS.pop(key,None);return None
        # Identity only; never propagate password hashes or salts to the API.
        return dict(public(row),version=row["version"])

def logout(token):
    if isinstance(token,str) and len(token)<=128:
        with LOCK:SESSIONS.pop(hashlib.sha256(token.encode()).digest(),None)

def list_users(actor):
    with db() as c:
        checked_actor(c,actor,True)
        return [public(r) for r in c.execute("SELECT * FROM users ORDER BY username")]

def add_user(actor,body):
    name=normalize(body.get("username"))
    password=password_valid(body.get("password"))
    if body.get("confirm_password")!=password:raise AccountError("Konfirmasi password tidak sama.")
    role=body.get("role","viewer")
    if role not in ("admin","viewer"):raise AccountError("Role harus Administrator atau Viewer.")
    with LOCK, db(True) as c:
        checked_actor(c,actor,True)
        if c.execute("SELECT 1 FROM users WHERE username=?", (name,)).fetchone():
            raise AccountError("Username sudah digunakan.",409)
        if c.execute("SELECT COUNT(*) FROM users").fetchone()[0]>=MAX_USERS:
            raise AccountError("Maksimal 128 akun.")
        return insert(c,name,password,role)

def guard_admin(c,target,role,enabled):
    if target["role"]=="admin" and target["enabled"] and not (role=="admin" and enabled):
        if c.execute("SELECT COUNT(*) FROM users WHERE role='admin' AND enabled=1").fetchone()[0]<=1:
            raise AccountError("Minimal satu Administrator aktif harus tersedia.")

def revoke(uid):
    # Every new request also checks the DB version, including sessions from a local recovery.
    with LOCK:
        for key,rec in list(SESSIONS.items()):
            if rec[0]==uid:SESSIONS.pop(key,None)

def set_user(actor,uid,body):
    with LOCK, db(True) as c:
        checked_actor(c,actor,True)
        target=by_id(c,uid)
        role=body.get("role",target["role"])
        enabled=body.get("enabled",bool(target["enabled"]))
        if role not in ("admin","viewer") or not isinstance(enabled,bool):raise AccountError("Role atau status tidak valid.")
        if uid==actor["id"] and (role!=target["role"] or not enabled):
            raise AccountError("Akun yang sedang digunakan tidak dapat dinonaktifkan atau diubah role.")
        guard_admin(c,target,role,enabled)
        changed=(role!=target["role"] or int(enabled)!=target["enabled"])
        if changed:
            c.execute("UPDATE users SET role=?,enabled=?,version=version+1,updated_at=? WHERE id=?", (role,int(enabled),now(),uid))
        result=public(by_id(c,uid))
    if changed:revoke(uid)
    return result

def delete_user(actor,uid):
    with LOCK, db(True) as c:
        checked_actor(c,actor,True)
        target=by_id(c,uid)
        if uid==actor["id"]:raise AccountError("Akun yang sedang digunakan tidak dapat dihapus.")
        guard_admin(c,target,target["role"],False)
        c.execute("DELETE FROM users WHERE id=?", (uid,))
    revoke(uid)

def reset_password(actor,uid,body):
    pw=password_valid(body.get("password"))
    if body.get("confirm_password")!=pw:raise AccountError("Konfirmasi password tidak sama.")
    if uid==actor["id"]:raise AccountError("Gunakan Change Password untuk akun sendiri.")
    salt,digest=secret(pw)
    with LOCK, db(True) as c:
        checked_actor(c,actor,True)
        by_id(c,uid)
        c.execute("UPDATE users SET salt=?,digest=?,version=version+1,updated_at=? WHERE id=?", (salt,digest,now(),uid))
    revoke(uid)

def change_password(actor,body):
    throttle(("change-password",actor["id"]))
    pw=password_valid(body.get("password"))
    if body.get("confirm_password")!=pw:raise AccountError("Konfirmasi password tidak sama.")
    old=body.get("current_password")
    if not isinstance(old,str) or len(old)>1024:raise AccountError("Password lama salah.")
    with db() as c:row=checked_actor(c,actor)
    if not hmac.compare_digest(derive(old,row["salt"]),row["digest"]):
        raise AccountError("Password lama salah.")
    if old==pw:raise AccountError("Gunakan password baru yang berbeda.")
    salt,digest=secret(pw)
    with LOCK, db(True) as c:
        checked_actor(c,actor)
        c.execute("UPDATE users SET salt=?,digest=?,version=version+1,updated_at=? WHERE id=?", (salt,digest,now(),actor["id"]))
    revoke(actor["id"])

def recover_admin(username,password):
    """Local server-console recovery; not exposed through the network."""
    name=normalize(username);pw=password_valid(password)
    salt,digest=secret(pw)
    with db(True) as c:
        row=c.execute("SELECT * FROM users WHERE username=? AND enabled=1 AND role='admin'",(name,)).fetchone()
        if not row:raise AccountError("Administrator aktif tidak ditemukan.")
        c.execute("UPDATE users SET salt=?,digest=?,version=version+1,updated_at=? WHERE id=?",(salt,digest,now(),row["id"]))
        was_pending = pending(c) == row["id"]
        if was_pending:
            c.execute("DELETE FROM account_settings WHERE key=?", (SETUP_KEY,))
    if was_pending:
        remove_setup_code()
