"""Real HTTP restore: auth, stage/confirm, old credentials, snapshots, replay protection."""
from pathlib import Path
import contextlib,http.cookiejar,json,os,socket,sqlite3,subprocess,sys,tempfile,time,urllib.request,urllib.error,uuid
ROOT=Path(__file__).resolve().parents[1]
APP=ROOT/'images'/'sbi-pallet'/'app'
sys.path.insert(0,str(APP))
import server
import db_restore

class Client:
    def __init__(self,base):
        self.base=base
        self.csrf=''
        self.opener=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    def request(self,op,obj=None,raw=None,csrf=True,extra=None):
        headers={'Content-Type':'application/json'}
        if csrf:headers['X-CSRF']=self.csrf
        if extra:headers.update(extra)
        data=json.dumps(obj).encode() if obj is not None else raw
        if raw is not None:headers['Content-Type']='application/octet-stream'
        req=urllib.request.Request(self.base+op,data=data,headers=headers)
        try:
            with self.opener.open(req,timeout=40) as r:
                b=r.read()
                return r.status,json.loads(b) if 'json' in r.headers['Content-Type'] else b
        except urllib.error.HTTPError as e:
            return e.code,json.loads(e.read())
    def login(self,name,password):
        status,b=self.request('login',{'name':name,'password':password})
        assert status==200,(status,b)
        self.csrf=b['csrf']
        return b

def seed(path,admin_name,pw,qty):
    old=server.DB
    server.DB=path
    try:
        server.init()
        with server.db() as c:
            c.execute('INSERT INTO users VALUES(?,?,?)',(admin_name,server.password_hash(pw),'admin'))
            c.execute('INSERT INTO users VALUES(?,?,?)',('petugas',server.password_hash('Test-Only-Petugas-123'),'petugas'))
            ident=str(uuid.uuid4())
            d={'id':ident,'tanggal':'2026-12-15','jumlah':qty,'terima':qty,'supir':'Demo','nopol':'BE1234XX','hp':'081234567890','petugas':'Test','pallet':'Kayu','jabatan':'Driver','transporter':'Demo','distributor':'Gudang'}
            c.execute('INSERT INTO tx VALUES(?,?,?,?,?)',(ident,1,json.dumps(d),2,1))
            c.execute('INSERT INTO approval_notifications VALUES(?,?,?,?,?,?,?,?)',(ident,'leader','6281234567890','auto','queued',None,'test',server.now()))
            server.adv.store(c,'v360_settings',{**server.adv.DEFAULTS,'reminderEnabled':True})
        return ident
    finally:server.DB=old

