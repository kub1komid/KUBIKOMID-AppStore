"""Verify the original SBI logo and new signature labels in the actual generator."""
from pathlib import Path
import sys,datetime as dt
ROOT=Path(__file__).resolve().parents[1]/'images'/'sbi-pallet'/'app';sys.path.insert(0,str(ROOT))
import pdf_a5,return_receipt as rr
w,h,_,_,_=pdf_a5.sbi_logo_image()
assert (w,h)==(355,70)
html=(ROOT/'static'/'index.html').read_text()
assert "signature('sig0','Petugas')" in html and "signature('editSig0','Petugas')" in html
assert "signature('sig0','Pihak menerima')" not in html
r=dict(id='TEST-BRAND',number=1,tanggal='2026-12-23',supir='CONTOH SUPIR',jumlah=22,terima=22,returned=5)
for p in (pdf_a5.receipt_pdf(r),rr.pdf(rr.snapshot(r,'TEST-RETURN',1,5,5,dt.datetime.now(dt.timezone.utc).isoformat(),'CONTOH PETUGAS','')),rr.pdf(rr.summary(r,''))):
    assert b'(Packing Plant Lampung)' in p and b'(Plant)' not in p and b'(SOLUSI BANGUN INDONESIA)' not in p
    assert b'(SIG)' not in p and b'/Width 355 /Height 70' in p and p.count(b'/Subtype /Image')==1
    assert b'/MediaBox [0 0 419.527559 595.275591]' in p
assert b'(Petugas)' in pdf_a5.receipt_pdf(r) and b'(Pihak Menerima)' not in pdf_a5.receipt_pdf(r)
print('PASS: exact SBI image, Petugas forms and PDF, A5 size, return and summary branding.')
