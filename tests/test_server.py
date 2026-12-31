"""HTTP integration tests with temporary SQLite database. Standard library only."""
import base64, hashlib, http.cookiejar, io, json, pathlib, sqlite3, subprocess, sys, tempfile, time, urllib.request, urllib.error, uuid, zipfile
ROOT=pathlib.Path(__file__).resolve().parents[1]/'images'/'sbi-pallet'/'app'
# Valid small PNG; actual UI generates drawn PNGs.
sig='data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII='
def wait(url):
    for _ in range(80):
        try:urllib.request.urlopen(url+'/api/mobile/status',timeout=1);return
        except OSError:time.sleep(.1)
    raise AssertionError('server startup failed')
def launch(path,port):
    proc=subprocess.Popen([sys.executable,str(ROOT/'server.py'),'--db',str(path),'--port',str(port),'--no-browser'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    wait('http://127.0.0.1:'+str(port));return proc
class Client:
    def __init__(self,url):
        self.url=url;self.csrf='';self.opener=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    def request(self,path,data=None,status=200,raw=False,origin=None,csrf=True):
        h={}
        if data is not None:h={'Content-Type':'application/json','Origin':origin or self.url,'X-CSRF':self.csrf if csrf else ''}
        req=urllib.request.Request(self.url+path,data=json.dumps(data).encode() if data is not None else None,headers=h)
        try:r=self.opener.open(req,timeout=10)
        except urllib.error.HTTPError as e:r=e
        body=r.read();assert r.status==status,(path,r.status,body[:200])
        return body if raw else json.loads(body)
    def auth(self,path,data):self.csrf=self.request(path,data)['csrf']
with tempfile.TemporaryDirectory() as tmp:
    path=pathlib.Path(tmp)/'pal.db';url='http://127.0.0.1:18182';proc=launch(path,18182)
    try:
        c=Client(url);assert b'SBI Pallet' in c.request('/',raw=True)
        assert c.request('/api/mobile/status')['needsSetup']
        c.request('/api/mobile/transactions',status=401)
        c.request('/api/mobile/setup',{'password':'short'},status=400)
        c.auth('/api/mobile/setup',{'password':'SBI-test-pass-2026','fullName':'ADMIN TEST'})
        c.request('/api/mobile/setup',{'password':'Another-test-pass-2026'},status=409)
        assert c.request('/api/mobile/session')['role']=='admin' and c.request('/api/mobile/session')['fullName']=='ADMIN TEST'
        ident=str(uuid.uuid4());d={'id':ident,'tanggal':'2026-12-17','jumlah':'24','terima':'24','supir':'TEST SUPIR','nopol':'BE 1234 TEST','hp':'080000000000','petugas':'TEST TALLY','jabatan':'Tally','pallet':'Kayu','sig0':sig,'sig1':sig}
        tx='/api/mobile/transactions'
        c.request(tx,{**d,'terima':25},status=400)
        c.request(tx,{**d,'sig0':''},status=400)
        c.request(tx,d,status=403,csrf=False)
        c.request(tx,d,status=403,origin='http://other.example')
        c.request('/api/mobile/users',{'name':'tally','password':'Test-tally-pass-2026','role':'petugas','fullName':'PETUGAS TEST ASLI'},status=201)
        p=Client(url);p.auth('/api/login',{'name':'tally','password':'Test-tally-pass-2026'})
        assert p.request('/api/mobile/session')['fullName']=='PETUGAS TEST ASLI'
        p.request('/api/mobile/users/profile',{'name':'tally','fullName':'FORGED'},status=403)
        r=p.request(tx,{**d,'petugas':'SPOOF NAME','petugas_username':'admin'},status=201)
        assert r['number']==1 and r['petugas']=='PETUGAS TEST ASLI' and r['petugas_username']=='tally'
        c.request('/api/mobile/users/profile',{'name':'tally','fullName':'PETUGAS TEST BARU'})
        assert p.request('/api/mobile/session')['fullName']=='PETUGAS TEST BARU'
        assert c.request(tx+'/'+ident)['petugas']=='PETUGAS TEST ASLI'
        assert p.request(tx,{k:v for k,v in d.items() if k!='petugas'})['petugas']=='PETUGAS TEST ASLI'
        assert len(c.request(tx))==1
        assert c.request(tx+'/'+ident)['sig0']==sig
        c.request(tx+'/'+ident+'/return',{'qty':25},status=400)
        r=c.request(tx+'/'+ident+'/return',{'qty':4})
        assert r['returned']==4 and r['return_receipt']['recorded_by']=='ADMIN TEST' and r['return_receipt']['recorded_by_username']=='admin'
        p.request(tx+'/'+ident+'/approve',{'leader':'TEST','signature':sig},status=403)
        p.request('/api/mobile/backup-db',status=403)
        p.request('/api/mobile/users',status=403)
        c.request('/api/mobile/users',{'name':'leader','password':'Test-leader-pass-2026','role':'leader'},status=201)
        l=Client(url);l.auth('/api/login',{'name':'leader','password':'Test-leader-pass-2026'})
        assert l.request('/api/mobile/session')['fullName']=='leader' # legacy fallback
        c.request('/api/mobile/users/profile',{'name':'leader','fullName':'LEADER TEST ASLI'})
        assert l.request('/api/mobile/session')['fullName']=='LEADER TEST ASLI'
        r=l.request(tx+'/'+ident+'/approve',{'leader':'SPOOF LEADER','leader_username':'admin','signature':sig})
        assert r['approved'] and r['leader']=='LEADER TEST ASLI' and r['leader_username']=='leader'
        pdf=c.request(tx+'/'+ident+'/pdf-a5',raw=True)
        assert b'PETUGAS TEST ASLI' in pdf and b'LEADER TEST ASLI' in pdf and b'SPOOF' not in pdf
        c.request('/api/mobile/users/profile',{'name':'leader','fullName':'LEADER TEST BARU'})
        assert c.request(tx+'/'+ident+'/pdf-a5',raw=True)==pdf
        assert next(u for u in c.request('/api/mobile/users') if u['name']=='leader')['fullName']=='LEADER TEST BARU'
        assert c.request(tx+'/'+ident+'/return',{'qty':20})['returned']==24
        c.request(tx+'/'+ident+'/return',{'qty':1},status=400)
        c.request(tx+'/'+ident+'/approve',{'leader':'Other','signature':sig},status=409)
        assert len(c.request(tx+'/'+ident)['events'])==4
        assert len(c.request('/api/mobile/events'))==4
        x=c.request('/api/mobile/excel?start=2026-12-01&end=2026-12-31',raw=True)
        with zipfile.ZipFile(io.BytesIO(x)) as z:assert all(n in z.read('xl/worksheets/sheet1.xml') for n in (b'TEST SUPIR',b'PETUGAS TEST ASLI',b'LEADER TEST ASLI'))
        data=c.request('/api/mobile/backup-db',raw=True);backup=pathlib.Path(tmp)/'backup.db';backup.write_bytes(data)
        with sqlite3.connect(backup) as sql:assert sql.execute('SELECT returned,approved FROM tx').fetchone()==(24,1);assert sql.execute('PRAGMA integrity_check').fetchone()[0]=='ok';assert sql.execute('SELECT full_name FROM user_profiles WHERE username=?',('leader',)).fetchone()[0]=='LEADER TEST BARU'
        c.request('/api/logout',{});c.request(tx,status=401)
        print('PASS: server-derived names, reject impersonation, live name edits, read-only snapshots, PDF and XLSX, return recorder, administrator-only profile updates')
        print('PASS: HTTP server, initial setup, login, validation, CSRF, save, duplicate prevention, partial/full return, role/approval, audit, real XLSX, SQLite backup')
    finally:proc.terminate();proc.wait()
    proc=launch(path,18183)
    try:
        c=Client('http://127.0.0.1:18183');c.auth('/api/login',{'name':'admin','password':'SBI-test-pass-2026'});assert c.request('/api/mobile/transactions')[0]['returned']==24;assert c.request('/api/mobile/session')['fullName']=='ADMIN TEST';assert c.request('/api/mobile/transactions')[0]['leader']=='LEADER TEST ASLI'
        print('PASS: persisted users and transactions after a restart')
    finally:proc.terminate();proc.wait()
    # Simulate legacy Werkzeug hash, then read-only import into a fresh file.
    old=pathlib.Path(tmp)/'legacy.db'
    with sqlite3.connect(old) as sql:
        sql.executescript('CREATE TABLE users(name TEXT PRIMARY KEY,password TEXT,role TEXT); CREATE TABLE tx(id TEXT PRIMARY KEY,no INTEGER UNIQUE,data TEXT,returned INTEGER DEFAULT 0,approved INTEGER DEFAULT 0);')
        salt='test-salt';digest=hashlib.scrypt(b'legacy-user-password',salt=salt.encode(),n=32768,r=8,p=1,maxmem=64*1024*1024).hex()
        sql.execute('INSERT INTO users VALUES(?,?,?)',('admin','scrypt:32768:8:1$'+salt+'$'+digest,'admin'));sql.execute('INSERT INTO tx VALUES(?,?,?,?,?)',(ident,13,json.dumps(d),4,0))
    orig=old.read_bytes();target=pathlib.Path(tmp)/'imported.db'
    cmd=[sys.executable,str(ROOT/'server.py'),'--db',str(target),'--import-old',str(old)]
    assert subprocess.run(cmd,check=False,capture_output=True).returncode==0
    assert orig==old.read_bytes()
    assert subprocess.run(cmd,check=False,capture_output=True).returncode==1
    proc=launch(target,18184)
    try:
        c=Client('http://127.0.0.1:18184');c.auth('/api/login',{'name':'admin','password':'legacy-user-password'})
        assert c.request('/api/mobile/transactions')[0]['number']==13; assert c.request('/api/mobile/transactions')[0]['petugas']=='TEST TALLY'; assert c.request('/api/mobile/session')['fullName']=='admin'
        print('PASS: V1 legacy database copy, legacy password compatibility, old database unchanged, overwrite protection')
    finally:proc.terminate();proc.wait()
