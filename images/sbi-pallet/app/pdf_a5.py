"""Standalone A5 PDF generator. Standard library only; vector text, embedded signatures."""
import base64, datetime as dt, struct, zlib, re
from pathlib import Path
from functools import lru_cache
W=148*72/25.4
H=210*72/25.4
MONTHS=('','Januari','Februari','Maret','April','Mei','Juni','Juli','Agustus','September','Oktober','November','Desember')
DAYS=('Senin','Selasa','Rabu','Kamis','Jumat','Sabtu','Minggu')
def label_date(s):
    try:
        d=dt.date.fromisoformat(s)
        return f'{DAYS[d.weekday()]}, {d.day} {MONTHS[d.month]} {d.year}'
    except (ValueError,TypeError):return str(s or '-')
def ba(r):return f"BA/{str(r.get('tanggal',''))[:4]}/{int(r['number']):06d}"
def filename(r):return 'BUKTI-PEMINJAMAN-'+ba(r).replace('/','-')+(f"-REVISI-{r['admin_revision']}" if r.get('admin_revision') else '')+'-A5.pdf'
def pdf_text(s):
    return '('+''.join(chr(b) if 32<=b<=126 and b not in (40,41,92) else ('\\'+format(b,'03o')) for b in str(s if s is not None else '').encode('cp1252','replace'))+')'
# Helvetica approximate metrics; wide chars treated conservatively.
def width(s,size):
    return sum(.28 if ch in ' ilI.,:;!\'|' else .88 if ch in 'mMwW@%&' else .67 if ch.isupper() else .56 for ch in str(s))*size
def png_rgb(raw):
    if not raw.startswith(b'\x89PNG\r\n\x1a\n'):raise ValueError('Not PNG')
    pos=8;header=None;compressed=[];palette=None;trans=b''
    while pos+12<=len(raw):
        n=struct.unpack_from('>I',raw,pos)[0];kind=raw[pos+4:pos+8]
        if n>len(raw)-pos-12:raise ValueError('Invalid PNG chunk')
        data=raw[pos+8:pos+8+n];pos+=12+n
        if kind==b'IHDR':header=struct.unpack('>IIBBBBB',data)
        elif kind==b'IDAT':compressed.append(data)
        elif kind==b'PLTE':palette=data
        elif kind==b'tRNS':trans=data
        elif kind==b'IEND':break
    if not header:raise ValueError('No PNG header')
    w,h,depth,typ,comp,flt,interlace=header
    if depth!=8 or interlace or comp or flt or typ not in (0,2,3,4,6) or not 1<=w*h<=4000000:raise ValueError('Unsupported PNG')
    channels={0:1,2:3,3:1,4:2,6:4}[typ];stride=w*channels;expected=h*(stride+1)
    dec=zlib.decompressobj();buf=dec.decompress(b''.join(compressed),expected+1)
    if len(buf)!=expected or not dec.eof:raise ValueError('Invalid PNG length')
    pixels=bytearray(w*h*3);prior=bytearray(stride);outpos=0
    for y in range(h):
        offset=y*(stride+1);f=buf[offset];row=bytearray(buf[offset+1:offset+1+stride])
        if f>4:raise ValueError('Bad filter')
        if f:
            for x in range(stride):
                a=row[x-channels] if x>=channels else 0;b=prior[x];c=prior[x-channels] if x>=channels else 0
                if f==1:v=a
                elif f==2:v=b
                elif f==3:v=(a+b)//2
                else:
                    p=a+b-c;pa,pb,pc=abs(p-a),abs(p-b),abs(p-c);v=a if pa<=pb and pa<=pc else b if pb<=pc else c
                row[x]=(row[x]+v)&255
        for x in range(0,stride,channels):
            if typ==6:r,g,b,a=row[x:x+4]
            elif typ==2:r,g,b=row[x:x+3];a=255
            elif typ==4:r=a0=row[x];g=b=a0;a=row[x+1]
            elif typ==0:r=g=b=row[x];a=255
            else:
                i=row[x];j=i*3
                if not palette or j+3>len(palette):raise ValueError('Palette')
                r,g,b=palette[j:j+3];a=trans[i] if i<len(trans) else 255
            if a!=255:r=(r*a+255*(255-a)+127)//255;g=(g*a+255*(255-a)+127)//255;b=(b*a+255*(255-a)+127)//255
            pixels[outpos:outpos+3]=bytes((r,g,b));outpos+=3
        prior=row
    return w,h,'DeviceRGB','FlateDecode',zlib.compress(bytes(pixels),6)
