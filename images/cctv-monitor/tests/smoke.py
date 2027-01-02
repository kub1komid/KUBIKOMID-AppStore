"""Run on Linux with ffmpeg, ffprobe, FastAPI, uvicorn and httpx installed."""
import http.server
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from functools import partial
from fastapi.testclient import TestClient

base=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(base/"server"))
with tempfile.TemporaryDirectory() as tmp:
    root=Path(tmp);data=root/"data";record=root/"recordings";data.mkdir();record.mkdir();(record/".cctv-volume").touch()
    # Old database with extra fields and persistent identity.
    with sqlite3.connect(data/"enterprise.sqlite3") as c:
        c.execute("CREATE TABLE cameras(position INTEGER PRIMARY KEY,config TEXT NOT NULL)")
        c.execute("CREATE TABLE settings(key TEXT PRIMARY KEY,value TEXT)")
        c.execute("INSERT INTO settings VALUES('migrated','1')")
        c.execute("INSERT INTO cameras VALUES(0,?)",(json.dumps({"name":"Legacy","url":"rtsp://192.168.1.10:554/stream","record_id":"legacy-01","old_setting":"preserve"}),))
    with sqlite3.connect(data/"recordings.sqlite3") as c:
        c.execute("CREATE TABLE segments(camera TEXT,path TEXT,start REAL,end REAL,mode TEXT)")
        c.execute("CREATE TABLE schedules(camera TEXT PRIMARY KEY,start TEXT,end TEXT,folder TEXT,enabled INTEGER)")
        c.execute("INSERT INTO schedules VALUES ('legacy-01','22:00','06:00','D:\\CCTV',0)")
    os.environ.update(CCTV_DATA=str(data),CCTV_RECORDINGS=str(record),CCTV_ADMIN_PASSWORD="test-admin-password",CCTV_VIEWER_PASSWORD="test-viewer-password")
    import core
    from app import app
    from migrate_paths import remap
    assert remap(r"D:\CCTV\camera\video.mp4",r"D:\CCTV","/recordings")=="/recordings/camera/video.mp4"
    assert remap(r"D:\Other\video.mp4",r"D:\CCTV","/recordings")==r"D:\Other\video.mp4"
    assert core.schedule_active("22:00","06:00","01:00")
    assert not core.schedule_active("22:00","06:00","15:00")
    assert core.schedule_active("00:00","00:00","15:00")
    fixture=root/"fixture.mp4"
    subprocess.run(["ffmpeg","-hide_banner","-loglevel","error","-f","lavfi","-i","testsrc2=size=320x180:rate=8","-t","3","-c:v","libx264","-threads","1","-pix_fmt","yuv420p","-movflags","+faststart",str(fixture)],check=True)
    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self,*a):pass
    httpd=http.server.ThreadingHTTPServer(("127.0.0.1",0),partial(Quiet,directory=root))
    threading.Thread(target=httpd.serve_forever,daemon=True).start()
    url=f"http://127.0.0.1:{httpd.server_port}/fixture.mp4";auth=("admin","test-admin-password");viewer=("viewer","test-viewer-password");h={"X-CCTV-Request":"1"}
    with TestClient(app) as client:
        assert client.get("/health").status_code==200
        assert client.get("/",follow_redirects=False).status_code==303
        assert client.get("/api/status").status_code==401
        assert client.post("/api/login",headers=h,json={"username":auth[0],"password":auth[1]}).status_code==200
        viewer_client=TestClient(app)
        assert viewer_client.post("/api/login",headers=h,json={"username":viewer[0],"password":viewer[1]}).status_code==200
        assert client.get("/").status_code==200
        assert viewer_client.get("/api/status").json()["role"]=="viewer"
        assert viewer_client.get("/api/cameras/legacy-01").status_code==403
        assert client.get("/api/cameras/legacy-01").json()["old_setting"]=="preserve"
        assert client.get("/api/schedule/legacy-01").json()["folder"]==r"D:\CCTV"
        assert viewer_client.post("/api/cameras",headers=h,json={"name":"blocked","url":url}).status_code==403
        assert client.post("/api/cameras",json={"name":"blocked","url":url}).status_code==403
        r=client.post("/api/cameras",headers=h,json={"name":"Test source","url":url,"record_url":url});assert r.status_code==200,r.text;cid=r.json()["id"]
        r=client.post("/api/test",headers=h,json={"url":url});assert r.status_code==200,r.text
        r=client.put("/api/storage",headers=h,json={"folder":str(record),"codec":"copy","segment_minutes":1});assert r.status_code==200,r.text
        assert client.post("/api/storage/test",headers=h,json={"folder":str(root)}).status_code==400
        deadline=time.monotonic()+8
        while time.monotonic()<deadline and not client.get("/api/storage").json()["ready"]:time.sleep(.1)
        assert client.get("/api/storage").json()["ready"]
        assert client.put("/api/schedule/"+cid,headers=h,json={"start":"22:00","end":"06:00","folder":str(record),"enabled":False}).status_code==200
        assert client.post("/api/reorder",headers=h,json={"ids":[cid,"legacy-01"]}).status_code==200
        assert client.get("/api/status").json()["cameras"][0]["id"]==cid
        # Simulate a disconnected external mount before manual Start.
        (record/".cctv-volume").unlink();core.publish_health(core.storage_status())
        assert client.post("/api/record/"+cid,headers=h,json={"action":"start"}).status_code==200
        assert core.controls()[cid]["mode"]=="manual"
        time.sleep(3.5)
        assert cid not in core.RECORDERS and not list(record.glob("*.mp4"))
        assert next(c for c in client.get("/api/status").json()["cameras"] if c["id"]==cid)["recording"]=="Storage offline"
        # Restore mount; scheduler should automatically begin a real FFmpeg recording.
        (record/".cctv-volume").touch();core.publish_health(core.storage_status())
        deadline=time.monotonic()+20;rows=[]
        while time.monotonic()<deadline:
            with core.db(core.INDEX) as c:rows=c.execute("SELECT rowid,path FROM segments WHERE camera=?",(cid,)).fetchall()
            if rows:break
            time.sleep(.1)
        assert rows,"FFmpeg recording did not index"
        assert client.post("/api/record/"+cid,headers=h,json={"action":"stop"}).status_code==200
        assert cid not in core.controls()
        sid=rows[0]["rowid"]
        assert Path(rows[0]["path"]).is_file()
        assert viewer_client.get("/api/download/"+str(sid)).status_code==200
        r=viewer_client.get("/api/play/"+str(sid))
        assert r.status_code==200 and b"ftyp" in r.content[:64],r.status_code
        assert viewer_client.get("/api/segments",params={"cid":cid,"date":time.strftime("%Y-%m-%d")}).json()["rows"]
        # Simulated pressure: only completed matching recordings below the mount may be deleted.
        core.stop_record(cid)
        core.RECORDERS[cid].thread.join(timeout=15)
        oldest=record/"old_20200101_000000_abcdef01.mp4";oldest.write_bytes(b"old")
        unindexed=record/"unindexed_20200101_000000_abcdef02.mp4";unindexed.write_bytes(b"keep")
        outside=root/"old_20200101_000000_abcdef03.mp4";outside.write_bytes(b"keep")
        with core.db(core.INDEX) as c:
            c.execute("INSERT INTO segments VALUES (?,?,?,?,?)",(cid,str(oldest),1,2,"manual"))
            c.execute("INSERT INTO segments VALUES (?,?,?,?,?)",(cid,str(outside),0,1,"manual"))
        from unittest.mock import patch
        cfg=core.config();cfg["enabled"]=True;core.save_config(cfg)
        with patch.object(core.shutil,"disk_usage",side_effect=[(100,85,15),(100,74,26)]):
            core.cleanup()
        assert not oldest.exists() and unindexed.exists() and outside.exists()
        print("PASS: legacy SQLite, role security, camera CRUD/reorder, direct FFmpeg test, storage guard, schedule, recording/index, download, H.264 playback, safe indexed overwrite")
    httpd.shutdown()
