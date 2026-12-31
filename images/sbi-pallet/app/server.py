"""SBI Pallet standalone mobile web. Python 3.9+, no third-party packages."""
import signal, argparse, base64, datetime as dt, getpass, hashlib, hmac, http.cookies, ipaddress, json, os, re, secrets, socket, sqlite3, sys, tempfile, threading, time, uuid, webbrowser, zipfile, io
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit, parse_qs
from contextlib import contextmanager, closing
from xml.sax.saxutils import escape as xml_escape
from pdf_a5 import receipt_pdf, filename as pdf_filename, ba
import whatsapp_cloud as wa
import bukti_muat_ocr as ocr
import return_receipt as rr
import advanced as adv
import admin_tx as atx
import store_setup
import db_restore
restore_gate=db_restore.Gate()
from urllib.parse import urlencode

ROOT=Path(__file__).resolve().parent
DB=ROOT/'data'/'pallet.db'
MAX_BODY=12*1024*1024
SESSION_TTL=12*60*60
sessions={}; attempts={}; setup_attempts={}; lock=threading.RLock()
schema="""
CREATE TABLE IF NOT EXISTS users(name TEXT PRIMARY KEY,password TEXT,role TEXT);
CREATE TABLE IF NOT EXISTS user_profiles(username TEXT PRIMARY KEY,full_name TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS approval_contacts(username TEXT PRIMARY KEY,number TEXT NOT NULL UNIQUE,auto_enabled INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS approval_notifications(txid TEXT NOT NULL,recipient TEXT NOT NULL,number TEXT NOT NULL,mode TEXT NOT NULL,status TEXT NOT NULL,message_id TEXT,detail TEXT NOT NULL,updated TEXT NOT NULL,PRIMARY KEY(txid,number));
CREATE INDEX IF NOT EXISTS ix_approval_notifications_status ON approval_notifications(status);
CREATE TABLE IF NOT EXISTS tx(id TEXT PRIMARY KEY,no INTEGER UNIQUE,data TEXT,returned INTEGER DEFAULT 0,approved INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS audit(time TEXT,user TEXT,action TEXT);
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY,value TEXT);
CREATE TABLE IF NOT EXISTS mobile_events(id INTEGER PRIMARY KEY,uuid TEXT NOT NULL,kind TEXT NOT NULL,detail TEXT NOT NULL,at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS wa_log(send_key TEXT PRIMARY KEY,txid TEXT NOT NULL,recipient TEXT NOT NULL,status TEXT NOT NULL,message_id TEXT,at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS return_receipts(id TEXT PRIMARY KEY,no INTEGER UNIQUE,txid TEXT NOT NULL,request_id TEXT UNIQUE,data TEXT NOT NULL,at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS ix_return_receipts_txid ON return_receipts(txid,no);
"""
def now(): return dt.datetime.now(dt.timezone.utc).isoformat()
@contextmanager
def db():
    c=sqlite3.connect(str(DB),timeout=15)
    c.row_factory=sqlite3.Row
    try:
        yield c
        c.commit()
    except BaseException:
        c.rollback(); raise
    finally: c.close()
def init():
    DB.parent.mkdir(parents=True,exist_ok=True)
    with db() as c:
        c.executescript(schema)
        c.execute('PRAGMA journal_mode=WAL')
        adv.init(c)
        atx.init(c)
def password_hash(password):
    salt=secrets.token_hex(16); rounds=600000
    return 'pbkdf2:sha256:%d$%s$%s'%(rounds,salt,hashlib.pbkdf2_hmac('sha256',password.encode(),salt.encode(),rounds).hex())
def check_password(stored,password):
    try:
        method,salt,expected=stored.split('$',2)
        parts=method.split(':')
        if parts[0]=='pbkdf2':
            rounds=int(parts[2]) if len(parts)>2 else 260000
            if not 1<=rounds<=4000000:return False
            result=hashlib.pbkdf2_hmac(parts[1],password.encode(),salt.encode(),rounds).hex()
        elif parts[0]=='scrypt':
            n,r,p=map(int,parts[1:])
            if n>131072 or r>16 or p>4:return False
            result=hashlib.scrypt(password.encode(),salt=salt.encode(),n=n,r=r,p=p,maxmem=256*1024*1024).hex()
        else:return False
        return hmac.compare_digest(result,expected)
    except (ValueError,TypeError,IndexError,AttributeError,MemoryError,OverflowError):return False
class APIError(Exception):
    def __init__(self, message, status=400):self.message=message;self.status=status
def require(cond,message,status=400):
    if not cond:raise APIError(message,status)
def txt(v,n=100):return v.strip()[:n] if isinstance(v,str) else ''
def display_name(c,username):
    profile=c.execute('SELECT full_name FROM user_profiles WHERE username=?',(username,)).fetchone()
    return (profile['full_name'] if profile else '') or username
def set_full_name(c,username,full_name):
    c.execute('INSERT INTO user_profiles(username,full_name) VALUES(?,?) ON CONFLICT(username) DO UPDATE SET full_name=excluded.full_name',(username,full_name))
def whole(v):
    if isinstance(v,bool) or not re.fullmatch(r'\d+',str(v)):raise APIError('Jumlah harus bilangan bulat positif.')
    return int(v)
def image(v,limit=600000):
    if not isinstance(v,str) or len(v)>limit or not re.fullmatch(r'data:image/(png|jpeg);base64,[A-Za-z0-9+/=]+',v):return False
    try:
        b=base64.b64decode(v.split(',',1)[1],validate=True)
        return b.startswith(b'\x89PNG\r\n\x1a\n') if v.startswith('data:image/png') else b.startswith(b'\xff\xd8\xff')
    except (ValueError,TypeError):return False
def public(r,full=False):
    d=json.loads(r['data'])
    d.setdefault('transporter','') # Legacy JSON rows need no database migration.
    if not full:
        for k in ('sig0','sig1','sig2'):d.pop(k,None)
        d['hasPhoto']=bool(d.pop('photo',None))
    d.update(id=r['id'],number=r['no'],returned=int(r['returned'] or 0),approved=bool(r['approved']),jumlah=int(d.get('jumlah',0)),terima=int(d.get('terima') or 0))
    if full:d['revisionToken']=atx.token(r)
    return d
def event(c,ident,kind,detail,user):
    at=now()
    c.execute('INSERT INTO mobile_events(uuid,kind,detail,at) VALUES(?,?,?,?)',(ident,kind,detail,at))
    c.execute('INSERT INTO audit VALUES(?,?,?)',(at,user,kind+' '+ident+' '+detail))
def approval_ready():
    return bool(wa.config() and wa.approval_template())
def approval_contacts(c):
    return [dict(r) for r in c.execute("SELECT u.name,COALESCE(p.full_name,u.name) AS fullName,a.number,a.auto_enabled FROM users u JOIN approval_contacts a ON a.username=u.name LEFT JOIN user_profiles p ON p.username=u.name WHERE u.role='leader' ORDER BY u.name")]
def approval_message(r):
    return f"SBI Pallet - PERMINTAAN APPROVAL. {ba(r)} | {r['jumlah']} pcs | Petugas: {r.get('petugas','-')}. Mohon buka aplikasi SBI Pallet, klik lonceng Approval, lalu periksa dan tanda tangani transaksi tersebut."
