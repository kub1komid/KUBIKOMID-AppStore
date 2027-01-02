"""Optional Chromium end-to-end check for the actual first-boot web form."""
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from playwright.sync_api import sync_playwright

root=Path(__file__).resolve().parents[1]
with tempfile.TemporaryDirectory() as td:
    d=Path(td); (d/"recordings").mkdir()
    env=dict(os.environ,CCTV_DATA=str(d/"data"),CCTV_RECORDINGS=str(d/"recordings"),CCTV_STORE="1",CCTV_ADMIN_PASSWORD="",CCTV_VIEWER_PASSWORD="")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1",0));port=sock.getsockname()[1]
    url=f"http://127.0.0.1:{port}"
    proc=subprocess.Popen([sys.executable,"-m","uvicorn","app:app","--host","127.0.0.1","--port",str(port)],cwd=root/"server",env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    try:
        for _ in range(100):
            try:
                if urllib.request.urlopen(url+"/health",timeout=1).status==200:break
            except OSError:time.sleep(.15)
        else:raise RuntimeError("App startup failed")
        code=(d/"data"/".setup-code").read_text().strip()
        pw=secrets.token_urlsafe(24)
        with sync_playwright() as p:
            browser=p.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"),args=["--no-sandbox"])
            page=browser.new_page(viewport={"width":390,"height":844},is_mobile=True,has_touch=True)
            page.goto(url)
            page.locator("#setup-form").wait_for(state="visible")
            assert not page.locator("#login-form").is_visible()
            assert page.locator(".setup-command").inner_text().endswith("/data/.setup-code")
            assert code not in page.locator("body").inner_text()
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            page.locator('#setup-form [name="code"]').fill(code)
            page.locator('#setup-form [name="password"]').fill(pw)
            page.locator('#setup-form [name="confirm_password"]').fill(pw)
            page.locator("#setup-submit").click()
            page.locator("#login-form").wait_for(state="visible")
            page.locator('#login-form [name="password"]').fill(pw)
            page.locator("#login-submit").click()
            page.wait_for_url(url+"/")
            assert not (d/"data"/".setup-code").exists()
            browser.close()
    finally:
        proc.terminate()
        proc.wait(timeout=20)
print("PASS: Chromium mobile setup, code not exposed, password creation, login and layout.")
