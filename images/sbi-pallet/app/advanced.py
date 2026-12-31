"""V3.6.0 additive extension. All dates/schedules use WIB."""
import base64, datetime as dt, io, json, os, re, sqlite3, tempfile, uuid, zipfile
from contextlib import closing
from pathlib import Path
from urllib.parse import urlencode
from xml.etree import ElementTree as ET
import whatsapp_cloud as wa
from pdf_a5 import ba
WIB=dt.timezone(dt.timedelta(hours=7))
DEFAULTS=dict(overdueDays=7,reminderEnabled=False,reminderInterval=7,reminderTime='09:00',templateName='',templateLanguage='id',templateApproved=False,backupEnabled=True,backupTime='02:00')
CATEGORIES=('transporter','distributor','supir','nopol')
def clock():return dt.datetime.now(WIB)
def age(r,today):
    try:return max(0,(today-dt.date.fromisoformat(r['tanggal'])).days)
    except (ValueError,TypeError,KeyError):return None
def balance(r):return max(0,r['jumlah']-r['returned'])
def ref(r):return ('HIST/'+str(r['number']).zfill(6)) if r.get('legacy_import') else ba(r)
def clean(x,n=100):return ' '.join(str(x or '').split())[:n]
def key(x):return clean(x).casefold()
def init(c):
    c.executescript("""
CREATE TABLE IF NOT EXISTS master_entries(category TEXT NOT NULL,k TEXT NOT NULL,label TEXT NOT NULL,active INTEGER NOT NULL DEFAULT 1,PRIMARY KEY(category,k));
CREATE TABLE IF NOT EXISTS reminder_consent(txid TEXT PRIMARY KEY,number TEXT NOT NULL,active INTEGER NOT NULL,note TEXT NOT NULL,by_user TEXT NOT NULL,at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS reminder_logs(txid TEXT NOT NULL,day TEXT NOT NULL,number TEXT NOT NULL,status TEXT NOT NULL,message_id TEXT,at TEXT NOT NULL,PRIMARY KEY(txid,day));
""")
    if not c.execute("SELECT 1 FROM settings WHERE key='v360_master_seed'").fetchone():
        for r in c.execute('SELECT data FROM tx'):learn(c,json.loads(r[0]))
        c.execute("INSERT INTO settings VALUES('v360_master_seed','1')")
def learn(c,r):
    for cat in CATEGORIES:
        label=clean(r.get(cat),20 if cat=='nopol' else 100)
        if label:c.execute('INSERT OR IGNORE INTO master_entries VALUES(?,?,?,1)',(cat,key(label),label))
def settings(c):
    row=c.execute("SELECT value FROM settings WHERE key='v360_settings'").fetchone()
    return {**DEFAULTS,**(json.loads(row[0]) if row else {})}
def store(c,k,v):c.execute('INSERT INTO settings VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value',(k,json.dumps(v,ensure_ascii=False)))
def getstore(c,k,default=None):
    row=c.execute('SELECT value FROM settings WHERE key=?',(k,)).fetchone()
    return json.loads(row[0]) if row else default
def records(c,ctx):
    return [ctx.public(r) for r in c.execute('SELECT * FROM tx ORDER BY no')]
def analytics(rows,s,today):
    groups={k:{} for k in ('transporter','distributor')}; buckets=[{'label':l,'count':0,'qty':0} for l in ('0–7','8–14','15–30','>30','Tidak valid')]
    overdue=[]; total=0
    for r in rows:
        n=balance(r)
        if not n:continue
        a=age(r,today);total+=n
        b=buckets[4 if a is None else 0 if a<=7 else 1 if a<=14 else 2 if a<=30 else 3];b['count']+=1;b['qty']+=n
        for k,g in groups.items():
            label=clean(r.get(k)) or '(Belum diisi)';item=g.setdefault(key(label),{'label':label,'qty':0,'count':0,'overdueQty':0});item['qty']+=n;item['count']+=1
            if a is not None and a>s['overdueDays']:item['overdueQty']+=n
        if a is not None and a>s['overdueDays']:overdue.append(dict(id=r['id'],ref=ref(r),supir=r.get('supir',''),nopol=r.get('nopol',''),transporter=r.get('transporter',''),distributor=r.get('distributor',''),qty=n,age=a))
    overdue.sort(key=lambda r:r['age'],reverse=True)
    return dict(asOf=today.isoformat(),days=s['overdueDays'],qty=total,buckets=buckets,groups={k:sorted(g.values(),key=lambda r:-r['qty']) for k,g in groups.items()},overdue=overdue)
