"""Exercise store setup and persistence through a real native HTTP server."""
import json, os, pathlib, sqlite3, subprocess, sys, tempfile, time, urllib.request, urllib.error, socket, stat
ROOT=pathlib.Path(__file__).resolve().parents[1]
APP=ROOT/'images'/'sbi-pallet'/'app'
with tempfile.TemporaryDirectory() as td:
    db=pathlib.Path(td)/'pallet.db'
    code_file=db.parent/'.setup-code'
    sock=socket.socket();sock.bind(('127.0.0.1',0));port=sock.getsockname()[1];sock.close()
    url=f'http://127.0.0.1:{port}/api/mobile/'
    cmd=[sys.executable,str(APP/'store_start.py'),'--db',str(db),'--port',str(port)]
    log=pathlib.Path(td)/'app.log'
    def call(action,data=None,headers=None):
        h={'Content-Type':'application/json',**(headers or {})}
        req=urllib.request.Request(url+action,data=json.dumps(data).encode() if data is not None else None,headers=h)
        try:
            with urllib.request.urlopen(req,timeout=3) as r:
                return r.status,json.load(r),dict(r.headers)
        except urllib.error.HTTPError as e:
            return e.code,json.load(e),dict(e.headers)
    def start():
        with log.open('a') as f:
            p=subprocess.Popen(cmd,stdout=f,stderr=f)
        for _ in range(80):
            if p.poll() is not None:raise AssertionError(log.read_text())
            try:
                status=call('status')
                if status[0]==200:return p
            except OSError:pass
            time.sleep(.1)
        p.terminate();raise AssertionError(log.read_text())
    def stop(p):
        p.terminate();p.wait(timeout=60)
    p=start()
    try:
        s,b,_=call('status');assert s==200 and b['needsSetup'] and b['setupCodeRequired'] and not b['local']
        token=code_file.read_text().strip();assert len(token)==32 and token not in log.read_text()
        assert stat.S_IMODE(code_file.stat().st_mode)==0o600
        assert token not in json.dumps(b)
        payload={'password':'Test-Only-Password-2026','fullName':'Test Administrator'}
        assert call('setup',payload)[0]==403
        assert call('setup',{**payload,'setupCode':'A'*32})[0]==403
        assert call('setup',{**payload,'setupCode':token}, {'Origin':'http://evil.invalid'})[0]==403
        # No second writer can start on the same data.
        conflict=subprocess.run([*cmd[:-1],str(port+1)],capture_output=True,timeout=5,text=True)
        assert conflict.returncode!=0
        assert call('setup',{**payload,'setupCode':token})[0]==200
        assert not code_file.exists()
        assert call('setup',{**payload,'setupCode':token})[0]==409
        assert call('status')[1]['needsSetup'] is False
        assert call('login',{'name':'admin','password':payload['password']})[0]==200
    finally:stop(p)
    p=start()
    try:
        assert call('status')[1]['needsSetup'] is False and not code_file.exists()
        assert call('login',{'name':'admin','password':payload['password']})[0]==200
        assert call('setup',{**payload,'setupCode':token})[0]==409
    finally:stop(p)
    with sqlite3.connect(db) as c:assert c.execute('select count(*) from users').fetchone()[0]==1
    # Unclaimed code survives interrupted setup across restarts.
    db.unlink()
    p=start()
    try:token2=code_file.read_text().strip();assert token2 != token
    finally:stop(p)
    p=start()
    try:assert code_file.read_text().strip()==token2 and call('status')[1]['needsSetup']
    finally:stop(p)
    # A corrupt DB is refused, not reset.
    db.write_bytes(b'not a database')
    before=db.read_bytes()
    bad=subprocess.run(cmd,capture_output=True,timeout=10)
    assert bad.returncode!=0 and before==db.read_bytes()
print('PASS: protected first-run setup, invalid code and origin rejected, one-time token, separate login, exclusive volume lock, persistence, no reset on corruption.')