def queue_approval(c,ident,contact,mode):
    c.execute("INSERT OR IGNORE INTO approval_notifications VALUES(?,?,?,?,?,?,?,?)",(ident,contact['name'],contact['number'],mode,'queued',None,'Menunggu pengiriman',now()))
def queue_auto_approval(c,ident):
    if approval_ready():
        for contact in approval_contacts(c):
            if contact['auto_enabled']:queue_approval(c,ident,contact,'auto')
def approval_once():
    """Process one durable task. Unknown delivery outcomes are never automatically retried."""
    cfg,template=wa.config(),wa.approval_template()
    if not cfg or not template:return False
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        task=c.execute("SELECT * FROM approval_notifications WHERE status='queued' ORDER BY updated LIMIT 1").fetchone()
        if not task:return False
        tx=c.execute('SELECT * FROM tx WHERE id=?',(task['txid'],)).fetchone()
        contact=c.execute("SELECT a.* FROM approval_contacts a JOIN users u ON u.name=a.username WHERE u.role='leader' AND a.username=?",(task['recipient'],)).fetchone()
        key=(task['txid'],task['number'])
        if not tx or tx['approved'] or not contact or contact['number']!=task['number'] or (task['mode']=='auto' and not contact['auto_enabled']):
            c.execute("UPDATE approval_notifications SET status='canceled',detail='Transaksi disetujui atau kontak berubah',updated=? WHERE txid=? AND number=?",(now(),*key))
            return True
        c.execute("UPDATE approval_notifications SET status='sending',detail='Mengirim ke Meta',updated=? WHERE txid=? AND number=?",(now(),*key))
        r=public(tx)
    try:
        mid=wa.send_approval(cfg,template,task['number'],r)
        status='accepted';detail='Diterima API Meta untuk pengiriman (belum konfirmasi sampai)'
    except wa.WAError as e:
        mid=None;status='uncertain' if e.uncertain else 'failed';detail=str(e)
    except Exception:
        mid=None;status='uncertain';detail='Proses pengiriman tidak dapat dipastikan. Periksa chat.'
    with db() as c:
        c.execute('UPDATE approval_notifications SET status=?,message_id=?,detail=?,updated=? WHERE txid=? AND number=?',(status,mid,detail,now(),*key))
        c.execute('INSERT INTO audit VALUES(?,?,?)',(now(),'system','approval WA '+ba(r)+' '+task['recipient']+' '+status))
    return True
def approval_worker(stop):
    while not stop.is_set():
        try:
            with restore_gate.shared():
                if approval_once():continue
        except db_restore.Busy:pass
        except Exception as e:print('[Approval WA] '+type(e).__name__,flush=True)
        stop.wait(2)

def make_backup():
    with tempfile.TemporaryDirectory() as temp:
        target=Path(temp)/'backup.db'
        with db() as src, closing(sqlite3.connect(str(target))) as dst:src.backup(dst)
        return target.read_bytes()
def xlsx(rows):
    """Minimal valid Office Open XML spreadsheet, no package install."""
    def cell(col,row,value):
        ref=chr(65+col)+str(row)
        if isinstance(value,int):return f'<c r="{ref}"><v>{value}</v></c>'
        text=xml_escape(re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f]','',str(value or '')))
        return f'<c r="{ref}" t="inlineStr"><is><t xml:space="preserve">{text}</t></is></c>'
    contents=''.join(f'<row r="{r}">'+''.join(cell(i,r,v) for i,v in enumerate(row))+'</row>' for r,row in enumerate(rows,1))
    pre='<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    main='http://schemas.openxmlformats.org/spreadsheetml/2006/main'; rel='http://schemas.openxmlformats.org/package/2006/relationships'; office='http://schemas.openxmlformats.org/officeDocument/2006/relationships'
    parts={
      '[Content_Types].xml':f'<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/></Types>',
      '_rels/.rels':f'<Relationships xmlns="{rel}"><Relationship Id="rId1" Type="{office}/officeDocument" Target="xl/workbook.xml"/></Relationships>',
      'xl/workbook.xml':f'<workbook xmlns="{main}" xmlns:r="{office}"><sheets><sheet name="Rekap Pallet" sheetId="1" r:id="rId1"/></sheets></workbook>',
      'xl/_rels/workbook.xml.rels':f'<Relationships xmlns="{rel}"><Relationship Id="rId1" Type="{office}/worksheet" Target="worksheets/sheet1.xml"/></Relationships>',
      'xl/worksheets/sheet1.xml':f'<worksheet xmlns="{main}"><sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews><cols><col min="1" max="{len(rows[0])}" width="20" customWidth="1"/></cols><sheetData>{contents}</sheetData><autoFilter ref="A1:{chr(64+len(rows[0]))}{len(rows)}"/></worksheet>'
    }
    b=io.BytesIO()
    with zipfile.ZipFile(b,'w',zipfile.ZIP_DEFLATED) as z:
        for p,s in parts.items():z.writestr(p,pre+s)
    return b.getvalue()
def outstanding_rows(records,as_of,start='',end='9999'):
    """Outstanding report uses WIB date and remaining balance, not original loan qty."""
    rows=[['No','Tanggal Pinjam','Nomor Polisi','Nama Supir','Distributor','Tujuan','Jumlah Pallet','Lama belum Kembali (hari)']]
    ordered=sorted(records,key=lambda r:(str(r.get('tanggal','')),r.get('number',0)))
    for r in ordered:
        saldo=int(r['jumlah'])-int(r['returned'])
        date=str(r.get('tanggal',''))
        if saldo<=0 or not start<=date<=end:continue
        try:
            loan_date=dt.date.fromisoformat(date)
            age=max(0,(as_of-loan_date).days)
        except (ValueError,TypeError):
            loan_date=date;age='' # preserve legacy value, don't invent an age
        rows.append([len(rows),loan_date,r.get('nopol',''),r.get('supir',''),r.get('transporter',''),r.get('distributor',''),saldo,age])
    return rows

