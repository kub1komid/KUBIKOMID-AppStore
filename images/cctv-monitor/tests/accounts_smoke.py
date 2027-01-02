"""Account migration, authorization, mutation, persistence and revocation tests."""
import os
import sqlite3
import sys
import tempfile
from pathlib import Path
from fastapi.testclient import TestClient

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"server"))
H={"X-CCTV-Request":"1"}
with tempfile.TemporaryDirectory() as tmp:
    p=Path(tmp);data=p/"data";data.mkdir();(p/"recordings").mkdir()
    (p/"recordings"/".cctv-volume").touch()
    os.environ.update(CCTV_DATA=str(data),CCTV_RECORDINGS=str(p/"recordings"),CCTV_ADMIN_PASSWORD="original-admin-secret",CCTV_VIEWER_PASSWORD="original-viewer-secret")
    import accounts,core
    from app import app
    def login(c,name,pw,expect=200):
        r=c.post("/api/login",headers=H,json={"username":name,"password":pw})
        assert r.status_code==expect,(r.status_code,r.text)
        return r
    def new(name,pw):c=TestClient(app);login(c,name,pw);return c
    def pw(password):return {"password":password,"confirm_password":password}
    with TestClient(app) as admin:
        assert admin.get("/",follow_redirects=False).status_code==303
        assert admin.get("/api/users").status_code==401
        assert admin.post("/api/login",json={"username":"admin","password":"original-admin-secret"}).status_code==403
        r=login(admin,"admin","original-admin-secret")
        assert "HttpOnly" in r.headers["set-cookie"] and "SameSite=strict" in r.headers["set-cookie"]
        assert admin.get("/").status_code==200
        aid=admin.get("/api/me").json()["id"]
        users=admin.get("/api/users").json()
        assert {x["username"] for x in users}=={"admin","viewer"}
        assert all("digest" not in x and "salt" not in x and "password" not in x for x in users)
        viewer=new("viewer","original-viewer-secret")
        assert viewer.get("/api/status").json()["username"]=="viewer"
        assert viewer.get("/api/users").status_code==403
        assert viewer.post("/api/users",headers=H,json={"username":"intrusion","role":"admin",**pw("a-long-test-password")}).status_code==403
        assert admin.post("/api/users",json={"username":"no-csrf","role":"viewer",**pw("a-long-test-password")}).status_code==403
        assert admin.post("/api/users",headers=H,json={"username":"tiny","role":"viewer",**pw("short")}).status_code==400
        r=admin.post("/api/users",headers=H,json={"username":"Operator01","role":"viewer",**pw("operator-initial-pass")});assert r.status_code==200,r.text
        uid=r.json()["id"];assert r.json()["username"]=="operator01"
        assert admin.post("/api/users",headers=H,json={"username":"OPERATOR01","role":"viewer",**pw("operator-initial-pass")}).status_code==409
        operator=new("operator01","operator-initial-pass")
        assert operator.get("/api/users").status_code==403
        assert operator.post("/api/password",headers=H,json={"current_password":"wrong",**pw("operator-new-password")}).status_code==400
        assert operator.post("/api/password",headers=H,json={"current_password":"operator-initial-pass",**pw("operator-new-password"),"confirm_password":"wrong"}).status_code==400
        oldsess=operator.cookies.get(accounts.COOKIE)
        assert operator.post("/api/password",headers=H,json={"current_password":"operator-initial-pass",**pw("operator-new-password")}).status_code==200
        assert operator.get("/api/status",headers={"Cookie":accounts.COOKIE+"="+oldsess}).status_code==401
        login(operator,"operator01","operator-initial-pass",401)
        login(operator,"operator01","operator-new-password")
        assert admin.put("/api/users/"+uid,headers=H,json={"role":"admin","enabled":True}).status_code==200
        assert operator.get("/api/status").status_code==401
        login(operator,"operator01","operator-new-password")
        assert operator.get("/api/users").status_code==200
        assert admin.put("/api/users/"+uid,headers=H,json={"role":"viewer","enabled":False}).status_code==200
        assert operator.get("/api/status").status_code==401
        disabled=TestClient(app);login(disabled,"operator01","operator-new-password",401)
        assert admin.put("/api/users/"+uid,headers=H,json={"enabled":True,"role":"viewer"}).status_code==200
        assert admin.put("/api/users/"+aid,headers=H,json={"enabled":False}).status_code==400
        assert admin.put("/api/users/"+aid,headers=H,json={"role":"viewer"}).status_code==400
        assert admin.delete("/api/users/"+aid,headers=H).status_code==400
        assert admin.post("/api/users/"+aid+"/password",headers=H,json=pw("new-admin-password")).status_code==400
        assert admin.post("/api/users/"+uid+"/password",headers=H,json=pw("admin-reset-operator")).status_code==200
        login(operator,"operator01","admin-reset-operator")
        assert admin.delete("/api/users/"+uid,headers=H).status_code==200
        assert operator.get("/api/status").status_code==401
        # Self-password change and old session invalidation.
        stale=admin.cookies.get(accounts.COOKIE)
        assert admin.post("/api/password",headers=H,json={"current_password":"original-admin-secret",**pw("changed-admin-password")}).status_code==200
        assert admin.get("/api/status",headers={"Cookie":accounts.COOKIE+"="+stale}).status_code==401
        # Bootstrap environment still holds old values; restart must NOT reset accounts.
    with TestClient(app) as admin:
        login(admin,"admin","original-admin-secret",401)
        login(admin,"admin","changed-admin-password")
        assert admin.get("/api/me").json()["id"]==aid
        # Viewer self-change and logout.
        viewer=new("viewer","original-viewer-secret")
        assert viewer.post("/api/password",headers=H,json={"current_password":"original-viewer-secret",**pw("changed-viewer-password")}).status_code==200
        login(viewer,"viewer","changed-viewer-password")
        token=viewer.cookies.get(accounts.COOKIE)
        assert viewer.post("/api/logout",headers=H,json={}).status_code==200
        assert viewer.get("/api/status",headers={"Cookie":accounts.COOKIE+"="+token}).status_code==401
        # Recovery runs against the persistent DB, without trusting old env passwords.
        accounts.recover_admin("admin","recovered-admin-password")
        assert admin.get("/api/status").status_code==401
        login(admin,"admin","recovered-admin-password")
        with sqlite3.connect(accounts.DB) as c:
            rows=c.execute("SELECT username,salt,digest FROM users").fetchall()
            assert len(rows)==2 and all(len(r[1])==32 and len(r[2])==32 for r in rows)
        assert b"recovered-admin-password" not in accounts.DB.read_bytes()
        assert (accounts.DB.stat().st_mode & 0o777)==0o600
        for _ in range(3):login(TestClient(app),"unknown","invalid-password",401)
        r=TestClient(app).post("/api/login",headers=H,json={"username":"unknown","password":"invalid-password"})
        assert r.status_code==429,r.text
    # Existing persisted accounts work even if bootstrap secrets are removed.
    os.environ.pop("CCTV_ADMIN_PASSWORD");os.environ.pop("CCTV_VIEWER_PASSWORD")
    with TestClient(app) as admin:
        login(admin,"admin","recovered-admin-password")
        assert admin.get("/api/users").status_code==200
    print("PASS: legacy migration, multi-user, roles, duplicate & password validation, CSRF, self-change, admin reset, disabled/delete, last admin, session revocation, restart persistence, console recovery, hashed storage, rate limit")
