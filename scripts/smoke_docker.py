"""CI-only actual image smoke test; uses isolated temporary container and volume."""
import json, os, secrets, subprocess, sys, time, urllib.request, urllib.error, uuid

if os.environ.get('GITHUB_ACTIONS') != 'true':
    sys.exit('CI-only test: run on an isolated GitHub runner, not existing CasaOS.')
image=sys.argv[1]
test_id='kubikomid-store-smoke-'+uuid.uuid4().hex[:12]
volume=test_id+'-data'
created=False
started=False
def docker(*args, capture=False, check=True):
    return subprocess.run(['docker',*args],check=check,text=True,capture_output=capture)
def request(action,payload=None):
    r=urllib.request.Request(url+action,data=json.dumps(payload).encode() if payload is not None else None,headers={'Content-Type':'application/json'})
    try:
        with urllib.request.urlopen(r,timeout=3) as f:return f.status,json.load(f)
    except urllib.error.HTTPError as e:return e.code,json.load(e)
def ready():
    for _ in range(90):
        try:
            c,v=request('status')
            if c==200:return v
        except (OSError,ValueError):pass
        time.sleep(1)
    raise RuntimeError('Container HTTP startup timed out.')
try:
    docker('volume','create',volume);created=True
    docker('run','-d','--name',test_id,'--init','--user','10001:10001','--cap-drop','ALL','--security-opt','no-new-privileges:true','--mount',f'type=volume,src={volume},dst=/data','-p','127.0.0.1::8082',image);started=True
    port=docker('port',test_id,'8082/tcp',capture=True).stdout.strip().split(':')[-1]
    url=f'http://127.0.0.1:{port}/api/mobile/'
    state=ready();assert state['needsSetup'] and state['setupCodeRequired']
    assert docker('exec',test_id,'id','-u',capture=True).stdout.strip()=='10001'
    assert docker('exec',test_id,'stat','-c','%a','/data/.setup-code',capture=True).stdout.strip()=='600'
    code=docker('exec',test_id,'cat','/data/.setup-code',capture=True).stdout.strip()
    assert len(code)==32
    pw=secrets.token_urlsafe(24)
    assert request('setup',{'password':pw})[0]==403
    assert request('setup',{'password':pw,'setupCode':code,'fullName':'CI Admin'})[0]==200
    assert request('setup',{'password':pw,'setupCode':code})[0]==409
    assert docker('exec',test_id,'test','!','-e','/data/.setup-code',check=False).returncode==0
    docker('restart',test_id)
    port=docker('port',test_id,'8082/tcp',capture=True).stdout.strip().split(':')[-1]
    url=f'http://127.0.0.1:{port}/api/mobile/'
    assert not ready()['needsSetup']
    assert request('login',{'name':'admin','password':pw})[0]==200
    docker('exec',test_id,'python','server.py','--check-ocr')
    print('PASS: real Docker image, non-root named volume, setup, restart persistence and OCR.')
finally:
    if started:
        docker('rm','-f',test_id,check=False)
    if created:
        docker('volume','rm',volume,check=False)
