"""Validate shared FFmpeg live decoding via local throttled HTTP MPEG-TS."""
import http.server
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
from fastapi.testclient import TestClient

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"server"))
with tempfile.TemporaryDirectory() as tmp:
    p=Path(tmp);(p/"recordings").mkdir();(p/"recordings"/".cctv-volume").touch()
    ts=p/"fixture.ts"
    subprocess.run(["ffmpeg","-hide_banner","-loglevel","error","-f","lavfi","-i","testsrc2=size=320x180:rate=8","-t","12","-c:v","libx264","-threads","1","-pix_fmt","yuv420p","-g","8","-f","mpegts",str(ts)],check=True)
    data=ts.read_bytes()
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200);self.send_header("Content-Type","video/mp2t");self.end_headers()
            try:
                for _ in range(10):
                    for i in range(0,len(data),188*15):
                        self.wfile.write(data[i:i+188*15]);self.wfile.flush();time.sleep(.025)
            except (BrokenPipeError,ConnectionResetError):pass
        def log_message(self,*a):pass
    h=http.server.ThreadingHTTPServer(("127.0.0.1",0),Handler);threading.Thread(target=h.serve_forever,daemon=True).start()
    os.environ.update(CCTV_DATA=str(p/"data"),CCTV_RECORDINGS=str(p/"recordings"),CCTV_ADMIN_PASSWORD="test-admin-password",CCTV_VIEWER_PASSWORD="test-viewer-password")
    from app import app
    import core
    auth=("admin","test-admin-password");viewer=("viewer","test-viewer-password")
    with TestClient(app) as client:
        headers={"X-CCTV-Request":"1"}
        assert client.post("/api/login",headers=headers,json={"username":auth[0],"password":auth[1]}).status_code==200
        viewer_client=TestClient(app)
        assert viewer_client.post("/api/login",headers=headers,json={"username":viewer[0],"password":viewer[1]}).status_code==200
        r=client.post("/api/cameras",headers={"X-CCTV-Request":"1"},json={"name":"Live test","url":f"http://127.0.0.1:{h.server_port}/stream"})
        assert r.status_code==200,r.text;cid=r.json()["id"]
        deadline=time.monotonic()+25
        while time.monotonic()<deadline:
            r=viewer_client.get("/api/frame/"+cid)
            if r.status_code==200:break
            time.sleep(.3)
        else:raise AssertionError("No decoded JPEG frame")
        assert r.content.startswith(b"\xff\xd8") and r.content.endswith(b"\xff\xd9")
        first=core.LIVE[cid];r=client.get("/api/frame/"+cid)
        assert core.LIVE[cid] is first and len(core.LIVE)==1
        assert viewer_client.get("/api/snapshot/"+cid).status_code==200
        assert client.post("/api/reconnect/"+cid,headers={"X-CCTV-Request":"1"},json={}).status_code==200
        assert first.stop.is_set()
        print("PASS: live JPEG decode, shared process, snapshot, reconnect")
    h.shutdown()
