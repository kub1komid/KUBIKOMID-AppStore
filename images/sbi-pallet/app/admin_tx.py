"""Admin transaction corrections with intact original evidence and archive."""
import datetime as dt
import hashlib
import json
import re

SCHEMA="""
CREATE TABLE IF NOT EXISTS tx_admin_archive (
 id TEXT PRIMARY KEY,no INTEGER NOT NULL UNIQUE,data TEXT NOT NULL,
 returned INTEGER NOT NULL,approved INTEGER NOT NULL,
 deleted_at TEXT NOT NULL,deleted_by TEXT NOT NULL,reason TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS tx_admin_revisions (
 id INTEGER PRIMARY KEY,txid TEXT NOT NULL,no INTEGER NOT NULL,
 before_data TEXT NOT NULL,before_returned INTEGER NOT NULL,before_approved INTEGER NOT NULL,
 before_notifications TEXT NOT NULL,changed_at TEXT NOT NULL,changed_by TEXT NOT NULL,reason TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS ix_tx_admin_revisions_txid ON tx_admin_revisions(txid,id);
"""
def init(c):c.executescript(SCHEMA)
def next_no(c):
    return c.execute('SELECT COALESCE(MAX(no),0)+1 FROM (SELECT no FROM tx UNION ALL SELECT no FROM tx_admin_archive)').fetchone()[0]
def token(r):
    return hashlib.sha256(json.dumps([r['id'],r['no'],r['data'],r['returned'],r['approved']],ensure_ascii=False,separators=(',',':')).encode()).hexdigest()
def require_current(c,ident,provided,ctx):
    row=c.execute('SELECT * FROM tx WHERE id=?',(ident,)).fetchone()
    ctx.require(row is not None,'Transaksi tidak ditemukan atau sudah diarsipkan.',404)
    ctx.require(isinstance(provided,str) and provided==token(row),'Data telah berubah. Buka ulang detail transaksi.',409)
    return row

def check_idle(c,ident,ctx):
    # A network request already in flight cannot be recalled.
    for table,state in (('approval_notifications','sending'),('reminder_logs','sending'),('wa_log','processing')):
        ctx.require(not c.execute(f"SELECT 1 FROM {table} WHERE txid=? AND status=? LIMIT 1",(ident,state)).fetchone(),
                    'Pengiriman WhatsApp sedang berjalan. Tunggu hingga selesai, lalu coba lagi.',409)

def reason(d,ctx):
    v=d.get('reason')
    ctx.require(isinstance(v,str) and 3<=len(v.strip())<=300,'Alasan perubahan wajib diisi (3–300 karakter).')
    return v.strip()

def field(d,key,limit,ctx,required=False):
    value=d.get(key,'')
    ctx.require(isinstance(value,str) and len(value.strip())<=limit and (not required or value.strip()),
                'Kolom '+key+' tidak valid.')
    return value.strip()