def jpeg_info(raw):
    if raw[:2]!=b'\xff\xd8':raise ValueError('Not JPEG')
    i=2
    while i<len(raw)-3:
        if raw[i]!=255:i+=1;continue
        while i<len(raw) and raw[i]==255:i+=1
        marker=raw[i];i+=1
        if marker in (0xd8,0xd9):continue
        n=struct.unpack_from('>H',raw,i)[0]
        if n<2 or i+n>len(raw):break
        if marker in (0xc0,0xc1,0xc2):
            precision,h,w,comps=struct.unpack_from('>BHHB',raw,i+2)
            if precision!=8 or comps not in (1,3) or not 1<=w*h<=4000000:raise ValueError('Unsupported JPEG')
            return w,h,'DeviceGray' if comps==1 else 'DeviceRGB','DCTDecode',raw
        i+=n
    raise ValueError('Missing JPEG dimensions')
def image_data(src):
    prefix,b64=src.split(',',1);raw=base64.b64decode(b64,validate=True)
    if prefix=='data:image/png;base64':return png_rgb(raw)
    if prefix=='data:image/jpeg;base64':return jpeg_info(raw)
    raise ValueError('Unsupported signature format')
@lru_cache(maxsize=1)
def sbi_logo_image():
    # The original SBI logo supplied by the user, converted losslessly to PNG.
    return png_rgb((Path(__file__).resolve().parent/'static'/'sbi-logo.png').read_bytes())

class Page:
    def __init__(self):self.ops=[];self.images=[]
    def rect(self,x,y,w,h):
        self.ops.append(f'0.15 G 0.9 w {x:.2f} {H-y-h:.2f} {w:.2f} {h:.2f} re S')
    def text(self,s,x,y,maxw,size=10,bold=False,align='left'):
        s=str(s if s is not None else '')
        while width(s,size)>maxw and size>8:size-=.25
        if width(s,size)>maxw:
            s=s[:max(1,int(len(s)*maxw/max(width(s,size),1))-1)]
            while len(s)>1 and width(s+'…',size)>maxw:s=s[:-1]
            s+='…'
        calc=width(s,size)
        if align=='center':x-=calc/2
        elif align=='right':x-=calc
        self.ops.append(f'BT /F{2 if bold else 1} {size:.2f} Tf 0 g 1 0 0 1 {x:.2f} {H-y:.2f} Tm {pdf_text(s)} Tj ET')
    def wrap(self,s,x,y,maxw,size=9.6,max_lines=2):
        words=s.split();line='';lines=[]
        for word in words:
            candidate=(line+' '+word).strip()
            if line and width(candidate,size)>maxw:lines.append(line);line=word
            else:line=candidate
        if line:lines.append(line)
        for i,l in enumerate(lines[:max_lines]):self.text(l,x,y+i*12,maxw,size)
    def transporter_text(self,value,x,y,maxw):
        # Long carrier names need room, not ellipsis. Split exceptionally long tokens too.
        value=str(value or '-')
        for size in (10,9.5,9,8.5,8,7.5,7):
            lines=[];remaining=value
            while remaining:
                n=len(remaining)
                while n>1 and width(remaining[:n],size)>maxw:n-=1
                if n<len(remaining) and ' ' in remaining[:n]:
                    cut=remaining[:n].rfind(' ')
                    if cut>n*.55:n=cut
                lines.append(remaining[:n]);remaining=remaining[n:].lstrip()
            if len(lines)<=3:break
        for i,line in enumerate(lines[:3]):self.text(line,x,y+i*10,maxw,size)
    def sbi_logo(self):
        w,h,space,filter_name,buf=sbi_logo_image()
        # Keep the original logo aspect ratio and place it in the existing left header.
        rw=160;rh=rw*h/w
        i=len(self.images)+1;self.images.append((w,h,space,filter_name,buf))
        self.ops.append(f'q {rw:.2f} 0 0 {rh:.2f} 29.00 {H-23-rh:.2f} cm /Im{i} Do Q')
    def signature(self,src,x,y,maxw,maxh):
        try:w,h,space,filter_name,buf=image_data(src)
        except (ValueError,TypeError,IndexError,struct.error,zlib.error):return False
        i=len(self.images)+1;self.images.append((w,h,space,filter_name,buf));scale=min(maxw/w,maxh/h);rw,rh=w*scale,h*scale
        self.ops.append(f'q {rw:.2f} 0 0 {rh:.2f} {x-rw/2:.2f} {H-y-(maxh+rh)/2:.2f} cm /Im{i} Do Q')
        return True
    def finish(self):
        objects=[]
        def add(data):
            objects.append(data.encode('latin1') if isinstance(data,str) else data);return len(objects)
        add('<< /Type /Catalog /Pages 2 0 R /ViewerPreferences << /PrintScaling /None /PickTrayByPDFSize true >> >>')
        add('<< /Type /Pages /Kids [3 0 R] /Count 1 >>')
        xobjs=' '.join(f'/Im{i} {6+i} 0 R' for i in range(1,len(self.images)+1))
        box=f'[0 0 {W:.6f} {H:.6f}]'
        add(f'<< /Type /Page /Parent 2 0 R /MediaBox {box} /CropBox {box} /TrimBox {box} /Resources << /Font << /F1 4 0 R /F2 5 0 R >> /XObject << {xobjs} >> >> /Contents 6 0 R >>')
        add('<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>')
        add('<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>')
        raw='\n'.join(self.ops).encode('ascii');add(f'<< /Length {len(raw)} >>\nstream\n'.encode()+raw+b'\nendstream')
        for w,h,space,fl,buf in self.images:
            add(f'<< /Type /XObject /Subtype /Image /Width {w} /Height {h} /ColorSpace /{space} /BitsPerComponent 8 /Filter /{fl} /Length {len(buf)} >>\nstream\n'.encode()+buf+b'\nendstream')
        out=bytearray(b'%PDF-1.7\n%\xe2\xe3\xcf\xd3\n');offsets=[0]
        for i,o in enumerate(objects,1):
            offsets.append(len(out));out.extend(f'{i} 0 obj\n'.encode());out.extend(o);out.extend(b'\nendobj\n')
        xref=len(out);out.extend(f'xref\n0 {len(offsets)}\n0000000000 65535 f \n'.encode())
        for offset in offsets[1:]:out.extend(f'{offset:010d} 00000 n \n'.encode())
        out.extend(f'trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n'.encode());return bytes(out)

