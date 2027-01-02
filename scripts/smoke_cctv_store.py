"""Exercise actual catalogue Compose with a disposable recording bind and named database volume."""
import http.cookiejar
import json
import pathlib
import secrets
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import yaml

root = pathlib.Path(__file__).resolve().parents[1]
image=sys.argv[1]
source=pathlib.Path(sys.argv[2]) if len(sys.argv)>2 else root/'dist/CCTV-Monitor-Compose.yaml'
cfg=yaml.safe_load(source.read_text())
name='cctv-store-ci-'+secrets.token_hex(5)
pw=secrets.token_urlsafe(24)
with tempfile.TemporaryDirectory() as td:
    td=pathlib.Path(td)
    (td/'recordings').mkdir()
    p=td/'compose.yaml'
    cfg['name']=name
    service=cfg['services']['cctv']
    service['image']=image
    service['container_name']=name
    service['volumes'][1]['source']=str(td/'recordings')
    cfg['volumes']['store_data']['name']=name+'-data'
    p.write_text(yaml.safe_dump(cfg,sort_keys=False))
    def compose(*a,check=True):
        return subprocess.run(['docker','compose','-f',str(p),*a],check=check,capture_output=True,text=True)
    def docker(*a,check=True):
        return subprocess.run(['docker',*a],check=check,capture_output=True,text=True)
    base='http://127.0.0.1:8093'
    def client():
        return urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    def req(c,path,body=None,header=True):
        h={'Content-Type':'application/json'}
        if header:h['X-CCTV-Request']='1'
        request=urllib.request.Request(base+path,data=json.dumps(body).encode() if body is not None else None,headers=h)
        try:
            with c.open(request,timeout=10) as r:return r.status,json.load(r)
        except urllib.error.HTTPError as e:return e.code,json.load(e)
    def ready():
        for _ in range(90):
            try:
                if req(client(),'/health')[0]==200:return
            except (OSError,ValueError):pass
            time.sleep(1)
        raise RuntimeError('Container did not become healthy')
    try:
        compose('up','-d','--no-build')
        ready()
        a=client()
        assert req(a,'/api/setup/status')==(200,{'required':True})
        assert req(a,'/api/status')[0]==401
        code=docker('exec',name,'cat','/data/.setup-code').stdout.strip()
        assert len(code)==43
        assert docker('exec',name,'stat','-c','%a','/data/.setup-code').stdout.strip()=='600'
        logs=docker('logs',name)
        assert code not in logs.stdout and code not in logs.stderr
        compose('restart')
        ready()
        assert docker('exec',name,'cat','/data/.setup-code').stdout.strip()==code
        assert req(a,'/api/login',{'username':'admin','password':code})[0]==403
        assert req(a,'/api/setup',{'code':code,'password':pw,'confirm_password':pw},False)[0]==403
        assert req(a,'/api/setup',{'code':'x'*43,'password':pw,'confirm_password':pw})[0]==403
        assert req(a,'/api/setup',{'code':code,'password':pw,'confirm_password':pw})[0]==200
        assert docker('exec',name,'test','!','-e','/data/.setup-code').returncode==0
        assert req(a,'/api/setup',{'code':code,'password':pw,'confirm_password':pw})[0]==409
        assert req(a,'/api/login',{'username':'admin','password':pw})[0]==200
        assert req(a,'/api/status')[1]['role']=='admin'
        assert req(a,'/api/storage')[1]['ready'] is False
        assert req(a,'/api/cameras',{'name':'CI fixture','url':'rtsp://127.0.0.1/fixture'})[0]==200
        # Recreate with the same named volume, not just restart.
        compose('up','-d','--force-recreate','--no-build')
        ready()
        b=client()
        assert req(b,'/api/setup/status')==(200,{'required':False})
        assert req(b,'/api/login',{'username':'admin','password':pw})[0]==200
        assert req(b,'/api/status')[1]['cameras'][0]['name']=='CI fixture'
        print('PASS: catalogue Compose fresh startup, secure code, persistence after recreate, storage fail closed.')
    finally:
        # Disposable project only; never use this against a production Compose.
        compose('down','-v',check=False)
