"""Native HTTP/SQLite integration, scheduler tests with mock WA (never sends)."""
import base64, datetime as dt, http.cookiejar, io, json, pathlib, sqlite3, subprocess, sys, tempfile, time, urllib.request, urllib.error, uuid, zipfile
from unittest.mock import patch
ROOT=pathlib.Path(__file__).resolve().parents[1]/'images'/'sbi-pallet'/'app'
sys.path.insert(0,str(ROOT))
import server,advanced as a
class Client:
    def __init__(self,url):
        self.url=url;self.csrf='';self.opener=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    def req(self,op,data=None,status=200,raw=False):
        h={}
        if data is not None:h={'Content-Type':'application/json','Origin':self.url,'X-CSRF':self.csrf}
        req=urllib.request.Request(self.url+'/api/mobile/'+op,data=json.dumps(data).encode() if data is not None else None,headers=h)
        try:r=self.opener.open(req,timeout=15)
        except urllib.error.HTTPError as e:r=e
        body=r.read();assert r.status==status,(op,r.status,body[:300])
        return body if raw else json.loads(body)
    def login(self,name,pw):self.csrf=self.req('login',dict(name=name,password=pw))['csrf']
def launch(path,port):
    proc=subprocess.Popen([sys.executable,str(ROOT/'server.py'),'--db',str(path),'--port',str(port),'--strict-port','--no-browser'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    for _ in range(100):
        try:urllib.request.urlopen(f'http://127.0.0.1:{port}/api/mobile/status',timeout=.5);return proc
        except OSError:time.sleep(.1)
    proc.terminate();raise AssertionError('Startup failed')
def encoded(rows):
    return base64.b64encode(server.xlsx_outstanding(rows)).decode()
with tempfile.TemporaryDirectory() as td:
    db=pathlib.Path(td)/'pallet.db';server.DB=db
    # Create pre-upgrade schema WITHOUT any new tables and add realistic old rows.
    today=a.clock().date();old=(today-dt.timedelta(days=10)).isoformat();r0={
        'id':str(uuid.uuid4()),'tanggal':old,'supir':'SUPIR LAMA','nopol':'BE1234AA','transporter':'SKB','distributor':'GUDANG A','hp':'081234567890','jumlah':22,'terima':22,'pallet':'Kayu','petugas':'Petugas Lama'}
    with sqlite3.connect(db) as c:
        c.executescript(server.schema);c.execute('INSERT INTO users VALUES(?,?,?)',('admin',server.password_hash('test-admin-123'), 'admin'))
        c.execute('INSERT INTO tx VALUES(?,?,?,?,?)',(r0['id'],3,json.dumps(r0),4,1))
    p=launch(db,18261)
    try:
        c=Client('http://127.0.0.1:18261');c.login('admin','test-admin-123')
        assert c.req('status')['version']=='3.6.3'
        assert c.req('transactions')[0]['returned']==4 and c.req('transactions')[0]['approved']
        assert c.req('advanced-settings')['overdueDays']==7 and not c.req('advanced-settings')['reminderEnabled']
        report=c.req('analytics');assert report['qty']==18 and report['buckets'][1]['qty']==18 and report['overdue'][0]['qty']==18
        c.req('advanced-settings',{'overdueDays':14});assert len(c.req('analytics')['overdue'])==0
        c.req('advanced-settings',{'overdueDays':7});assert len(c.req('analytics')['overdue'])==1
        assert any(x['label']=='SKB' for x in c.req('master-data'))
        c.req('master-data',{'category':'transporter','label':'SKB','active':False});assert c.req('transactions')[0]['transporter']=='SKB'
        c.req('users',{'name':'tally','password':'test-tally-123','role':'petugas'},status=201)
        t=Client(c.url);t.login('tally','test-tally-123')
        assert not any(x['label']=='SKB' for x in t.req('master-data'))
        t.req('advanced-settings',status=403);t.req('import-preview',{'file':'x'},status=403);t.req('scheduled-backups',status=403)
        template=c.req('import-template',raw=True);rows,err=a.parse_excel(base64.b64encode(template).decode(),today);assert rows==[] and err==[]
        header=server.outstanding_rows([],today)[0]
        payload=encoded([header,[1,old,'BE 1234 AA','SUPIR LAMA','SKB','GUDANG A',18,10],[2,old,'BE5555AA','SUPIR HIST','FOT','GUDANG B',24,10]])
        preview=c.req('import-preview',{'file':payload});assert preview['valid']==1 and preview['duplicates']==1 and preview['qty']==24
        assert len(c.req('transactions'))==1
        bad=encoded([header,[1,old,'BE2222DD','HIST','FOT','GUDANG B',0,10]])
        assert c.req('import-preview',{'file':bad})['errorCount']==1
        c.req('import-commit',{'file':bad,'confirm':True},status=400)
        c.req('import-commit',{'file':payload},status=400)
        assert c.req('import-commit',{'file':payload,'confirm':True})['imported']==1
        assert c.req('import-preview',{'file':payload})['valid']==0
        hist=next(r for r in c.req('transactions') if r.get('legacy_import'));hid=hist['id']
        assert hist['jumlah']==24 and hist['terima']==0 and not hist['approved']
        assert c.req('analytics')['qty']==42
        assert c.req('approval/queue')['count']==0
        c.req('transactions/'+hid+'/pdf-a5',status=409);c.req('transactions/'+hid+'/approve',{'signature':''},status=409)
        ret=c.req('transactions/'+hid+'/return',{'qty':4})['return_receipt'];assert ret['remaining']==20 and ret['legacy_import']
        pdf=c.req('return-receipts/'+ret['id']+'/pdf-a5',raw=True);assert b'Saldo awal historis' in pdf
        # No WA network calls. Manual link opens the verified existing number.
        info=c.req('reminder-info/'+r0['id']);assert info['url'].startswith('https://wa.me/6281234567890') and not info['consent']
        c.req('reminder-consent/'+r0['id'],{'active':True,'number':info['number'],'verified':False,'note':'test consent'},status=400)
        c.req('reminder-consent/'+r0['id'],{'active':True,'number':info['number'],'verified':True,'note':'test consent'})
        assert c.req('reminder-info/'+r0['id'])['consent']
        c.req('advanced-settings',{'reminderEnabled':True,'templateName':'reminder_pallet','templateApproved':True},status=400)
        manual=c.req('backup-now',{})['name'];assert manual in [x['name'] for x in c.req('scheduled-backups')]
        backup=pathlib.Path(td)/'copy.db';backup.write_bytes(c.req('backup-file/'+manual,raw=True))
        with sqlite3.connect(backup) as b:assert b.execute('PRAGMA quick_check').fetchone()[0]=='ok';assert b.execute('SELECT COUNT(*) FROM tx').fetchone()[0]==2
        print('PASS: old database preserved, aging threshold, masters, role enforcement, import preview/duplicate/validation/atomic commit, historical receipt, consent, verified backup.')
    finally:p.terminate();p.wait()
    # Scheduler tests with synthetic approved template; no Meta request is made.
    when=dt.datetime.combine(today,dt.time(10),tzinfo=a.WIB)
    with server.db() as c:a.store(c,'v360_settings',{**a.settings(c),'reminderEnabled':True,'templateApproved':True,'templateName':'test_template'})
    with patch.object(a.wa,'config',return_value={'version':'v00.0','phone':'12345','token':'test'}),patch.object(a.wa,'post',return_value={'messages':[{'id':'mock-id'}]}) as post:
        a.reminder_tick(server,when);assert post.call_count==1
        sent=json.loads(post.call_args.args[2]);assert sent['template']['components'][0]['parameters'][2]['text']=='18'
        a.reminder_tick(server,when);assert post.call_count==1
        with server.db() as c:c.execute("UPDATE reminder_consent SET active=0")
        a.reminder_tick(server,when+dt.timedelta(days=8));assert post.call_count==1
    with server.db() as c:assert c.execute("SELECT status FROM reminder_logs").fetchone()[0]=='accepted'
    b=a.snapshot(server,'pallet-auto-'+today.isoformat()+'.db');assert b.exists();assert a.snapshot(server,b.name)==b
    p=launch(db,18262)
    try:
        c=Client('http://127.0.0.1:18262');c.login('admin','test-admin-123');assert len(c.req('transactions'))==2
        assert c.req('analytics')['qty']==38
    finally:p.terminate();p.wait()
    print('PASS: official API template payload mock, deduplication, revocation, scheduled SQLite snapshot, persistence after restart.')