def xlsx_outstanding(rows):
    """Native XLSX export with the requested gray-header, bordered outstanding register."""
    pre='<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    main='http://schemas.openxmlformats.org/spreadsheetml/2006/main'
    rel='http://schemas.openxmlformats.org/package/2006/relationships'
    office='http://schemas.openxmlformats.org/officeDocument/2006/relationships'
    def cell(col,row,value):
        ref=chr(65+col)+str(row)
        style=1 if row==1 else (4 if isinstance(value,dt.date) else (3 if col in (0,1,6,7) else 2))
        if isinstance(value,dt.date):
            value=(value-dt.date(1899,12,30)).days
        if isinstance(value,int):
            return f'<c r="{ref}" s="{style}"><v>{value}</v></c>'
        text=xml_escape(re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f]','',str(value or '')))
        return f'<c r="{ref}" s="{style}" t="inlineStr"><is><t xml:space="preserve">{text}</t></is></c>'
    def rowheight(row,r):
        if r==1:return 40
        # Keep one-line rows dense, and reserve room for wrapped long names.
        import math
        return max(15,14*max(math.ceil(len(str(row[i] or ''))/w) for i,w in [(2,15),(3,22),(4,23),(5,45)]))
    contents=''.join(f'<row r="{r}" ht="{rowheight(row,r)}" customHeight="1">'+''.join(cell(i,r,v) for i,v in enumerate(row))+'</row>' for r,row in enumerate(rows,1))
    width=(5.5,13,16,23,24,47,13,15)
    cols=''.join(f'<col min="{i}" max="{i}" width="{w}" customWidth="1"/>' for i,w in enumerate(width,1))
    border='<left style="thin"><color rgb="FF777777"/></left><right style="thin"><color rgb="FF777777"/></right><top style="thin"><color rgb="FF777777"/></top><bottom style="thin"><color rgb="FF777777"/></bottom><diagonal/>'
    styles=f'''<styleSheet xmlns="{main}">
    <numFmts count="1"><numFmt numFmtId="164" formatCode="dd-mm-yy"/></numFmts>
    <fonts count="2"><font><sz val="10"/><name val="Arial"/><color rgb="FF171717"/></font><font><b/><sz val="10"/><name val="Arial"/><color rgb="FF171717"/></font></fonts>
    <fills count="3"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill><fill><patternFill patternType="solid"><fgColor rgb="FFD9D9D9"/><bgColor indexed="64"/></patternFill></fill></fills>
    <borders count="2"><border><left/><right/><top/><bottom/><diagonal/></border><border>{border}</border></borders>
    <cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>
    <cellXfs count="5">
    <xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>
    <xf numFmtId="0" fontId="1" fillId="2" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center" wrapText="1"/></xf>
    <xf numFmtId="0" fontId="0" fillId="0" borderId="1" xfId="0" applyBorder="1" applyAlignment="1"><alignment horizontal="left" vertical="center" wrapText="1"/></xf>
    <xf numFmtId="0" fontId="0" fillId="0" borderId="1" xfId="0" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center"/></xf>
    <xf numFmtId="164" fontId="0" fillId="0" borderId="1" xfId="0" applyNumberFormat="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center"/></xf>
    </cellXfs><cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>
    </styleSheet>'''
    parts={
      '[Content_Types].xml':'<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/><Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/></Types>',
      '_rels/.rels':f'<Relationships xmlns="{rel}"><Relationship Id="rId1" Type="{office}/officeDocument" Target="xl/workbook.xml"/></Relationships>',
      'xl/workbook.xml':f"<workbook xmlns=\"{main}\" xmlns:r=\"{office}\"><sheets><sheet name=\"Outstanding Pallet\" sheetId=\"1\" r:id=\"rId1\"/></sheets><definedNames><definedName name=\"_xlnm.Print_Titles\" localSheetId=\"0\">'Outstanding Pallet'!$1:$1</definedName></definedNames><calcPr calcMode=\"autoNoTable\" iterate=\"1\" iterateCount=\"100\" iterateDelta=\"0.001\"/></workbook>",
      'xl/_rels/workbook.xml.rels':f'<Relationships xmlns="{rel}"><Relationship Id="rId1" Type="{office}/worksheet" Target="worksheets/sheet1.xml"/><Relationship Id="rId2" Type="{office}/styles" Target="styles.xml"/></Relationships>',
      'xl/styles.xml':styles,
      'xl/worksheets/sheet1.xml':f'<worksheet xmlns="{main}"><sheetPr><pageSetUpPr fitToPage="1"/></sheetPr><dimension ref="A1:H{len(rows)}"/><sheetViews><sheetView workbookViewId="0" showGridLines="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews><sheetFormatPr defaultRowHeight="16"/><cols>{cols}</cols><sheetData>{contents}</sheetData><autoFilter ref="A1:H{len(rows)}"/><pageMargins left="0.25" right="0.25" top="0.25" bottom="0.25" header="0.1" footer="0.1"/><pageSetup paperSize="9" orientation="landscape" fitToWidth="1" fitToHeight="0"/></worksheet>'
    }
    b=io.BytesIO()
    with zipfile.ZipFile(b,'w',zipfile.ZIP_DEFLATED) as z:
        for name,part in parts.items():z.writestr(name,pre+part)
    return b.getvalue()

