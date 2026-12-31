"""Immutable return-event snapshot and A5 receipt. Prior loan signatures are never reused."""
import datetime as dt
from pdf_a5 import Page, W, H, label_date, ba
WIB=dt.timezone(dt.timedelta(hours=7),'WIB')
def date_wib(value):
    if not value:return 'Tidak tercatat'
    try:
        d=dt.datetime.fromisoformat(value.replace('Z','+00:00'))
        if d.tzinfo is None:return label_date(d.date().isoformat())+' '+d.strftime('%H:%M')+' (waktu tercatat)'
        d=d.astimezone(WIB)
        return label_date(d.date().isoformat())+' '+d.strftime('%H:%M')+' WIB'
    except (ValueError,TypeError,AttributeError):return str(value)
def snapshot(tx,ident,no,qty,after,at,user,note):
    return {'id':ident,'receipt_no':no,'txid':tx['id'],'loan_no':('HIST/'+str(tx['number']).zfill(6)) if tx.get('legacy_import') else ba(tx),'legacy_import':bool(tx.get('legacy_import')),
            'supir':tx.get('supir',''),'hp':tx.get('hp',''),'nopol':tx.get('nopol',''),
            'no_do':tx.get('no_do',''),'distributor':tx.get('distributor',''),'transporter':tx.get('transporter',''),'pallet':tx.get('pallet',''),'loan_date':tx.get('tanggal',''),
            'borrowed':int(tx['jumlah']),'qty':qty,'returned_total':after,
            'remaining':int(tx['jumlah'])-after,'at':at,'recorded_by':user,
            'note':note,'summary':False}
def summary(tx,last_event):
    return {'id':'summary-'+tx['id'],'txid':tx['id'],'receipt_no':None,
            'loan_no':('HIST/'+str(tx['number']).zfill(6)) if tx.get('legacy_import') else ba(tx),'legacy_import':bool(tx.get('legacy_import')),'supir':tx.get('supir',''),'hp':tx.get('hp',''),'nopol':tx.get('nopol',''),
            'no_do':tx.get('no_do',''),'distributor':tx.get('distributor',''),'transporter':tx.get('transporter',''),'pallet':tx.get('pallet',''),'loan_date':tx.get('tanggal',''),
            'borrowed':int(tx['jumlah']),'qty':None,'returned_total':int(tx['returned']),
            'remaining':int(tx['jumlah'])-int(tx['returned']),'at':last_event or '',
            'recorded_by':'','note':'','summary':True}
def code(r):
    if r.get('summary'):return 'REKAP/'+r['loan_no']
    try:year=dt.datetime.fromisoformat(r['at'].replace('Z','+00:00')).astimezone(WIB).year
    except (ValueError,TypeError,AttributeError):year=str(r.get('loan_date',''))[:4]
    return f"BP/{year}/{int(r['receipt_no']):06d}"
def filename(r):
    suffix=code(r).replace('/','-')
    return ('REKAP-PENGEMBALIAN-' if r.get('summary') else 'BUKTI-PENGEMBALIAN-')+suffix+'-A5.pdf'
def status(r):return 'SUDAH DIKEMBALIKAN SELURUHNYA' if r['remaining']==0 else 'PENGEMBALIAN SEBAGIAN'
def message(r):
    if r.get('summary'):amount=f"Total {r['returned_total']} pcs telah dikembalikan dari {r['borrowed']} pcs"
    else:amount=f"Pengembalian {r['qty']} pcs telah tercatat. Total kembali {r['returned_total']} dari {r['borrowed']} pcs"
    return f"Yth. {r['supir']}, {amount}{' dari saldo awal historis' if r.get('legacy_import') else ''}. Sisa {r['remaining']} pcs. {status(r).capitalize()}. Bukti {code(r)}, referensi {r['loan_no']}. Terima kasih. PT Solusi Bangun Indonesia - Packing Plant Tarahan."
def pdf(r):
    p=Page();p.rect(17,16,W-34,H-32)
    p.sbi_logo()
    p.text('Packing Plant Lampung',391,36,199,12,True,'right')
    title='REKAP STATUS PENGEMBALIAN' if r.get('summary') else 'BUKTI PENGEMBALIAN PALLET'
    p.text(title,W/2,86,365,14,True,'center')
    p.text(code(r),W/2,106,365,10,True,'center')
    p.text(('Referensi saldo historis: ' if r.get('legacy_import') else 'Referensi berita acara: ')+r['loan_no'],W/2,122,365,9.5,False,'center')
    p.rect(29,135,W-58,39)
    p.text(status(r),W/2,153,W-75,11.5,True,'center')
    p.text('Sisa pallet: '+str(r['remaining'])+' pcs',W/2,165,W-75,9,False,'center')
    def field(label,value,y):
        p.text(label,29,y,123,9.5);p.text(':',154,y,10,9.5);p.text(value if value not in ('',None) else '-',165,y,226,10)
    items=[('Nama Peminjam',r['supir']),('Nopol',r['nopol']),('No HP',r['hp']),('Jenis Pallet',r['pallet']),('Tanggal Peminjaman',label_date(r['loan_date'])),('Kembali Terakhir' if r.get('summary') else 'Waktu Pengembalian',date_wib(r.get('at')))]
    has_do=bool(r.get('no_do') or r.get('distributor'))
    if has_do:items[2:2]=[('No DO',r.get('no_do')),('Distributor',r.get('distributor'))]
    has_transporter=bool(r.get('transporter'))
    for i,(label,value) in enumerate(items):field(label,value,(186+i*13) if has_transporter else ((190+i*16) if has_do else (197+i*19)))
    if has_transporter:
        y=186+len(items)*13
        p.text('Transporter',29,y,123,9.5);p.text(':',154,y,10,9.5);p.transporter_text(r.get('transporter'),165,y,226)
    p.rect(29,320 if has_transporter else 308,W-58,102)
    fields=[('Saldo awal historis' if r.get('legacy_import') else 'Jumlah dipinjam',r['borrowed']),('Jumlah kembali',r['qty'] if r['qty'] is not None else None),('Total telah kembali',r['returned_total']),('Jumlah belum kembali',r['remaining'])]
    for i,(label,value) in enumerate(fields):
        p.text(label,40,(338 if has_transporter else 326)+i*23,238,10,i>=2)
        p.text(('—' if value is None else str(value)+' pcs'),381,(338 if has_transporter else 326)+i*23,100,11,True,'right')
    p.text('Catatan',29,432,362,10,True)
    p.wrap(r.get('note') or ('Rekap berdasarkan saldo pengembalian yang tercatat. Tidak membuktikan tanggal atau jumlah setiap pengembalian lama.' if r.get('summary') else 'Tidak ada catatan tambahan.'),29,447,362,9.5,4)
    p.text('Dicatat oleh: '+(r['recorded_by'] or 'Rekap data sistem'),29,504,362,10,True)
    p.wrap('Dokumen dibuat berdasarkan transaksi pengembalian yang telah tersimpan pada sistem SBI Pallet Management.',29,525,362,9.5)
    p.text('ID: '+r['id'],29,567,362,8)
    return p.finish()