def canonical(r):
    return (r.get('tanggal',''),re.sub(r'\s+','',str(r.get('nopol',''))).upper(),key(r.get('supir')),key(r.get('transporter')),key(r.get('distributor')))
def colnum(ref):
    m=re.fullmatch(r'([A-Z]{1,3})[0-9]+',ref or '')
    if not m:raise ValueError('Referensi sel Excel tidak valid.')
    n=0
    for ch in m[1]:n=n*26+ord(ch)-64
    return n-1
def excel_date(v,epoch):
    v=str(v).strip()
    for fmt in ('%Y-%m-%d','%d-%m-%Y','%d-%m-%y','%d/%m/%Y','%d/%m/%y'):
        try:return dt.datetime.strptime(v,fmt).date()
        except ValueError:pass
    if re.fullmatch(r'\d{1,6}(?:\.0+)?',v):
        n=int(float(v))
        if 0<n<100000:return epoch+dt.timedelta(days=n)
    raise ValueError('Tanggal tidak valid')
def parse_excel(encoded,today):
    if not isinstance(encoded,str) or len(encoded)>7_000_000:raise ValueError('File maksimal 5 MB.')
    try:raw=base64.b64decode(encoded,validate=True)
    except Exception:raise ValueError('File Excel tidak valid.')
    ns='{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            entries=z.infolist()
            if len(entries)>300 or sum(e.file_size for e in entries)>35_000_000:raise ValueError('Isi workbook terlalu besar.')
            if any('externallinks/' in e.filename.lower() or 'vbaproject' in e.filename.lower() for e in entries):raise ValueError('Workbook dengan macro atau tautan eksternal tidak didukung.')
            def xml(name):
                data=z.read(name)
                if b'\x00' in data or re.search(br'<!\s*(DOCTYPE|ENTITY)',data,re.I):raise ValueError('XML Excel tidak aman.')
                return ET.fromstring(data)
            workbook=xml('xl/workbook.xml')
            props=workbook.find(ns+'workbookPr');epoch=dt.date(1904,1,1) if props is not None and props.get('date1904') in ('1','true') else dt.date(1899,12,30)
            sheets=workbook.findall('.//'+ns+'sheet')
            if not sheets:raise ValueError('Workbook tidak memiliki sheet.')
            rels=xml('xl/_rels/workbook.xml.rels')
            rid=sheets[0].get('{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id')
            target=next((r.get('Target') for r in rels if r.get('Id')==rid),None)
            if not target:raise ValueError('Sheet pertama tidak ditemukan.')
            path=target.lstrip('/') if target.startswith('/') else 'xl/'+target
            if not re.fullmatch(r'xl/worksheets/[A-Za-z0-9_.-]+\.xml',path):raise ValueError('Lokasi sheet tidak didukung.')
            shared=[]
            if 'xl/sharedStrings.xml' in z.namelist():shared=[''.join(t.text or '' for t in si.iter(ns+'t')) for si in xml('xl/sharedStrings.xml')]
            sheet=xml(path);rawrows=[]
            for row in sheet.findall('.//'+ns+'sheetData/'+ns+'row'):
                if len(rawrows)>=10001:raise ValueError('Maksimal 10.000 baris per file.')
                cells={}
                for c in row.findall(ns+'c'):
                    i=colnum(c.get('r'));t=c.get('t');v=c.findtext(ns+'v','')
                    if t=='s':v=shared[int(v)]
                    elif t=='inlineStr':v=''.join(x.text or '' for x in c.iter(ns+'t'))
                    elif c.find(ns+'f') is not None:v='' # Values calculated by formula are not trusted for import.
                    cells[i]=v
                if any(str(v).strip() for v in cells.values()):rawrows.append((row.get('r','?'),cells))
    except (zipfile.BadZipFile,KeyError,ET.ParseError,IndexError,TypeError,StopIteration) as e:raise ValueError('Workbook .xlsx tidak dapat dibaca.') from e
    aliases={'tanggal':('tanggal pinjam','tanggal peminjaman','tanggal'),'nopol':('nomor polisi','nopol','no polisi'),'supir':('nama supir','nama sopir','supir','sopir'),'transporter':('distributor','transporter'),'distributor':('tujuan','nama distributor'),'jumlah':('jumlah pallet','outstanding','saldo pallet'),'hp':('no hp','nomor hp','whatsapp','no wa')}
    header=None
    for idx,(_,cells) in enumerate(rawrows[:15]):
        normalized={key(v):i for i,v in cells.items()}
        h={k:next((normalized[a] for a in vals if a in normalized),None) for k,vals in aliases.items()}
        if all(h[k] is not None for k in aliases if k!='hp'):header=idx;break
    if header is None:raise ValueError('Kolom wajib: Tanggal Pinjam, Nomor Polisi, Nama Supir, Distributor, Tujuan, Jumlah Pallet (lihat template).')
    out=[];errors=[]
    for line,cells in rawrows[header+1:]:
        d={k:clean(cells.get(i,'')) for k,i in h.items()}
        try:
            date=excel_date(d['tanggal'],epoch)
            if date>today or date.year<1900:raise ValueError('Tanggal peminjaman di luar rentang.')
            if not all(d[k] for k in ('supir','nopol','transporter','distributor')):raise ValueError('Identitas wajib lengkap.')
            if len(d['nopol'])>20:raise ValueError('Nomor polisi terlalu panjang.')
            if not re.fullmatch(r'\d{1,6}(?:\.0+)?',d['jumlah']) or not 1<=int(float(d['jumlah']))<=100000:raise ValueError('Saldo pallet harus bulat positif.')
            hp=d['hp']
            if hp and not wa.normalize_number(hp):raise ValueError('Nomor HP tidak valid.')
            d.update(tanggal=date.isoformat(),jumlah=int(float(d['jumlah'])),nopol=d['nopol'].upper(),line=line)
            out.append(d)
        except ValueError as e:errors.append({'row':line,'error':str(e)})
    return out,errors