class Handler(BaseHTTPRequestHandler):
    server_version='SBI-Pallet/3.6.4'
    sys_version=''
    def setup(self):
        super().setup();self.connection.settimeout(100)
    def send(self,status,body,content='application/json; charset=utf-8',extra=None):
        if isinstance(body,(dict,list)):body=json.dumps(body,ensure_ascii=False,separators=(',',':')).encode('utf-8')
        if isinstance(body,str):body=body.encode('utf-8')
        self.send_response(status);self.send_header('Content-Type',content);self.send_header('Content-Length',str(len(body)))
        self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff');self.send_header('Referrer-Policy','no-referrer');self.send_header('X-Frame-Options','DENY')
        self.send_header('Content-Security-Policy',"default-src 'none'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; connect-src 'self'; font-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
        for k,v in (extra or {}).items():self.send_header(k,v)
        self.end_headers();self.wfile.write(body)
    def body(self):
        require(self.headers.get('Content-Type','').split(';')[0]=='application/json','Format permintaan wajib JSON.',415)
        try:n=int(self.headers.get('Content-Length','0'))
        except ValueError:raise APIError('Ukuran data tidak valid.')
        require(0<n<=MAX_BODY,'Ukuran data terlalu besar atau kosong.',413)
        try:d=json.loads(self.rfile.read(n))
        except (ValueError,UnicodeError):raise APIError('Data JSON tidak valid.')
        require(isinstance(d,dict),'Data tidak valid.');return d
    def token(self):
        try:
            jar=http.cookies.SimpleCookie(self.headers.get('Cookie',''))
            return jar['sbi_session'].value if 'sbi_session' in jar else ''
        except http.cookies.CookieError:return ''
    def session(self):
        t=self.token()
        with lock:s=sessions.get(t)
        if not s or s['expires']<time.time():
            with lock:sessions.pop(t,None)
            raise APIError('Silakan login terlebih dahulu.',401)
        return s
    def signin(self,name,role):
        token=secrets.token_urlsafe(32);csrf=secrets.token_urlsafe(32)
        with lock:
            sessions.pop(self.token(),None)
            for k,v in list(sessions.items()):
                if v['expires']<time.time():sessions.pop(k,None)
            sessions[token]={'user':name,'role':role,'csrf':csrf,'expires':time.time()+SESSION_TTL}
        with db() as c:full_name=display_name(c,name)
        self.send(200,{'user':name,'role':role,'csrf':csrf,'fullName':full_name},extra={'Set-Cookie':f'sbi_session={token}; HttpOnly; SameSite=Strict; Path=/; Max-Age={SESSION_TTL}'})
    def do_GET(self):self.handle_request()
    def do_POST(self):self.handle_request()
    def handle_request(self):
        path=urlsplit(self.path).path
        try:
            op=path.removeprefix('/api/').removeprefix('mobile/') if path.startswith('/api/') else ''
            if self.command=='POST' and op=='restore-apply':
                # Reject unauthorized requests before acquiring the exclusive gate.
                s=self.session()
                require(s['role']=='admin','Hanya administrator.',403)
                require(hmac.compare_digest(self.headers.get('X-CSRF',''),s['csrf']),'Sesi tidak valid. Login kembali.',403)
                origin=self.headers.get('Origin');host=self.headers.get('Host')
                require(not origin or origin=='http://'+str(host),'Permintaan lintas alamat ditolak.',403)
                with restore_gate.exclusive():self.route(path)
            else:
                with restore_gate.shared():self.route(path)
        except db_restore.Busy as e:self.send(409,{'error':str(e)})
        except APIError as e:self.send(e.status,{'error':e.message})
        except (BrokenPipeError,ConnectionResetError):pass
        except (sqlite3.Error,ValueError,TypeError,KeyError,OverflowError) as e:
            print(f'[ERROR] {path}: {type(e).__name__}: {e}',flush=True)
            self.send(500,{'error':'Server tidak dapat memproses data. Hubungi admin atau lihat CMD.'})
    def serve_document(self,get,action,ident,hp,name,fn,make_pdf,caption,user,document_type,document_code,revision_token=None):
        number=wa.normalize_number(hp)
        if get and action=='share-info':
            config=wa.config()
            return self.send(200,{'number':number,'name':name or '','filename':fn,
                'chatUrl':'https://wa.me/'+number+'?'+urlencode({'text':caption}) if number else None,
                'alternateUrl':'https://api.whatsapp.com/send?'+urlencode({'phone':number,'text':caption}) if number else None,
                'directAvailable':bool(config),'paper':'A5','widthMm':148,'heightMm':210,
                'documentType':document_type,'documentCode':document_code})
        if get and action=='pdf-a5':
            q=parse_qs(urlsplit(self.path).query)
            disposition='inline' if q.get('view',[''])[0]=='1' else 'attachment'
            return self.send(200,make_pdf(),'application/pdf',{'Content-Disposition':f'{disposition}; filename="{fn}"','X-Paper-Size':'A5 148x210 mm','X-Generator-Version':'3.6.3'})
        if not get and action=='send-whatsapp':
            d=self.body();config=wa.config()
            require(config is not None,'WhatsApp Business API belum dikonfigurasi. Gunakan Unduh PDF dan Buka chat.',503)
            require(number and d.get('confirmedNumber')==number and d.get('consent') is True,'Konfirmasi nomor tujuan dan izin penerima diperlukan.',400)
            pdf=make_pdf();send_key=hashlib.sha256(pdf+number.encode()).hexdigest()
            with db() as c:
                c.execute('BEGIN IMMEDIATE')
                active=c.execute('SELECT * FROM tx WHERE id=?',(ident,)).fetchone()
                require(active is not None,'Transaksi telah diarsipkan.',404)
                if revision_token is not None:require(atx.token(active)==revision_token,'Data berubah. Buka kembali dokumen.',409)
                existing=c.execute('SELECT * FROM wa_log WHERE send_key=?',(send_key,)).fetchone()
                require(existing is None,'Dokumen ini sudah dicoba dikirim. Cek chat/riwayat sebelum mengirim ulang.',409)
                c.execute('INSERT INTO wa_log VALUES(?,?,?,?,?,?)',(send_key,ident,number,'processing',None,now()))
            try:message_id=wa.send_document(config,pdf,number,fn,caption)
            except wa.WAError as e:
                with db() as c:
                    if e.uncertain:
                        c.execute('UPDATE wa_log SET status=? WHERE send_key=?',('uncertain',send_key))
                        event(c,ident,'whatsapp',document_code+': Status pengiriman belum diketahui; periksa chat.',user)
                    else:c.execute('DELETE FROM wa_log WHERE send_key=?',(send_key,))
                raise APIError(str(e),502)
            with db() as c:
                c.execute('UPDATE wa_log SET status=?,message_id=? WHERE send_key=?',('accepted',message_id,send_key))
                event(c,ident,'whatsapp',document_code+': PDF A5 diterima API WhatsApp untuk pengiriman (belum konfirmasi diterima peminjam).',user)
            return self.send(200,{'status':'accepted','messageId':message_id,'number':number})
        raise APIError('Metode permintaan tidak diizinkan.',405)
    def route(self,path):
        get=self.command=='GET'
        if get and path in ('/','/mobile','/index.html'):
            return self.send(200,(ROOT/'static'/'index.html').read_bytes(),'text/html; charset=utf-8')
        if get and path=='/favicon.ico':return self.send(204,b'','image/x-icon')
        if not path.startswith('/api/'):raise APIError('Halaman tidak tersedia.',404)
        op=path.removeprefix('/api/').removeprefix('mobile/')
        if not get:
            origin=self.headers.get('Origin');host=self.headers.get('Host')
            if origin and origin!='http://'+str(host):raise APIError('Permintaan lintas alamat ditolak.',403)
        if get and op=='status':
            with db() as c:need=not c.execute('SELECT 1 FROM users LIMIT 1').fetchone()
            return self.send(200,{'needsSetup':need,'local':os.getenv('SBI_DOCKER')!='1' and self.client_address[0] in ('127.0.0.1','::1'),'setupCodeRequired':need and store_setup.enabled(),'version':'3.6.4'})
        if not get and op=='setup':
            store=store_setup.enabled()
            require(store or (os.getenv('SBI_DOCKER')!='1' and self.client_address[0] in ('127.0.0.1','::1')),'Buat administrator pertama dari localhost pada komputer server.',403)
            d=self.body();password=d.get('password','')
            if store:
                # Check the persistent guard independently of the code file.
                with db() as c:
                    require(not c.execute('SELECT 1 FROM users LIMIT 1').fetchone(),'Administrator sudah dibuat. Silakan login.',409)
                key=self.client_address[0]
                with lock:
                    now_t=time.monotonic()
                    for k,v in list(setup_attempts.items()):
                        if now_t-v[-1]>=60:setup_attempts.pop(k,None)
                    prev=setup_attempts.setdefault(key,[])
                    require(len(prev)<8,'Terlalu banyak percobaan setup. Tunggu 1 menit.',429)
                    prev.append(now_t)
                require(store_setup.valid(DB,d.get('setupCode')),'Kode setup tidak valid. Periksa terminal CasaOS.',403)
            require(isinstance(password,str) and 10<=len(password)<=128,'Password minimal 10 dan maksimal 128 karakter.')
            with db() as c:
                c.execute('BEGIN IMMEDIATE')
                require(not c.execute('SELECT 1 FROM users LIMIT 1').fetchone(),'Administrator sudah dibuat. Silakan login.',409)
                c.execute('INSERT INTO users VALUES(?,?,?)',('admin',password_hash(password),'admin'))
                if txt(d.get('fullName')):set_full_name(c,'admin',txt(d.get('fullName')))
                c.execute('INSERT INTO audit VALUES(?,?,?)',(now(),'admin','setup administrator'))
            if store:
                store_setup.consume(DB)
                with lock:setup_attempts.clear()
            return self.signin('admin','admin')
        if not get and op=='login':
            d=self.body();name=txt(d.get('name'),64);password=d.get('password','')
            require(isinstance(password,str) and len(password)<=128,'Username atau password salah.',401)
            key=self.client_address[0]
            with lock:
                prev=[x for x in attempts.get(key,[]) if time.time()-x<60];attempts[key]=prev
                require(len(prev)<10,'Terlalu banyak percobaan. Coba kembali setelah 1 menit.',429)
                prev.append(time.time())
            with db() as c:u=c.execute('SELECT * FROM users WHERE name=?',(name,)).fetchone()
            require(u is not None and check_password(u['password'],password),'Username atau password salah.',401)
            with lock:attempts.pop(key,None)
            return self.signin(u['name'],u['role'])
        s=self.session();user=s['user'];role=s['role']
        if not get:require(hmac.compare_digest(self.headers.get('X-CSRF',''),s['csrf']),'Sesi tidak valid. Login kembali.',403)
        if get and op=='session':
            with db() as c:return self.send(200,{**{k:s[k] for k in ('user','role','csrf')},'fullName':display_name(c,user)})
        if not get and op=='logout':
            with lock:sessions.pop(self.token(),None)
            return self.send(200,{'ok':True},extra={'Set-Cookie':'sbi_session=; HttpOnly; SameSite=Strict; Path=/; Max-Age=0'})
        if db_restore.route(self,op,get,user,role,sys.modules[__name__]) is not False:return
        if atx.route(self,op,get,user,role,sys.modules[__name__]) is not False:return
        if adv.route(self,op,get,user,role,sys.modules[__name__]) is not False:return
        if get and op=='ocr/status':
            ready,msg=ocr.availability()
            return self.send(200,{'ready':ready,'message':msg})
        if not get and op=='ocr/scan':
            d=self.body()
            try:result=ocr.scan_data_url(d.get('photo'))
            except ocr.ScanError as e:raise APIError(str(e),422)
            return self.send(200,result)
        if op=='transactions':
            if get:
                with db() as c:return self.send(200,[public(r) for r in c.execute('SELECT * FROM tx ORDER BY no DESC')])
            d=self.body()
            try:ident=str(uuid.UUID(d['id']));dt.date.fromisoformat(d['tanggal'])
            except (ValueError,AttributeError,KeyError,TypeError):raise APIError('ID atau tanggal transaksi tidak valid.')
            fields=['supir','nopol','hp','jabatan','pallet'];qty=whole(d.get('jumlah'));received=whole(d.get('terima'))
            require(1<=received<=qty<=100000,'Jumlah diterima harus antara 1 dan jumlah dipinjam.')
            require(all(txt(d.get(k)) for k in fields),'Lengkapi data peminjam dan penerima.')
            require(image(d.get('sig0'),200000) and image(d.get('sig1'),200000),'Tanda tangan peminjam dan petugas wajib diisi.')
            require(not d.get('photo') or image(d['photo'],600000),'Foto terlalu besar atau format tidak valid.')
            clean={k:txt(d.get(k)) for k in fields};clean.update(id=ident,tanggal=d['tanggal'],jumlah=qty,terima=received,catatan=txt(d.get('catatan'),400),sig0=d['sig0'],sig1=d['sig1'],photo=d.get('photo',''));clean['nopol']=clean['nopol'].upper()[:20]
            no_do=d.get('no_do','');require(isinstance(no_do,str) and len(no_do.strip())<=24,'Nomor DO maksimal 24 digit.');no_do=no_do.strip();distributor=txt(d.get('distributor'),100)
            require(not no_do or bool(re.fullmatch(r'\d{1,24}',no_do)),'Nomor DO harus berupa angka (maksimal 24 digit).')
            transporter=d.get('transporter','');require(isinstance(transporter,str) and len(transporter.strip())<=100 and not any(ord(ch)<32 for ch in transporter.strip()),'Transporter maksimal 100 karakter, satu baris.')
            clean.update(no_do=no_do,distributor=distributor,transporter=transporter.strip())
            with db() as c:
                c.execute('BEGIN IMMEDIATE');r=c.execute('SELECT * FROM tx WHERE id=?',(ident,)).fetchone()
                if r:result=public(r,True);status=200
                else:
                    require(not c.execute('SELECT 1 FROM tx_admin_archive WHERE id=?',(ident,)).fetchone(),'Transaksi telah diarsipkan oleh Admin.',409)
                    clean.update(petugas=display_name(c,user),petugas_username=user)
                    no=atx.next_no(c)
                    c.execute('INSERT INTO tx(id,no,data) VALUES(?,?,?)',(ident,no,json.dumps(clean,ensure_ascii=False)))
                    adv.learn(c,clean);event(c,ident,'create',f'Peminjaman {qty} pcs',user);queue_auto_approval(c,ident);result=public(c.execute('SELECT * FROM tx WHERE id=?',(ident,)).fetchone(),True);status=201
            return self.send(status,result)
        if get and op=='approval/queue':
            with db() as c:
                pending=[public(r) for r in c.execute('SELECT * FROM tx WHERE approved=0 ORDER BY no DESC') if not json.loads(r['data']).get('legacy_import')]
                return self.send(200,{'count':len(pending),'items':[{'id':r['id'],'number':r['number'],'tanggal':r['tanggal'],'jumlah':r['jumlah'],'supir':r.get('supir',''),'nopol':r.get('nopol',''),'transporter':r.get('transporter',''),'petugas':r.get('petugas','')} for r in pending]})
        request_approval=re.fullmatch(r'transactions/([0-9a-fA-F-]{36})/(approval-info|approval-notify)',op)
        if request_approval:
            ident,action=request_approval.groups()
            d=self.body() if not get else {}
            with db() as c:
                if not get:c.execute('BEGIN IMMEDIATE')
                row=c.execute('SELECT * FROM tx WHERE id=?',(ident,)).fetchone()
                require(row is not None,'Transaksi tidak ditemukan.',404)
                r=public(row)
                require(not r.get('legacy_import'),'Saldo historis tidak memiliki berita acara asli untuk approval.',409)
                if get and action=='approval-info':
                    msg=approval_message(r);contacts=approval_contacts(c)
                    logs={a['number']:dict(a) for a in c.execute('SELECT number,status,message_id,detail,updated FROM approval_notifications WHERE txid=?',(ident,))}
                    for a in contacts:
                        a['chatUrl']='https://wa.me/'+a['number']+'?'+urlencode({'text':msg})
                        a['log']=logs.get(a['number'])
                    return self.send(200,{'approved':r['approved'],'ready':approval_ready(),'contacts':contacts,'message':msg})
                if not get and action=='approval-notify':
                    require(not r['approved'],'Transaksi sudah disetujui.',409)
                    require(approval_ready(),'Konfigurasi WhatsApp Business API dan template approval diperlukan.',503)
                    a=next((a for a in approval_contacts(c) if a['name']==d.get('recipient')),None)
                    require(a and a['number']==d.get('confirmedNumber') and d.get('consent') is True,'Konfirmasi kontak dan izin penerima diperlukan.')
                    old=c.execute('SELECT status FROM approval_notifications WHERE txid=? AND number=?',(ident,a['number'])).fetchone()
                    require(not old or old['status'] in ('failed','canceled'),'Notifikasi sudah diantrekan/dikirim atau status tidak pasti. Periksa chat.',409)
                    if old:c.execute("DELETE FROM approval_notifications WHERE txid=? AND number=?",(ident,a['number']))
                    queue_approval(c,ident,a,'manual')
                    c.execute('INSERT INTO audit VALUES(?,?,?)',(now(),user,'Antrekan WA approval '+ba(r)+' ke '+a['name']))
                    return self.send(202,{'status':'queued'})
            raise APIError('Metode tidak diizinkan.',405)
        # Return proof and current balance summary are separate from the original loan document.
        return_doc=re.fullmatch(r'return-receipts/([0-9a-fA-F-]{36})/(pdf-a5|share-info|send-whatsapp)',op)
        return_summary=re.fullmatch(r'transactions/([0-9a-fA-F-]{36})/return-summary/(pdf-a5|share-info|send-whatsapp)',op)
        if return_doc or return_summary:
            ident,action=(return_doc or return_summary).groups()
            revision_token=None
            with db() as c:
                if return_doc:
                    row=c.execute('SELECT * FROM return_receipts WHERE id=?',(ident,)).fetchone()
                    require(row is not None,'Bukti pengembalian tidak ditemukan.',404)
                    r=json.loads(row['data'])
                    require(c.execute('SELECT 1 FROM tx WHERE id=?',(r['txid'],)).fetchone(),'Transaksi telah diarsipkan oleh Admin.',404)
                else:
                    row=c.execute('SELECT * FROM tx WHERE id=?',(ident,)).fetchone()
                    require(row is not None,'Transaksi tidak ditemukan.',404)
                    revision_token=atx.token(row)
                    tx=public(row);require(tx['returned']>0,'Belum ada pengembalian tercatat.')
                    last=c.execute("SELECT at FROM mobile_events WHERE uuid=? AND kind='return' ORDER BY id DESC LIMIT 1",(ident,)).fetchone()
                    r=rr.summary(tx,last['at'] if last else '')
            return self.serve_document(get,action,r['txid'],r.get('hp'),r.get('supir'),rr.filename(r),lambda:rr.pdf(r),rr.message(r),user,'REKAP PENGEMBALIAN' if r['summary'] else 'BUKTI PENGEMBALIAN',rr.code(r),revision_token)
        # Canonical original loan receipt, unchanged route and geometry.
        document=re.fullmatch(r'transactions/([0-9a-fA-F-]{36})/(pdf-a5|share-info|send-whatsapp)',op)
        if document:
            ident,action=document.groups()
            with db() as c:
                row=c.execute('SELECT * FROM tx WHERE id=?',(ident,)).fetchone()
                require(row is not None,'Transaksi tidak ditemukan.',404)
                r=public(row,True)
                require(not r.get('legacy_import'),'Saldo historis tidak memiliki berita acara asli.',409)
            return self.serve_document(get,action,ident,r.get('hp'),r.get('supir'),pdf_filename(r),lambda:receipt_pdf(r),wa.message(r),user,'BUKTI PEMINJAMAN','BA/'+str(r['tanggal'])[:4]+'/'+str(r['number']).zfill(6),r['revisionToken'])
        m=re.fullmatch(r'transactions/([0-9a-fA-F-]{36})(?:/(return|approve))?',op)
        if m:
            ident,action=m.groups()
            if get and action is None:
                with db() as c:
                    r=c.execute('SELECT * FROM tx WHERE id=?',(ident,)).fetchone();require(r is not None,'Transaksi tidak ditemukan.',404)
                    d=public(r,True);d['events']=[dict(e) for e in c.execute('SELECT kind,detail,at FROM mobile_events WHERE uuid=? ORDER BY id DESC',(ident,))];d['return_receipts']=[json.loads(e['data']) for e in c.execute('SELECT data FROM return_receipts WHERE txid=? ORDER BY no DESC',(ident,))]
                return self.send(200,d)
            if not get and action:
                d=self.body()
                with db() as c:
                    c.execute('BEGIN IMMEDIATE')
                    r=c.execute('SELECT * FROM tx WHERE id=?',(ident,)).fetchone();require(r is not None,'Transaksi tidak ditemukan.',404);data=json.loads(r['data'])
                    receipt=None
                    if action=='return':
                        request_id=d.get('requestId')
                        if request_id:
                            try:request_id=str(uuid.UUID(request_id))
                            except (ValueError,TypeError,AttributeError):raise APIError('ID pengembalian tidak valid.')
                        else:request_id=str(uuid.uuid4())
                        old=c.execute('SELECT * FROM return_receipts WHERE request_id=?',(request_id,)).fetchone()
                        if old:
                            require(old['txid']==ident,'ID pengembalian sudah digunakan.',409)
                            receipt=json.loads(old['data'])
                            require(receipt['qty']==whole(d.get('qty')),'Data pengembalian tidak sesuai permintaan sebelumnya.',409)
                        else:
                            if data.get('admin_revision'):require(d.get('revisionToken')==atx.token(r),'Data telah berubah. Buka ulang detail transaksi.',409)
                            qty=whole(d.get('qty'));require(1<=qty<=int(data['jumlah'])-r['returned'],'Jumlah kembali melebihi sisa pallet.')
                            at=now();rid=str(uuid.uuid4());no=c.execute('SELECT COALESCE(MAX(no),0)+1 FROM return_receipts').fetchone()[0]
                            receipt=rr.snapshot(public(r),rid,no,qty,r['returned']+qty,at,display_name(c,user),txt(d.get('note'),200))
                            receipt['recorded_by_username']=user
                            c.execute('UPDATE tx SET returned=returned+? WHERE id=?',(qty,ident))
                            c.execute('INSERT INTO return_receipts(id,no,txid,request_id,data,at) VALUES(?,?,?,?,?,?)',(rid,no,ident,request_id,json.dumps(receipt,ensure_ascii=False),at))
                            event(c,ident,'return',rr.code(receipt)+f' · Pengembalian {qty} pcs'+(' · '+receipt['note'] if receipt['note'] else ''),user)
                    elif action=='approve':
                        if data.get('admin_revision'):require(d.get('revisionToken')==atx.token(r),'Data telah berubah. Buka ulang detail transaksi.',409)
                        require(not data.get('legacy_import'),'Saldo historis tidak dapat di-approval sebagai berita acara asli.',409);require(role in ('admin','leader'),'Hanya admin atau Team Leader.',403);require(not r['approved'],'Transaksi telah disetujui.',409);require(image(d.get('signature'),200000),'Tanda tangan Team Leader wajib diisi.')
                        data.update(leader=display_name(c,user),leader_username=user,sig2=d['signature']);c.execute('UPDATE tx SET approved=1,data=? WHERE id=?',(json.dumps(data,ensure_ascii=False),ident));event(c,ident,'approve','Disetujui: '+data['leader'],user);c.execute("UPDATE approval_notifications SET status='canceled',detail='Transaksi sudah disetujui',updated=? WHERE txid=? AND status='queued'",(now(),ident))
                    result=public(c.execute('SELECT * FROM tx WHERE id=?',(ident,)).fetchone(),True)
                    if receipt is not None:result['return_receipt']=receipt
                return self.send(200,result)
        if op=='users/approval-contact' and not get:
            require(role=='admin','Hanya administrator.',403)
            d=self.body();name=txt(d.get('name'),64);raw=txt(d.get('number'),32);n=wa.normalize_number(raw)
            enabled=d.get('autoEnabled') is True
            require(not raw or n,'Nomor WhatsApp tidak valid.')
            require(not enabled or (n and d.get('consent') is True),'Pengiriman otomatis memerlukan nomor dan persetujuan penerima.')
            with db() as c:
                c.execute('BEGIN IMMEDIATE')
                account=c.execute('SELECT role FROM users WHERE name=?',(name,)).fetchone()
                require(account and account['role']=='leader','Pilih akun Team Leader yang terdaftar.',404)
                if not n:c.execute('DELETE FROM approval_contacts WHERE username=?',(name,))
                else:
                    require(not c.execute('SELECT 1 FROM approval_contacts WHERE number=? AND username<>?',(n,name)).fetchone(),'Nomor ini sudah dipakai akun Team Leader lain.',409)
                    c.execute('INSERT INTO approval_contacts VALUES(?,?,?) ON CONFLICT(username) DO UPDATE SET number=excluded.number,auto_enabled=excluded.auto_enabled',(name,n,int(enabled)))
                c.execute('INSERT INTO audit VALUES(?,?,?)',(now(),user,'Atur kontak approval WA '+name+' (auto='+str(enabled)+')'))
            return self.send(200,{'ok':True})
        if op=='users/profile' and not get:
            require(role=='admin','Hanya administrator.',403)
            d=self.body();name=txt(d.get('name'),64);full_name=txt(d.get('fullName'))
            require(bool(full_name),'Nama lengkap wajib diisi.')
            with db() as c:
                require(c.execute('SELECT 1 FROM users WHERE name=?',(name,)).fetchone(),'Pengguna tidak ditemukan.',404)
                set_full_name(c,name,full_name)
                c.execute('INSERT INTO audit VALUES(?,?,?)',(now(),user,'Ubah nama lengkap akun '+name+' menjadi '+full_name))
            return self.send(200,{'ok':True,'name':name,'fullName':full_name})
        if op=='users':
            require(role=='admin','Hanya administrator.',403)
            if get:
                with db() as c:return self.send(200,[dict(r) for r in c.execute('SELECT u.name,u.role,COALESCE(p.full_name,u.name) AS fullName,a.number AS approvalNumber,COALESCE(a.auto_enabled,0) AS approvalAuto FROM users u LEFT JOIN user_profiles p ON p.username=u.name LEFT JOIN approval_contacts a ON a.username=u.name ORDER BY u.name')])
            d=self.body();name=txt(d.get('name'),64);p=d.get('password','');r=d.get('role')
            require(bool(re.fullmatch(r'[A-Za-z0-9_.-]{3,64}',name)),'Username minimal 3 karakter, tanpa spasi.')
            require(isinstance(p,str) and 10<=len(p)<=128 and r in ('admin','leader','petugas'),'Password minimal 10 karakter dan role harus valid.')
            with db() as c:
                try:c.execute('INSERT INTO users VALUES(?,?,?)',(name,password_hash(p),r))
                except sqlite3.IntegrityError:raise APIError('Username sudah digunakan.',409)
                if txt(d.get('fullName')):set_full_name(c,name,txt(d.get('fullName')))
                c.execute('INSERT INTO audit VALUES(?,?,?)',(now(),user,'user '+name+' ('+r+')'))
            return self.send(201,{'ok':True})
        if op=='events' and get:
            require(role=='admin','Hanya administrator.',403)
            with db() as c:return self.send(200,[dict(r) for r in c.execute('SELECT e.*,COALESCE(t.no,a.no) AS number FROM mobile_events e LEFT JOIN tx t ON t.id=e.uuid LEFT JOIN tx_admin_archive a ON a.id=e.uuid ORDER BY e.id DESC LIMIT 500')])
        if op=='backup-db' and get:
            require(role=='admin','Hanya administrator.',403)
            return self.send(200,make_backup(),'application/x-sqlite3',{'Content-Disposition':'attachment; filename="pallet-backup.db"'})
        if op=='backup' and get:
            require(role=='admin','Hanya administrator.',403)
            with db() as c:return self.send(200,{'version':3,'exportedAt':now(),'transactions':[public(r,True) for r in c.execute('SELECT * FROM tx ORDER BY no')],'events':[dict(r) for r in c.execute('SELECT * FROM mobile_events ORDER BY id')],'returnReceipts':[json.loads(r['data']) for r in c.execute('SELECT * FROM return_receipts ORDER BY no')]})
        if op=='excel-outstanding' and get:
            q=parse_qs(urlsplit(self.path).query);start=q.get('start',[''])[0];end=q.get('end',['9999'])[0]
            require(start<=end,'Tanggal mulai melebihi tanggal akhir.')
            with db() as c:records=[public(r) for r in c.execute('SELECT * FROM tx ORDER BY no')]
            as_of=dt.datetime.now(dt.timezone(dt.timedelta(hours=7))).date()
            rows=outstanding_rows(records,as_of,start,end)
            return self.send(200,xlsx_outstanding(rows),'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',{'Content-Disposition':f'attachment; filename="Outstanding-Pallet-{as_of.isoformat()}.xlsx"'})
        if op=='excel' and get:
            q=parse_qs(urlsplit(self.path).query);start=q.get('start',[''])[0];end=q.get('end',['9999'])[0]
            require(start<=end,'Tanggal mulai melebihi tanggal akhir.')
            rows=[['Nomor BA','Tanggal','Supir','Nopol','No HP','Petugas','Jabatan','Jenis Pallet','Dipinjam','Diterima','Kembali','Outstanding','Approval','Team Leader','No DO','Nama Distributor','Transporter']]
            with db() as c:
                for r in c.execute('SELECT * FROM tx ORDER BY no'):
                    d=public(r)
                    if start<=d['tanggal']<=end:rows.append([adv.ref(d),d['tanggal'],d.get('supir'),d.get('nopol'),d.get('hp'),d.get('petugas'),d.get('jabatan'),d.get('pallet'),d['jumlah'],d['terima'],d['returned'],d['jumlah']-d['returned'],'Saldo historis' if d.get('legacy_import') else 'Disetujui' if d['approved'] else 'Menunggu',d.get('leader'),d.get('no_do',''),d.get('distributor',''),d.get('transporter','')])
            return self.send(200,xlsx(rows),'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',{'Content-Disposition':'attachment; filename="Rekap-Pallet.xlsx"'})
        raise APIError('Aksi tidak tersedia.',404)

def check_database(path):
    """Read-only validation. All SQLite handles are closed before file operations."""
    path=Path(path).resolve()
    if not path.is_file():raise RuntimeError('File database tidak ditemukan: '+str(path))
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True,timeout=15)) as c:
        needed={'users':{'name','password','role'},'tx':{'id','no','data','returned','approved'}}
        for table,columns in needed.items():
            if not columns.issubset({r[1] for r in c.execute(f'PRAGMA table_info({table})')}):
                raise RuntimeError('Struktur database tidak sesuai dengan SBI Pallet V1.0/V3.')
        result=c.execute('PRAGMA integrity_check').fetchall()
        if result!=[('ok',)]:raise RuntimeError('Database tidak lolos pemeriksaan integritas.')
        return {'users':c.execute('SELECT COUNT(*) FROM users').fetchone()[0],
                'tx':c.execute('SELECT COUNT(*) FROM tx').fetchone()[0]}

