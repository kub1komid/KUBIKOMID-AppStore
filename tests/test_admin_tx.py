"""Live local HTTP integration, archive & revision integrity and role access."""
import base64, datetime as dt, http.cookiejar, io, json, pathlib, sqlite3, subprocess, sys, tempfile, time, urllib.request, urllib.error, uuid, zipfile
ROOT=pathlib.Path(__file__).resolve().parents[1]/'images'/'sbi-pallet'/'app'
sys.path.insert(0,str(ROOT))
import server,advanced as adv
SIG='data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII='
class Client:
    def __init__(self,url):
        self.url=url;self.csrf='';self.opener=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    def req(self,op,data=None,status=200,raw=False):
        h={}
        if data is not None:h={'Content-Type':'application/json','Origin':self.url,'X-CSRF':self.csrf}
        req=urllib.request.Request(self.url+'/api/mobile/'+op,data=json.dumps(data).encode() if data is not None else None,headers=h)
        try:r=self.opener.open(req,timeout=15)
        except urllib.error.HTTPError as e:r=e
        body=r.read();assert r.status==status,(op,r.status,body[:300]);return body if raw else json.loads(body)
    def login(self,name,pw):self.csrf=self.req('login',dict(name=name,password=pw))['csrf']
def launch(path,port):
    p=subprocess.Popen([sys.executable,str(ROOT/'server.py'),'--db',str(path),'--port',str(port),'--strict-port','--no-browser'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    for _ in range(100):
        try:urllib.request.urlopen(f'http://127.0.0.1:{port}/api/mobile/status',timeout=.5);return p
        except OSError:time.sleep(.1)
    p.terminate();raise AssertionError('Startup failed')
with tempfile.TemporaryDirectory() as td:
    db=pathlib.Path(td)/'pallet.db';server.DB=db
    # Pre-3.6.1 database without archive/revision tables.
    with sqlite3.connect(db) as c:
        c.executescript(server.schema)
        for name,role in [('admin','admin'),('staff','petugas'),('leader','leader')]:
            c.execute('INSERT INTO users VALUES(?,?,?)',(name,server.password_hash('test-password'),role))
    p=launch(db,18271)
    try:
        a=Client('http://127.0.0.1:18271');a.login('admin','test-password')
        s=Client(a.url);s.login('staff','test-password')
        l=Client(a.url);l.login('leader','test-password')
        loan=dict(id=str(uuid.uuid4()),tanggal=adv.clock().date().isoformat(),supir='SUPIR TEST',nopol='BE1000AA',hp='081234567890',jabatan='Petugas',pallet='Kayu',no_do='12345',distributor='Gudang A',transporter='SKB',jumlah=22,terima=22,catatan='Awal',sig0=SIG,sig1=SIG)
        r=s.req('transactions',loan,status=201);tid=r['id'];base='transactions/'+tid
        r=l.req(base+'/approve',{'signature':SIG});assert r['approved']
        original_pdf=a.req(base+'/pdf-a5',raw=True)
        edit={**loan,'revisionToken':r['revisionToken'],'supir':'SUPIR KOREKSI','jumlah':25,'terima':25,'reason':'Koreksi data','signedConfirmation':True}
        for other in (s,l):
            other.req(base+'/admin-edit',edit,status=403)
            other.req(base+'/admin-delete',{'confirm':True,'reason':'test','revisionToken':r['revisionToken']},status=403)
            other.req('admin-archived',status=403)
        a.req(base+'/admin-edit',{**edit,'revisionToken':'stale'},status=409)
        a.req(base+'/admin-edit',{**edit,'signedConfirmation':False},status=400)
        a.req(base+'/admin-edit',{**edit,'jumlah':0},status=400)
        revised=a.req(base+'/admin-edit',edit)
        assert revised['supir']=='SUPIR KOREKSI' and revised['number']==r['number'] and not revised['approved'] and revised['admin_revision']==1
        assert revised['jumlah']==25 and a.req('analytics')['qty']==25
        assert b'REVISI 1' in a.req(base+'/pdf-a5',raw=True) and a.req(base+'/pdf-a5',raw=True)!=original_pdf
        l.req(base+'/approve',{'signature':SIG,'revisionToken':r['revisionToken']},status=409)
        revised=l.req(base+'/approve',{'signature':SIG,'revisionToken':revised['revisionToken']})
        ret=a.req(base+'/return',{'qty':5,'requestId':str(uuid.uuid4()),'revisionToken':revised['revisionToken']})
        assert ret['returned']==5
        rid=ret['return_receipt']['id'];receipt_path='return-receipts/'+rid+'/pdf-a5';receipt_pdf=a.req(receipt_path,raw=True)
        edit2={**edit,'revisionToken':ret['revisionToken'],'supir':'SUPIR KOREKSI II','jumlah':26,'terima':26}
        a.req(base+'/admin-edit',edit2,status=409)
        final=a.req(base+'/admin-edit',{**edit2,'jumlah':25,'terima':25})
        assert final['returned']==5 and final['admin_revision']==2 and a.req(receipt_path,raw=True)==receipt_pdf
        a.req(base+'/admin-delete',{'revisionToken':ret['revisionToken'],'confirm':True,'reason':'stale'},status=409)
        a.req(base+'/admin-delete',{'revisionToken':final['revisionToken'],'confirm':False,'reason':'salah input'},status=400)
        # No deletion while a WA job is in flight.
        with sqlite3.connect(db) as c:c.execute("INSERT INTO wa_log VALUES(?,?,?,?,?,?)",('test-send',tid,'6281234567890','processing',None,'test'))
        a.req(base+'/admin-delete',{'revisionToken':final['revisionToken'],'confirm':True,'reason':'salah input'},status=409)
        with sqlite3.connect(db) as c:c.execute("UPDATE wa_log SET status='accepted' WHERE send_key='test-send'")
        assert a.req(base+'/admin-delete',{'revisionToken':final['revisionToken'],'confirm':True,'reason':'salah input'})['archived']
        assert a.req('transactions')==[] and a.req('analytics')['qty']==0
        a.req(base,status=404);a.req(receipt_path,status=404);a.req('reminder-info/'+tid,status=404)
        assert a.req('approval/queue')['count']==0
        ar=a.req('admin-archived');assert ar[0]['reason']=='salah input' and ar[0]['deleted_by']=='admin' and ar[0]['returned']==5
        assert any(x['kind']=='admin-delete' and x['number']==r['number'] for x in a.req('events'))
        s.req('transactions',loan,status=409) # stale offline replay cannot recreate archived transaction
        with zipfile.ZipFile(io.BytesIO(a.req('excel-outstanding',raw=True))) as z:assert b'SUPIR KOREKSI' not in z.read('xl/worksheets/sheet1.xml')
        nextloan={**loan,'id':str(uuid.uuid4()),'supir':'SUPIR BARU'}
        r2=s.req('transactions',nextloan,status=201);assert r2['number']>r['number']
        # Historical import can be corrected without signatures, no fake approval.
        header=server.outstanding_rows([],adv.clock().date())[0]
        book=server.xlsx_outstanding([header,[1,loan['tanggal'],'BE9999AA','HIST','HIST TRANS','HIST TUJUAN',10,0]])
        a.req('import-commit',{'file':base64.b64encode(book).decode(),'confirm':True})
        h=next(x for x in a.req('transactions') if x.get('legacy_import'));h=a.req('transactions/'+h['id'])
        new=a.req('transactions/'+h['id']+'/admin-edit',{**h,'jumlah':12,'reason':'Koreksi saldo awal'})
        assert new['jumlah']==12 and not new['approved'] and new.get('legacy_import')
        backup=pathlib.Path(td)/'copy.db';backup.write_bytes(a.req('backup-db',raw=True))
        with sqlite3.connect(backup) as c:
            assert c.execute('PRAGMA quick_check').fetchone()[0]=='ok'
            assert c.execute('SELECT COUNT(*) FROM tx_admin_archive').fetchone()[0]==1
            assert c.execute('SELECT COUNT(*) FROM tx_admin_revisions').fetchone()[0]==3
            assert c.execute('SELECT COUNT(*) FROM return_receipts').fetchone()[0]==1
            archived=json.loads(c.execute('SELECT data FROM tx_admin_archive').fetchone()[0]);assert archived['supir']=='SUPIR KOREKSI II'
            orig=json.loads(c.execute('SELECT before_data FROM tx_admin_revisions WHERE txid=? ORDER BY id',(tid,)).fetchone()[0]);assert orig['supir']==loan['supir'] and orig['sig0']==SIG
        print('PASS: admin-only HTTP routes, revision and signature validation, approval reset, stale writes blocked, return evidence unchanged, archive/backup/audit, no number or ID reuse, report and reminder exclusion, legacy edit.')
    finally:p.terminate();p.wait()
    p=launch(db,18272)
    try:
        a=Client('http://127.0.0.1:18272');a.login('admin','test-password')
        assert len(a.req('admin-archived'))==1 and len(a.req('transactions'))==2
        print('PASS: archive and edited data persist on restart.')
    finally:p.terminate();p.wait()