def import_plan(c,ctx,rows):
    seen={canonical(r) for r in records(c,ctx)}
    valid=[];dupes=[]
    for r in rows:
        k=canonical(r)
        if k in seen:dupes.append(r['line']);continue
        seen.add(k);valid.append(r)
    return valid,dupes
def backup_dir(ctx):return ctx.DB.parent/'backups'
def backup_files(ctx):
    folder=backup_dir(ctx)
    return [{'name':p.name,'size':p.stat().st_size} for p in sorted(folder.glob('pallet-*.db'),reverse=True) if p.is_file() and re.fullmatch(r'pallet-(?:auto|manual)-[0-9T-]+\.db',p.name)]
def snapshot(ctx,name):
    folder=backup_dir(ctx);folder.mkdir(mode=0o700,parents=True,exist_ok=True);target=folder/name
    if target.exists():return target
    fd,tmp=tempfile.mkstemp(prefix='.pallet-',dir=folder);os.close(fd)
    try:
        with ctx.db() as src,closing(sqlite3.connect(tmp)) as dst:
            src.backup(dst)
            if dst.execute('PRAGMA quick_check').fetchone()[0]!='ok':raise RuntimeError('Backup tidak lolos quick_check')
        # Atomic no-overwrite, even if a second process competed.
        try:os.link(tmp,target)
        except FileExistsError:pass
    finally:Path(tmp).unlink(missing_ok=True)
    return target
def eligible(c,r,s,today):
    a=age(r,today);n=wa.normalize_number(r.get('hp'))
    consent=c.execute('SELECT * FROM reminder_consent WHERE txid=?',(r['id'],)).fetchone()
    return bool(r['approved'] and not r.get('legacy_import') and balance(r)>0 and a is not None and a>s['overdueDays'] and n and consent and consent['active'] and consent['number']==n)