def import_old(source=None):
    """Snapshot existing DB read-only, validate before publishing. Never overwrite."""
    if source is None:
        print('Pilih database versi TERAKHIR yang berisi transaksi Anda. Hentikan server lama terlebih dahulu.')
        if os.name=='nt':
            try:
                import tkinter as tk
                from tkinter import filedialog
                root=tk.Tk();root.withdraw();root.attributes('-topmost',True)
                try:
                    selected=filedialog.askopenfilename(title='Pilih pallet.db dari aplikasi versi terakhir',initialdir=str(Path.home()/'Downloads'),filetypes=[('Database SQLite','*.db'),('Semua file','*.*')])
                finally:root.destroy()
                if selected:source=selected
                else:raise RuntimeError('Pemilihan database dibatalkan. Tidak ada file yang diubah.')
            except RuntimeError:raise
            except Exception:
                print('Pemilih file tidak tersedia. Masukkan lokasi secara manual.')
        if source is None:
            print('Tips: drag-and-drop file pallet.db dari Explorer menuju CMD.')
            received=input('Lokasi pallet.db versi terakhir: ').strip().strip('"')
            if not received:raise RuntimeError('Tidak ada database yang dipilih.')
            source=received
    source=Path(source).expanduser().resolve()
    if not source.is_file():raise RuntimeError('File database lama tidak ditemukan.')
    if DB.exists():raise RuntimeError('Database tujuan sudah ada. Import dibatalkan agar data tidak ditimpa. Jalankan CHECK_DATABASE.bat untuk mengecek database yang ada, atau gunakan folder baru.')
    if source==DB:raise RuntimeError('Lokasi sumber dan tujuan sama.')
    DB.parent.mkdir(parents=True,exist_ok=True)
    fd,tempname=tempfile.mkstemp(prefix='pallet-import-',suffix='.tmp',dir=str(DB.parent))
    os.close(fd)
    temporary=Path(tempname)
    completed=False
    try:
        # Context manager sqlite3.Connection only commits/rolls back; closing() ACTUALLY closes it.
        # Close source and destination explicitly before attempting filesystem operations (Windows).
        print('Menyalin database secara read-only...',flush=True)
        with closing(sqlite3.connect(source.as_uri()+'?mode=ro',uri=True,timeout=15)) as src:
            needed={'users':{'name','password','role'},'tx':{'id','no','data','returned','approved'}}
            for table,columns in needed.items():
                if not columns.issubset({r[1] for r in src.execute(f'PRAGMA table_info({table})')}):
                    raise RuntimeError('Struktur database tidak sesuai dengan SBI Pallet V1.0/V3.')
            with closing(sqlite3.connect(str(temporary),timeout=15)) as dst:
                src.backup(dst,pages=128,sleep=.1)
                dst.commit()
                # Ensure this standalone snapshot is not dependent on WAL sidecars.
                dst.execute('PRAGMA journal_mode=DELETE')
        counts=check_database(temporary)
        # Windows rename is non-overwriting. On POSIX link is atomic and non-overwriting.
        for attempt in range(8):
            try:
                if os.name=='nt':os.rename(temporary,DB)
                else:os.link(temporary,DB)
                completed=True
                break
            except FileExistsError:raise RuntimeError('Database tujuan sudah ada. Tidak ada file yang ditimpa.')
            except PermissionError:
                if attempt==7:raise
                time.sleep(.3*(attempt+1))
        print('IMPORT SELESAI. Database sumber asli tidak diubah.')
        print('Akun pengguna: '+str(counts['users'])+' | Transaksi: '+str(counts['tx']))
        print('Database baru: '+str(DB))
    finally:
        # No open DB handles at this point. A leftover temporary file is harmless.
        if temporary.exists():
            for attempt in range(8):
                try:temporary.unlink();break
                except FileNotFoundError:break
                except PermissionError:
                    if attempt==7:
                        print('Catatan: file sementara belum bisa dibersihkan: '+str(temporary))
                        break
                    time.sleep(.3*(attempt+1))