with tempfile.TemporaryDirectory() as td:
    root=Path(td); live=root/'live.db'; incoming=root/'backup.db'
    livepw='Current-Test-Password-1'; oldpw='Old-Test-Password-2'
    seed(live,'admin',livepw,9); ident=seed(incoming,'backupadmin',oldpw,22)
    with socket.socket() as sock:
        sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
    base=f'http://127.0.0.1:{port}/api/mobile/'
    process=subprocess.Popen([sys.executable,str(APP/'store_start.py'),'--db',str(live),'--port',str(port)],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    a=Client(base);other=Client(base);pet=Client(base)
    try:
        for _ in range(100):
            try:
                if a.request('status')[0]==200:break
            except OSError:pass
            time.sleep(.1)
        else:raise AssertionError('Server did not start')
        backup=incoming.read_bytes()
        assert a.request('restore-preview',raw=backup)[0]==401
        a.login('admin',livepw);other.login('admin',livepw);pet.login('petugas','Test-Only-Petugas-123')
        assert pet.request('restore-preview',raw=backup)[0]==403
        assert a.request('restore-preview',raw=backup,csrf=False)[0]==403
        assert a.request('restore-preview',raw=b'not sqlite fake file')[0]==400
        # Arbitrary SQLite but not an SBI database is refused.
        alien=root/'alien.db'
        with sqlite3.connect(alien) as c:c.execute('CREATE TABLE alien(id int)')
        assert a.request('restore-preview',raw=alien.read_bytes())[0]==422
        # A schema trigger cannot enter the trusted schema.
        hostile=root/'hostile.db'
        with contextlib.closing(sqlite3.connect(incoming)) as src,contextlib.closing(sqlite3.connect(hostile)) as dest:src.backup(dest)
        with contextlib.closing(sqlite3.connect(hostile)) as c:
            c.execute("CREATE TRIGGER evil AFTER INSERT ON tx BEGIN SELECT 1; END");c.commit();c.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        assert a.request('restore-preview',raw=hostile.read_bytes())[0]==422
        code,p=a.request('restore-preview',raw=backup);assert code==200,(code,p)
        assert p['backup']['outstanding']==20 and p['current']['outstanding']==7,p
        assert other.request('restore-apply',{'token':p['token'],'confirm':'PULIHKAN'})[0]==409
        assert a.request('restore-cancel',{'token':p['token']})[0]==200
        assert a.request('restore-apply',{'token':p['token'],'confirm':'PULIHKAN'})[0]==409
        code,p=a.request('restore-preview',raw=backup);assert code==200,(code,p)
        form={'token':p['token'],'confirm':'PULIHKAN','password':livepw,'backupAdmin':'backupadmin','backupPassword':oldpw}
        assert a.request('restore-apply',{**form,'confirm':'no'})[0]==400
        assert a.request('restore-apply',{**form,'backupPassword':'wrong'})[0]==403
        assert a.request('transactions')[1][0]['jumlah']==9
        code,result=a.request('restore-apply',form);assert code==200,(code,result)
        assert a.request('session')[0]==401 and other.request('session')[0]==401 and pet.request('session')[0]==401
        assert a.request('login',{'name':'admin','password':livepw})[0]==401
        a.login('backupadmin',oldpw)
        tx=a.request('transactions')[1];assert tx[0]['id']==ident and tx[0]['returned']==2 and tx[0]['jumlah']==22
        assert a.request('advanced-settings')[1]['reminderEnabled'] is False
        assert any(x['kind']=='restore' for x in a.request('events')[1])
        listed=a.request('scheduled-backups')[1];assert any(x['name']==result['safetyBackup'] for x in listed)
        snapshot=a.request('backup-file/'+result['safetyBackup'])[1];assert snapshot.startswith(db_restore.SQLITE_MAGIC)
        snapshot_path=root/'safety.db';snapshot_path.write_bytes(snapshot)
        with sqlite3.connect(snapshot_path) as c:
            assert c.execute("SELECT 1 FROM users WHERE name='admin'").fetchone()
            assert json.loads(c.execute('SELECT data FROM tx').fetchone()[0])['jumlah']==9
        with sqlite3.connect(live) as c:
            assert c.execute('SELECT status FROM approval_notifications').fetchone()[0]=='uncertain'
            assert c.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
        assert incoming.read_bytes()==backup
    finally:
        process.terminate();process.wait(timeout=60)
    with sqlite3.connect(live) as c:
        assert json.loads(c.execute('SELECT data FROM tx').fetchone()[0])['jumlah']==22
    process=subprocess.Popen([sys.executable,str(APP/'store_start.py'),'--db',str(live),'--port',str(port)],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    try:
        for _ in range(100):
            try:
                if a.request('status')[0]==200:break
            except OSError:pass
            time.sleep(.1)
        else:raise AssertionError('Store server did not restart')
        a.login('backupadmin',oldpw)
        assert a.request('transactions')[1][0]['jumlah']==22
    finally:
        process.terminate();process.wait(timeout=60)
print('PASS: restore HTTP, preview and cancel, admin + CSRF, incompatible/trigger rejection, password checks, full restore, verified safety backup, session invalidation, no replay, persistence.')