def send_reminder(cfg,s,r,today):
    vals=[clean(r.get('supir')) or '-',ref(r),str(balance(r)),str(age(r,today))]
    payload={'messaging_product':'whatsapp','recipient_type':'individual','to':'+'+wa.normalize_number(r.get('hp')),'type':'template','template':{'name':s['templateName'],'language':{'code':s['templateLanguage']},'components':[{'type':'body','parameters':[{'type':'text','text':v} for v in vals]}]}}
    result=wa.post(cfg,'messages',json.dumps(payload,ensure_ascii=False).encode(),'application/json',True)
    messages=result.get('messages',[]) if isinstance(result,dict) else []
    mid=messages[0].get('id') if messages and isinstance(messages[0],dict) else None
    if not mid:raise wa.WAError('Respons tanpa ID pesan',True)
    return mid
def reminder_tick(ctx,when):
    today=when.date();day=today.isoformat();cfg=wa.config()
    with ctx.db() as c:
        c.execute('BEGIN IMMEDIATE');s=settings(c)
        if not(cfg and s['reminderEnabled'] and s['templateApproved'] and when.strftime('%H:%M')>=s['reminderTime']):return
        if c.execute('SELECT COUNT(*) FROM reminder_logs WHERE day=?',(day,)).fetchone()[0]>=20:return
        for r in records(c,ctx):
            if not eligible(c,r,s,today):continue
            last=c.execute('SELECT day,status FROM reminder_logs WHERE txid=? ORDER BY day DESC LIMIT 1',(r['id'],)).fetchone()
            if last and (last['status'] in ('uncertain','failed','sending') or (today-dt.date.fromisoformat(last['day'])).days<s['reminderInterval']):continue
            c.execute('INSERT INTO reminder_logs VALUES(?,?,?,?,?,?)',(r['id'],day,wa.normalize_number(r['hp']),'sending',None,ctx.now()));break
        else:return
    # Check again before dispatch (the user may have returned or revoked consent).
    with ctx.db() as c:
        s=settings(c);row=c.execute('SELECT * FROM tx WHERE id=?',(r['id'],)).fetchone();current=ctx.public(row) if row else None
        if not current or not s['reminderEnabled'] or not s['templateApproved'] or not eligible(c,current,s,today) or wa.normalize_number(current['hp'])!=wa.normalize_number(r['hp']):
            c.execute("UPDATE reminder_logs SET status='canceled' WHERE txid=? AND day=?",(r['id'],day));return
        r=current
    mid=None
    try:mid=send_reminder(cfg,s,r,today);status='accepted'
    except wa.WAError as e:status='uncertain' if e.uncertain else 'failed'
    except Exception:status='uncertain'
    with ctx.db() as c:
        c.execute('UPDATE reminder_logs SET status=?,message_id=?,at=? WHERE txid=? AND day=?',(status,mid,ctx.now(),r['id'],day));ctx.event(c,r['id'],'reminder',status,'system')
def worker(ctx,stop):
    with ctx.restore_gate.shared(),ctx.db() as c:c.execute("UPDATE reminder_logs SET status='uncertain' WHERE status='sending'")
    while not stop.is_set():
        try:
            with ctx.restore_gate.shared():
                when=clock();day=when.date().isoformat()
                with ctx.db() as c:s=settings(c);last=getstore(c,'v360_backup_status',{})
                if s['backupEnabled'] and when.strftime('%H:%M')>=s['backupTime'] and last.get('day')!=day:
                    try:
                        p=snapshot(ctx,'pallet-auto-'+day+'.db');result={'day':day,'status':'ok','name':p.name}
                    except Exception:result={'day':day,'status':'failed','name':''}
                    with ctx.db() as c:store(c,'v360_backup_status',result)
                reminder_tick(ctx,when)
        except Exception as e:print('[V3.6 scheduler] '+type(e).__name__,flush=True)
        stop.wait(45)
