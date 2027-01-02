"""Secure first-run setup gate, persistence and old-account isolation."""
import os
from pathlib import Path
import secrets
import sqlite3
import stat
import sys
import tempfile
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"server"))
with tempfile.TemporaryDirectory() as td:
    root=Path(td); data=root/"data"; recordings=root/"recordings"; recordings.mkdir()
    os.environ.update(CCTV_DATA=str(data), CCTV_RECORDINGS=str(recordings), CCTV_STORE="1", CCTV_ADMIN_PASSWORD="", CCTV_VIEWER_PASSWORD="")
    import accounts
    from app import app
    headers={"X-CCTV-Request":"1"}
    pw=secrets.token_urlsafe(24)
    def new_client():return TestClient(app)
    with new_client() as c:
        assert c.get("/health").status_code==200
        assert c.get("/api/setup/status").json()=={"required":True}
        assert 'setup-form' in c.get('/login').text
        code=(data/".setup-code").read_text().strip()
        assert len(code)==43 and stat.S_IMODE((data/".setup-code").stat().st_mode)==0o600
        assert code not in c.get("/login").text
        assert c.get("/api/status").status_code==401
        assert c.post("/api/login",headers=headers,json={"username":"admin","password":code}).status_code==403
        assert c.post("/api/setup",json={"code":code,"password":pw,"confirm_password":pw}).status_code==403
        assert c.post("/api/setup",headers=headers,json={"code":"z"*43,"password":pw,"confirm_password":pw}).status_code==403
        assert c.post("/api/setup",headers=headers,json={"code":code,"password":pw,"confirm_password":"wrong"}).status_code==400
        assert (data/".setup-code").exists()
    with new_client() as c:
        assert (data/".setup-code").read_text().strip()==code
        assert c.post("/api/setup",headers=headers,json={"code":code,"password":pw,"confirm_password":pw}).status_code==200
        assert not (data/".setup-code").exists()
        assert c.get("/api/setup/status").json()=={"required":False}
        assert c.post("/api/setup",headers=headers,json={"code":code,"password":pw,"confirm_password":pw}).status_code==409
        assert c.post("/api/login",headers=headers,json={"username":"admin","password":code}).status_code==401
        r=c.post("/api/login",headers=headers,json={"username":"admin","password":pw})
        assert r.status_code==200 and "cctv_store_session=" in r.headers["set-cookie"]
        assert c.get("/api/status").json()["role"]=="admin"
        assert c.get("/api/storage").json()["ready"] is False
        r=c.post("/api/cameras",headers=headers,json={"name":"Store fixture","url":"rtsp://127.0.0.1/fixture"})
        assert r.status_code==200
        with sqlite3.connect(data/"users.sqlite3") as db:
            assert db.execute("SELECT COUNT(*) FROM users").fetchone()[0]==1
            assert not db.execute("SELECT 1 FROM account_settings WHERE key=?", (accounts.SETUP_KEY,)).fetchone()
    # Previously bootstrapped store remains permanent; changing environment cannot overwrite.
    os.environ["CCTV_ADMIN_PASSWORD"]=secrets.token_urlsafe(24)
    with new_client() as c:
        assert not c.get("/api/setup/status").json()["required"]
        assert c.post("/api/login",headers=headers,json={"username":"admin","password":pw}).status_code==200
        assert c.get("/api/status").json()["cameras"][0]["name"]=="Store fixture"
        assert not (data/".setup-code").exists()
    # Initial setup against another new volume, local console recovery before web setup.
    old_db,old_code=accounts.DB,accounts.SETUP_CODE
    alternate=root/"alt";alternate.mkdir()
    accounts.DB=alternate/"users.sqlite3";accounts.SETUP_CODE=alternate/".setup-code"
    os.environ["CCTV_ADMIN_PASSWORD"]=""
    accounts.init()
    alternate_code=accounts.SETUP_CODE.read_text().strip()
    assert alternate_code!=code and accounts.setup_required()
    accounts.recover_admin("admin",pw)
    assert not accounts.setup_required() and not accounts.SETUP_CODE.exists()
    assert accounts.login("admin",pw,"local")[1]["username"]=="admin"
    accounts.DB,accounts.SETUP_CODE=old_db,old_code
print("PASS: private unique setup code, restart, valid/invalid codes, no default login, CSRF, one-time consumption, persisted data, storage guard and console recovery.")