def edit(c,row,d,user,ctx):
    ident=row['id'];old=json.loads(row['data']);why=reason(d,ctx);old_pub=ctx.public(row)
    check_idle(c,ident,ctx)
    historical=bool(old.get('legacy_import'))
    clean={k:field(d,k,n,ctx,req) for k,n,req in [
        ('supir',100,True),('nopol',20,True),('hp',32,not historical),
        ('jabatan',100,not historical),('pallet',100,not historical),('no_do',24,False),
        ('distributor',100,False),('transporter',100,False),('catatan',400,False)]}
    clean['nopol']=clean['nopol'].upper()
    ctx.require(not clean['no_do'] or re.fullmatch(r'\d{1,24}',clean['no_do']),'Nomor DO harus berupa angka.')
    ctx.require(not clean['hp'] or ctx.wa.normalize_number(clean['hp']),'Nomor HP tidak valid.')
    ctx.require(not any(ord(ch)<32 for ch in clean['transporter']),'Transporter harus satu baris.')
    date=d.get('tanggal')
    try:parsed=dt.date.fromisoformat(date)
    except (ValueError,TypeError):raise ctx.APIError('Tanggal tidak valid.')
    ctx.require(date==parsed.isoformat(),'Gunakan tanggal YYYY-MM-DD.')
    if not historical:
        ctx.require(date[:4]==str(old.get('tanggal',''))[:4],'Tahun BA tidak dapat diubah. Nomor berita acara dipertahankan.')
    qty=ctx.whole(d.get('jumlah'));rec=0 if historical else ctx.whole(d.get('terima'))
    ctx.require(1<=qty<=100000 and (historical or 1<=rec<=qty),'Jumlah pallet tidak valid.')
    if row['returned']>0 or c.execute('SELECT 1 FROM return_receipts WHERE txid=? LIMIT 1',(ident,)).fetchone():
        ctx.require(qty==old_pub['jumlah'] and rec==old_pub['terima'] and date==old_pub['tanggal'],
                    'Tanggal dan jumlah tidak dapat diubah setelah pengembalian tercatat. Bukti pengembalian lama dipertahankan.',409)
    clean.update(tanggal=date,jumlah=qty,terima=rec)
    ctx.require(any(clean[k]!=(old_pub.get(k) if old_pub.get(k) is not None else '') for k in clean),
                'Tidak ada perubahan data.')
    if not historical:
        ctx.require(d.get('signedConfirmation') is True and ctx.image(d.get('sig0'),200000) and ctx.image(d.get('sig1'),200000),
                    'Tanda tangan baru petugas dan peminjam wajib diisi.')
        clean.update(sig0=d['sig0'],sig1=d['sig1'])
    # Keep evidence from the previous revision intact; leave historical return receipts immutable.
    previous_notices=[dict(r) for r in c.execute('SELECT * FROM approval_notifications WHERE txid=?',(ident,))]
    previous_consent=c.execute('SELECT * FROM reminder_consent WHERE txid=?',(ident,)).fetchone()
    meta=json.dumps({'approval':previous_notices,'reminderConsent':dict(previous_consent) if previous_consent else None},ensure_ascii=False)
    at=ctx.now()
    c.execute('INSERT INTO tx_admin_revisions(txid,no,before_data,before_returned,before_approved,before_notifications,changed_at,changed_by,reason) VALUES(?,?,?,?,?,?,?,?,?)',
              (ident,row['no'],row['data'],row['returned'],row['approved'],meta,at,user,why))
    updated={**old,**clean,'admin_revision':int(old.get('admin_revision',0))+1,'edited_at':at,'edited_by':user}
    for k in ('leader','leader_username','sig2'):updated.pop(k,None)
    c.execute('UPDATE tx SET data=?,approved=0 WHERE id=?',(json.dumps(updated,ensure_ascii=False),ident))
    c.execute('DELETE FROM approval_notifications WHERE txid=?',(ident,))
    c.execute('UPDATE reminder_consent SET active=0 WHERE txid=?',(ident,))
    ctx.adv.learn(c,updated)
    ctx.event(c,ident,'admin-edit','Edit Admin ('+user+') '+why+' | revisi '+str(updated['admin_revision'])+' | approval WA perlu diperbarui',user)
    return ctx.public(c.execute('SELECT * FROM tx WHERE id=?',(ident,)).fetchone(),True)

def archive(c,row,d,user,ctx):
    ident=row['id'];why=reason(d,ctx)
    ctx.require(d.get('confirm') is True,'Konfirmasi penghapusan diperlukan.')
    check_idle(c,ident,ctx)
    c.execute('INSERT INTO tx_admin_archive VALUES(?,?,?,?,?,?,?,?)',
              (ident,row['no'],row['data'],row['returned'],row['approved'],ctx.now(),user,why))
    c.execute('UPDATE approval_notifications SET status=?,detail=?,updated=? WHERE txid=? AND status=?',
              ('canceled','Transaksi diarsipkan Admin',ctx.now(),ident,'queued'))
    c.execute('UPDATE reminder_consent SET active=0 WHERE txid=?',(ident,))
    c.execute('DELETE FROM tx WHERE id=?',(ident,))
    ctx.event(c,ident,'admin-delete','Hapus dari daftar aktif oleh '+user+' (arsip) | '+why,user)
    return {'ok':True,'archived':True}

def route(h,op,get,user,role,ctx):
    m=re.fullmatch(r'transactions/([0-9a-fA-F-]{36})/(admin-edit|admin-delete)',op)
    if not m and op!='admin-archived':return False
    ctx.require(role=='admin','Hanya Admin dapat mengedit dan menghapus transaksi.',403)
    if op=='admin-archived':
        ctx.require(get,'Metode tidak diizinkan.',405)
        with ctx.db() as c:
            out=[]
            for row in c.execute('SELECT * FROM tx_admin_archive ORDER BY deleted_at DESC LIMIT 500'):
                data=ctx.public(row);out.append({k:data.get(k) for k in ('id','number','tanggal','supir','nopol','transporter','distributor','jumlah','returned','legacy_import') }|{k:row[k] for k in ('deleted_at','deleted_by','reason')})
        return h.send(200,out)
    ctx.require(not get,'Metode tidak diizinkan.',405)
    ident,action=m.groups();d=h.body()
    with ctx.db() as c:
        c.execute('BEGIN IMMEDIATE')
        row=require_current(c,ident,d.get('revisionToken'),ctx)
        result=edit(c,row,d,user,ctx) if action=='admin-edit' else archive(c,row,d,user,ctx)
    return h.send(200,result)