def lan_addresses():
    found=set()
    try:
        for a in socket.getaddrinfo(socket.gethostname(),None,socket.AF_INET):
            ip=a[4][0]
            if not ip.startswith('127.'):found.add(ip)
    except OSError:pass
    return sorted(found)
def main():
    global DB
    p=argparse.ArgumentParser();p.add_argument('--port',type=int,default=8082);p.add_argument('--strict-port',action='store_true');p.add_argument('--db',type=Path,default=DB);p.add_argument('--no-browser',action='store_true');p.add_argument('--import-old',nargs='?',const='');p.add_argument('--check-db',action='store_true');p.add_argument('--check-ocr',action='store_true');p.add_argument('--whatsapp-config',action='store_true');args=p.parse_args();DB=args.db.resolve()
    if args.check_ocr:
        ready,msg=ocr.availability();print(msg);return 0 if ready else 1
    if args.check_db:
        try:
            counts=check_database(DB)
            print('DATABASE OK - Integritas lulus. Akun: '+str(counts['users'])+' | Transaksi: '+str(counts['tx']))
            return 0
        except Exception as e:print('DATABASE BELUM SIAP:',e);return 1
    if args.import_old is not None:
        try:import_old(args.import_old or None);return 0
        except Exception as e:print('IMPORT GAGAL:',e);return 1
    if args.whatsapp_config:
        print('KONFIGURASI WHATSAPP BUSINESS API (opsional; token hanya untuk sesi server ini).')
        print('Gunakan kredensial resmi Meta. Jangan bagikan token kepada siapa pun.')
        os.environ['SBI_WA_API_VERSION']=input('Graph API version (contoh vXX.0, lihat dashboard Meta): ').strip()
        os.environ['SBI_WA_PHONE_NUMBER_ID']=input('WhatsApp Business Phone Number ID: ').strip()
        os.environ['SBI_WA_ACCESS_TOKEN']=getpass.getpass('Access token Meta (tidak terlihat): ').strip()
        if wa.config() is None:print('Konfigurasi belum valid. Server tidak dimulai.');return 1
        print('Opsional: template approval yang sudah disetujui Meta, 3 parameter body: nomor BA, jumlah, nama petugas.')
        os.environ['SBI_WA_APPROVAL_TEMPLATE']=input('Nama template approval (Enter untuk nonaktifkan WA approval otomatis): ').strip()
        if os.environ['SBI_WA_APPROVAL_TEMPLATE']:
            os.environ['SBI_WA_APPROVAL_LANGUAGE']=input('Kode bahasa template (Enter = id): ').strip() or 'id'
            if not wa.approval_template():print('Nama/kode template tidak valid; WA approval otomatis nonaktif.')
        print('Konfigurasi tersedia. WA approval otomatis hanya untuk kontak yang diaktifkan dan menyetujui.')
    init();db_restore.cleanup_start(sys.modules[__name__]);server=None
    for port in range(args.port,args.port+(1 if args.strict_port else 10)):
        try:server=ThreadingHTTPServer(('0.0.0.0',port),Handler);break
        except OSError as e:print(f'Port {port} tidak dapat digunakan, mencoba berikutnya...',flush=True)
    if server is None:print('Tidak ada port tersedia. Tutup server lain lalu coba lagi.');return 1
    local=f'http://localhost:{port}'
    print('\n'+'='*60+'\nSBI PALLET MANAGEMENT V3.6.4 - SERVER AKTIF\n'+ '='*60,flush=True)
    print('Komputer: '+local,flush=True)
    for addr in lan_addresses():print(f'HP (jaringan lokal): http://{addr}:{port}',flush=True)
    print(f'Database: {DB}\nJangan tutup CMD selama digunakan. Ctrl+C untuk berhenti.\nGunakan jaringan internal tepercaya; jangan buka port ke internet.',flush=True)
    if not args.no_browser:
        threading.Timer(.5,lambda:webbrowser.open(local)).start()
    # A process interrupted after sending might have sent a message. Do not retry automatically.
    with db() as c:
        c.execute("UPDATE wa_log SET status='uncertain' WHERE status='processing'")
        c.execute("UPDATE approval_notifications SET status='uncertain',detail='Server sebelumnya berhenti saat mengirim. Periksa chat.',updated=? WHERE status='sending'",(now(),))
    stop=threading.Event()
    worker=threading.Thread(target=approval_worker,args=(stop,),daemon=True);worker.start()
    advanced_worker=threading.Thread(target=adv.worker,args=(sys.modules[__name__],stop),daemon=True);advanced_worker.start()
    def stop_signal(signum,frame):raise KeyboardInterrupt
    if threading.current_thread() is threading.main_thread():signal.signal(signal.SIGTERM,stop_signal)
    try:server.serve_forever()
    except KeyboardInterrupt:print('\nServer dihentikan.')
    finally:stop.set();server.server_close();worker.join(timeout=45);advanced_worker.join(timeout=45)
    return 0
if __name__=='__main__':sys.exit(main())
