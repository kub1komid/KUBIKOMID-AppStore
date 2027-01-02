"""Optional Chromium UI smoke test. Requires playwright and system Chromium."""
import http.server
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
from playwright.sync_api import sync_playwright
import httpx

base=Path(__file__).resolve().parents[1]
with tempfile.TemporaryDirectory() as tmp:
    p=Path(tmp);(p/"recordings").mkdir();(p/"recordings"/".cctv-volume").touch()
    # Continuous, throttled MPEG-TS fixture imitates a network video source.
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
    env=dict(os.environ,CCTV_DATA=str(p/"data"),CCTV_RECORDINGS=str(p/"recordings"),CCTV_ADMIN_PASSWORD="test-admin-password",CCTV_VIEWER_PASSWORD="test-viewer-password")
    port=18092
    server=subprocess.Popen([sys.executable,"-m","uvicorn","app:app","--host","127.0.0.1","--port",str(port),"--no-access-log"],cwd=base/"server",env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    url=f"http://127.0.0.1:{port}"
    try:
        for _ in range(100):
            try:
                if httpx.get(url+"/health", trust_env=False).status_code==200:break
            except httpx.HTTPError:pass
            time.sleep(.1)
        else:raise RuntimeError("server not started")
        auth=("admin","test-admin-password")
        client=httpx.Client(trust_env=False)
        client.post(url+"/api/login",headers={"X-CCTV-Request":"1"},json={"username":auth[0],"password":auth[1]}).raise_for_status()
        r=client.post(url+"/api/cameras",headers={"X-CCTV-Request":"1"},json={"name":"Camera test","url":f"http://127.0.0.1:{h.server_port}/stream"});r.raise_for_status()
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path="/usr/bin/chromium",headless=True,args=["--no-sandbox"])
            page=browser.new_page(viewport={"width":1440,"height":900})
            errors=[];page.on("pageerror",lambda e:errors.append(str(e)))
            page.goto(url)
            page.locator("input[name=username]").fill(auth[0])
            page.locator("input[name=password]").fill(auth[1])
            page.get_by_role("button",name="Sign in",exact=True).click()
            page.get_by_text("Camera test",exact=True).wait_for()
            page.wait_for_function("document.querySelector('.feed img').naturalWidth > 0",timeout=30000)
            # Simulate a populated 12-channel wall without starting eleven extra FFmpeg processes.
            page.route("**/api/frame/**",lambda route:route.fulfill(status=204,body=""))
            extra=[]
            for i in range(2,13):
                r=client.post(url+"/api/cameras",headers={"X-CCTV-Request":"1"},json={"name":f"Layout camera {i:02}","url":f"http://127.0.0.1:{h.server_port}/stream"})
                r.raise_for_status();extra.append(r.json()["id"])
            page.locator("#layout").select_option("12")
            page.get_by_text("Layout camera 12",exact=True).wait_for(timeout=12000)
            assert page.locator("#live-controls").evaluate("(e)=>e.closest('header')!==null")
            assert page.locator("#live .toolbar").count()==0
            # Open menu on lower-right tile; it must escape tile clipping and fit viewport.
            for width,height in ((1920,1080),(1280,720),(390,844),(844,390),(320,568)):
                page.set_viewport_size({"width":width,"height":height})
                expected=4 if width>900 or width>height else 2
                page.wait_for_function("(n)=>document.querySelector('#wall').dataset.columns===String(n)",arg=expected)
                if width<=900:
                    assert page.locator("#nav").evaluate("(e)=>getComputedStyle(e).position==='fixed'")
                    assert page.evaluate("document.documentElement.scrollWidth<=document.documentElement.clientWidth")
                toggle=page.locator(".tile[data-id]").last.locator(".camera-menu-toggle")
                toggle.click()
                menu=page.locator(".tile-menu")
                assert menu.evaluate("(e)=>e.parentElement===document.body")
                rect=menu.bounding_box()
                assert rect["x"]>=0 and rect["y"]>=0
                assert rect["x"]+rect["width"]<=width+1 and rect["y"]+rect["height"]<=height+1
                page.get_by_role("menuitem",name="Edit camera").click()
                page.locator("#camera-form input[name=name]").wait_for()
                assert page.locator("#camera-form input[name=name]").input_value()=="Layout camera 12"
                page.locator("#dialog-close").click()
            page.set_viewport_size({"width":390,"height":844})
            page.wait_for_function("document.querySelector('#wall').dataset.columns==='2'")
            page.locator(".tile[data-id]").first.locator(".camera-expand").click()
            assert page.locator("#wall").evaluate("(e)=>e.classList.contains('camera-focused')")
            assert page.locator(".tile[data-id]:visible").count()==1
            page.locator("#focus-exit").click()
            assert page.locator(".tile[data-id]:visible").count()==12
            page.locator("#layout").select_option("2")
            assert page.locator("#wall").get_attribute("data-columns")=="1"
            page.locator("#layout").select_option("12")
            for tab in ["Devices","Storage","Playback","Users"]:
                page.get_by_role("button",name=tab,exact=True).click()
                assert page.evaluate("document.documentElement.scrollWidth<=document.documentElement.clientWidth")
            page.get_by_role("button",name="Live View",exact=True).click()
            page.set_viewport_size({"width":1440,"height":900})
            page.wait_for_function("document.querySelector('#wall').dataset.columns==='4' && getComputedStyle(document.querySelector('#live-actions')).display!=='none'")
            page.locator("#hide-tools").click();assert not page.locator("#live-actions").is_visible()
            page.locator("#hide-tools").click();assert page.locator("#live-actions").is_visible()
            page.unroute("**/api/frame/**")
            for cid in extra:client.delete(url+"/api/cameras/"+cid,headers={"X-CCTV-Request":"1"}).raise_for_status()
            page.locator("#layout").select_option("4")
            page.get_by_role("button",name="Storage",exact=True).click()
            page.get_by_text("Recording policy").wait_for()
            page.get_by_role("button",name="Test storage").click()
            page.get_by_text("Read/write/delete OK").wait_for()
            page.get_by_role("button",name="Devices",exact=True).click()
            page.get_by_role("button",name="Edit",exact=True).click()
            page.locator("#camera-form input[name=name]").wait_for()
            assert page.locator("#camera-form input[name=name]").input_value()=="Camera test"
            page.locator("#dialog-close").click()
            page.get_by_role("button",name="Playback",exact=True).click()
            page.get_by_text("Tidak ada rekaman",exact=False).wait_for()
            page.get_by_role("button",name="Users",exact=True).click()
            page.get_by_role("button",name="Add User",exact=False).click()
            page.locator("#user-form input[name=username]").fill("browser-user")
            page.locator("#user-form input[name=password]").fill("browser-user-password")
            page.locator("#user-form input[name=confirm_password]").fill("browser-user-password")
            page.get_by_role("button",name="Create User").click()
            page.get_by_text("browser-user",exact=True).wait_for()
            page.locator("#account-toggle").click()
            page.locator("#change-password").click()
            page.locator("#password-form input[name=current_password]").fill(auth[1])
            page.locator("#password-form input[name=password]").fill("new-browser-admin-password")
            page.locator("#password-form input[name=confirm_password]").fill("new-browser-admin-password")
            page.get_by_role("button",name="Save Password").click()
            page.get_by_text("Password berhasil diubah.",exact=False).wait_for()
            page.locator("input[name=username]").fill(auth[0])
            page.locator("input[name=password]").fill("new-browser-admin-password")
            page.get_by_role("button",name="Sign in",exact=True).click()
            page.locator("#account-toggle").wait_for()
            assert not errors,errors
            if os.getenv("CCTV_SMOKE_SCREENSHOT"):
                page.get_by_role("button",name="Live View",exact=True).click()
                page.screenshot(path=os.getenv("CCTV_SMOKE_SCREENSHOT"))
            browser.close()
        print("PASS: Chromium login, decoded live video, storage read/write, edit dialog, playback view; no JS errors")
    finally:
        server.terminate();server.wait(timeout=60);h.shutdown()