def receipt_pdf(r):
    p=Page();p.rect(17,16,W-34,H-32)
    p.sbi_logo();p.text('Packing Plant Lampung',391,36,199,12,True,'right')
    p.rect(291,47,100,15);p.text('SF-1.020/LPG/21.a',341,58,96,8.2,False,'center')
    for i,t in enumerate(('BERITA ACARA','PEMINJAMAN & PELETAKAN PALLET','PACKING PLANT TARAHAN','PT SOLUSI BANGUN INDONESIA')):p.text(t,W/2,84+i*16,365,13 if i==1 else 12,True,'center')
    p.text(ba(r)+(f"  |  REVISI {r['admin_revision']}" if r.get('admin_revision') else ''),W/2,149,365,10,True,'center')
    p.wrap('Dengan ini benar saya bertanda tangan, telah meminjam/penitipan pallet sebagai berikut:',29,174,362)
    def field(label,value,y):
        p.text(label,29,y,116,9.5);p.text(':',147,y,10,9.5);p.text(value or '-',158,y,233,10)
    loan_fields=[('Hari & Tanggal',label_date(r.get('tanggal'))),('Nama Supir',r.get('supir')),('Nopol',r.get('nopol')),('Jumlah Pallet',str(r.get('jumlah',''))+' pcs'),('No HP',r.get('hp'))]
    has_do=bool(r.get('no_do') or r.get('distributor'))
    if has_do:loan_fields.extend([('No DO',r.get('no_do')),('Distributor',r.get('distributor'))])
    has_transporter=bool(r.get('transporter'))
    for i,(label,value) in enumerate(loan_fields):
        field(label,value,(196+i*13) if has_transporter else ((200+i*15) if has_do else (204+i*19)))
    if has_transporter:
        y=196+len(loan_fields)*13
        p.text('Transporter',29,y,116,9.5);p.text(':',147,y,10,9.5);p.transporter_text(r.get('transporter'),158,y,233)
    p.wrap('Dibawah ini saya bertanda tangan, telah menerima pallet Gudang/Silog.',29,324 if has_transporter else (307 if has_do else 299),362)
    for i,(label,value) in enumerate((('Nama Petugas',r.get('petugas')),('Jabatan',r.get('jabatan')),('Pallet Nama',r.get('pallet')),('Jumlah',str(r.get('terima',''))+' pcs'))):
        field(label,value,(342+i*16) if has_transporter else ((330+i*17) if has_do else (326+i*19)))
    p.wrap('Dengan ini pihak peminjam & petugas akan menjaga pallet dengan baik.',29,413 if has_transporter else 407,362)
    signatures=(('Petugas','petugas','sig0'),('Pihak Meminjam','supir','sig1'),('Diketahui Tim Leader','leader','sig2'))
    for i,(label,name,sig) in enumerate(signatures):
        center=89+i*121;p.text(label,center,445,115,9.4,True,'center')
        value=r.get(sig)
        if not value or not p.signature(value,center,455,108,71):
            p.text('Belum disetujui' if i==2 and not value else 'Tanda tangan tidak tersedia',center,492,114,8.1,False,'center')
        p.text('( '+str(r.get(name) or '....................')+' )',center,542,114,9.5,False,'center')
    p.text('ID: '+str(r.get('id','')),29,567,362,8)
    return p.finish()