def route(h,op,get,user,role,ctx):
    require=ctx.require
    if op=='analytics' and get:
        with ctx.db() as c:return h.send(200,analytics(records(c,ctx),settings(c),clock().date()))
    if op=='master-data':
        if get:
            with ctx.db() as c:return h.send(200,[dict(r) for r in c.execute('SELECT * FROM master_entries '+('' if role=='admin' else 'WHERE active=1 ')+'ORDER BY category,label COLLATE NOCASE')])
        require(role=='admin','Hanya administrator.',403);d=h.body();cat=d.get('category');label=clean(d.get('label'),20 if cat=='nopol' else 100)
        require(cat in CATEGORIES and label,'Kategori dan nama wajib diisi.')
        with ctx.db() as c:
            c.execute('INSERT INTO master_entries VALUES(?,?,?,?) ON CONFLICT(category,k) DO UPDATE SET label=excluded.label,active=excluded.active',(cat,key(label),label,int(d.get('active') is not False)));ctx.event(c,'master','master',cat+' '+label,user)
        return h.send(200,{'ok':True})
    if op not in ('advanced-settings','import-template','import-preview','import-commit','scheduled-backups','backup-now','reminder-logs') and not re.fullmatch(r'(reminder-info|reminder-consent|backup-file)/[A-Za-z0-9.-]+',op):return False
    if op.startswith('reminder-info/') and get:
        ident=op.split('/')[1]
        with ctx.db() as c:
            row=c.execute('SELECT * FROM tx WHERE id=?',(ident,)).fetchone();require(row,'Transaksi tidak ditemukan.',404);r=ctx.public(row);s=settings(c);a=age(r,clock().date());n=wa.normalize_number(r.get('hp'))
            consent=c.execute('SELECT * FROM reminder_consent WHERE txid=?',(ident,)).fetchone()
            msg=f"Yth. {r.get('supir','')}, saldo pallet {ref(r)} masih {balance(r)} pcs (umur {a if a is not None else '-'} hari). Mohon konfirmasi pengembalian. SBI Packing Plant Tarahan."
            url='https://wa.me/'+n+'?'+urlencode({'text':msg}) if n and balance(r)>0 and a is not None and a>s['overdueDays'] else ''
            return h.send(200,{'url':url,'number':n,'consent':bool(consent and consent['active'] and consent['number']==n),'note':consent['note'] if consent else '', 'eligible':eligible(c,r,s,clock().date()),'legacy':bool(r.get('legacy_import'))})
    require(role=='admin','Hanya administrator.',403)
    if op=='advanced-settings':
        if get:
            with ctx.db() as c:return h.send(200,{**settings(c),'waReady':bool(wa.config()),'backupStatus':getstore(c,'v360_backup_status',{})})
        d=h.body()
        with ctx.db() as c:
            s={**settings(c),**{k:d[k] for k in DEFAULTS if k in d}}
            for k in ('overdueDays','reminderInterval'):require(type(s[k]) is int and 1<=s[k]<=365,'Masukkan hari 1–365.')
            for k in ('reminderTime','backupTime'):require(isinstance(s[k],str) and re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d',s[k]),'Jam tidak valid.')
            for k in ('reminderEnabled','templateApproved','backupEnabled'):require(type(s[k]) is bool,'Pengaturan tidak valid.')
            require(isinstance(s['templateName'],str) and len(s['templateName'])<=512 and (not s['templateName'] or re.fullmatch(r'[a-z0-9_]+',s['templateName'])),'Nama template Meta tidak valid.')
            require(isinstance(s['templateLanguage'],str) and re.fullmatch(r'[a-z]{2,3}(?:_[A-Z]{2})?',s['templateLanguage']),'Kode bahasa tidak valid.')
            require(not s['reminderEnabled'] or (s['templateApproved'] and s['templateName'] and wa.config()),'Aktivasi memerlukan konfigurasi API dan template yang sudah disetujui Meta.')
            store(c,'v360_settings',s);ctx.event(c,'settings','settings','Pengaturan monitoring dan jadwal diperbarui',user)
        return h.send(200,{'ok':True})
    if op.startswith('reminder-consent/') and not get:
        ident=op.split('/')[1];d=h.body();active=d.get('active') is True;note=clean(d.get('note'),200)
        with ctx.db() as c:
            row=c.execute('SELECT * FROM tx WHERE id=?',(ident,)).fetchone();require(row,'Transaksi tidak ditemukan.',404);r=ctx.public(row);n=wa.normalize_number(r.get('hp'))
            require(not active or (n and not r.get('legacy_import') and d.get('number')==n and note and d.get('verified') is True),'Konfirmasi nomor dan bukti persetujuan peminjam diperlukan.')
            c.execute('INSERT INTO reminder_consent VALUES(?,?,?,?,?,?) ON CONFLICT(txid) DO UPDATE SET number=excluded.number,active=excluded.active,note=excluded.note,by_user=excluded.by_user,at=excluded.at',(ident,n or '',int(active),note,user,ctx.now()));ctx.event(c,ident,'reminder-consent','Aktif' if active else 'Dicabut',user)
        return h.send(200,{'ok':True})
    if op=='reminder-logs' and get:
        with ctx.db() as c:return h.send(200,[dict(r) for r in c.execute('SELECT l.*,t.no AS number_ba FROM reminder_logs l LEFT JOIN tx t ON t.id=l.txid ORDER BY l.at DESC LIMIT 200')])
    if op=='import-template' and get:return h.send(200,ctx.xlsx_outstanding(ctx.outstanding_rows([],clock().date())),'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',{'Content-Disposition':'attachment; filename="Template-Import-Outstanding.xlsx"'})
    if op in ('import-preview','import-commit') and not get:
        d=h.body()
        try:rows,errors=parse_excel(d.get('file'),clock().date())
        except ValueError as e:raise ctx.APIError(str(e))
        with ctx.db() as c:
            if op=='import-commit':c.execute('BEGIN IMMEDIATE')
            valid,dupes=import_plan(c,ctx,rows)
            result={'valid':len(valid),'duplicates':len(dupes),'errors':errors[:100],'errorCount':len(errors),'qty':sum(r['jumlah'] for r in valid),'sample':valid[:10],'duplicateRows':dupes[:100]}
            if op=='import-commit':
                require(not errors and valid and d.get('confirm') is True,'Periksa preview dan konfirmasi import; baris tidak valid harus diperbaiki.')
                no=ctx.atx.next_no(c)-1
                for r in valid:
                    no+=1;ident=str(uuid.uuid4());r['import_source_row']=r.pop('line',None);r['imported_at']=ctx.now()
                    r.update(id=ident,legacy_import=True,terima=0,pallet='Tidak tercatat',jabatan='',petugas=ctx.display_name(c,user),petugas_username=user,catatan='Saldo awal historis dari Excel; jumlah pinjam asli dan tanda tangan tidak tersedia.')
                    c.execute('INSERT INTO tx(id,no,data) VALUES(?,?,?)',(ident,no,json.dumps(r,ensure_ascii=False)));learn(c,r);ctx.event(c,ident,'import','Saldo awal '+str(r['jumlah'])+' pcs',user)
                result['imported']=len(valid)
        return h.send(200,result)
    if op=='scheduled-backups' and get:return h.send(200,backup_files(ctx))
    if op=='backup-now' and not get:
        h.body();name='pallet-manual-'+clock().strftime('%Y-%m-%dT%H%M%S')+'.db'
        try:p=snapshot(ctx,name)
        except Exception:raise ctx.APIError('Backup gagal; periksa ruang disk dan izin folder.',500)
        with ctx.db() as c:ctx.event(c,'backup','backup',name,user)
        return h.send(200,{'name':p.name})
    if op.startswith('backup-file/') and get:
        name=op.split('/')[1];require(any(x['name']==name for x in backup_files(ctx)),'Backup tidak ditemukan.',404)
        return h.send(200,(backup_dir(ctx)/name).read_bytes(),'application/x-sqlite3',{'Content-Disposition':'attachment; filename="'+name+'"'})
    raise ctx.APIError('Metode tidak diizinkan.',405)
