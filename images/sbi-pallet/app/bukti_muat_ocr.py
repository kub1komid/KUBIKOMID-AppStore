"""Offline, local OCR for the printed Bukti Muat layout. All results require review."""
import base64, io, os, re, shutil, statistics, subprocess, tempfile, threading
from pathlib import Path

slots=threading.BoundedSemaphore(2)
class ScanError(Exception):pass
from ocr_runtime import engine, availability
def paper_rect(im):
    """Estimate the edges of an upright bright sheet; fall back to full frame."""
    w,h=im.size;scale=min(1,420/w,700/h)
    small=im.resize((max(1,int(w*scale)),max(1,int(h*scale)))).convert('RGB')
    sw,sh=small.size;pix=small.load();rows=[]
    for y in range(sh):
        xs=[x for x in range(sw) if min(pix[x,y])>=140 and max(pix[x,y])-min(pix[x,y])<=54]
        if not xs:continue
        runs=[];left=prev=xs[0]
        for x in xs[1:]:
            if x-prev>max(8,int(.045*sw)):runs.append((left,prev));left=x
            prev=x
        runs.append((left,prev));a,b=max(runs,key=lambda v:v[1]-v[0])
        if b-a>=sw*.40:rows.append((y,a,b))
    groups=[];group=[]
    for row in rows:
        if group and row[0]-group[-1][0]>max(8,int(.035*sh)):groups.append(group);group=[]
        group.append(row)
    if group:groups.append(group)
    if not groups:return None
    grp=max(groups,key=lambda g:g[-1][0]-g[0][0]);top,bottom=grp[0][0],grp[-1][0]
    if bottom-top<sh*.45:return None
    def edge(idx):
        points=[(row[0],row[idx]) for row in grp if top+.1*(bottom-top)<=row[0]<=bottom-.1*(bottom-top)]
        if not points:return (0,0) if idx==1 else (w-1,w-1)
        points=points[::max(1,len(points)//60)]
        slopes=[(b-a)/(v-u) for j,(u,a) in enumerate(points) for v,b in points[j+1:] if v-u>=.15*(bottom-top)]
        m=statistics.median(slopes or [0]);c=statistics.median(x-m*y for y,x in points)
        return (max(0,min(sw-1,m*top+c))/scale,max(0,min(sw-1,m*bottom+c))/scale)
    l0,l1=edge(1);r0,r1=edge(2)
    if min(r0-l0,r1-l1)<w*.35:return None
    return (l0,top/scale,l1,bottom/scale,r1,bottom/scale,r0,top/scale)
def norm(s):return re.sub(r'\s+',' ',s).strip(' |_,.;:—-')
def find_plate(s):
    for m in re.finditer(r'(?<![A-Z0-9])([A-Z]{1,2})\s*([0-9]{1,4})\s*([A-Z]{1,3})(?![A-Z0-9])',s.upper()):
        if m[1] not in ('KG','SA','NO','SO','DO','BA','PK','ID'):
            return ''.join(m.groups())
    return ''
def find_do(s):
    for line in s.splitlines():
        m=re.search(r'\bN[O0]\s*D[O0]\b\s*[:|_ -]*([^\n]*)',line,re.I)
        if m:
            value=m[1].strip().upper().translate(str.maketrans({'§':'5','O':'0','I':'1','L':'1'}))
            match=re.search(r'(?<!\d)(\d{8,14})(?!\d)',value)
            if match:return match[1]
    return ''
def clean_distributor(s):
    s=norm(s.upper())
    s=re.sub(r'^SHIP\s+TO\s+DESCRIPTION\s*','',s)
    s=s.split('(')[0].strip(' |_-.,')
    s=re.sub(r'^(GOG|GDOG|G0G|G DG)\b','GDG',s) # common OCR confusion for printed GDG (Gudang)
    if len(s)<4 or not re.search(r'[A-Z]{2,}',s) or re.search(r'DESCRIPTION|PERUSAHAAN|ANGKUTAN|KENDARAAN|DRIVER',s):return ''
    return s[:100]
def clean_transporter(s):
    # Preserve printed carrier/type information, without deriving a company name.
    s=norm(s.upper())
    s=re.sub(r'^PERUSAHAAN\s+ANGKUTAN\s*/?\s*(?:JENIS\s+KENDARAAN)?\s*[:| -]*','',s)
    s=re.sub(r'\s*/\s*',' / ',s)
    s=re.sub(r'\s+-\s*|\s*-\s+',' - ',s)
    s=re.sub(r'\bPICK\s*UP\b','PICK UP',s)
    s=norm(s)
    if len(s)<3 or not re.search(r'[A-Z]{2,}',s) or re.search(r'PERUSAHAAN|ANGKUTAN\s*/|JENIS\s+KENDARAAN|DRIVER|PETUGAS|JALUR\s+MUAT|SILO|CATATAN|SHIP\s+TO',s):return ''
    return s[:100]
def clean_driver(s):
    s=norm(s.upper())
    s=re.sub(r'[^A-Z .\'-]',' ',s);s=norm(s)
    if len(s)<3 or len(s)>60 or not re.fullmatch(r"[A-Z][A-Z .'-]{2,59}",s) or re.search(r'DRIVER|PETUGAS|CATATAN|MUAT|SILO',s):return ''
    return s
def parse_full(s):
    lines=[norm(x) for x in s.splitlines() if norm(x)]
    plate=''
    for line in lines:
        if re.search(r'NO\s+TRUCK',line,re.I):
            plate=find_plate(line);break
    if not plate:
        for i,line in enumerate(lines[:-1]):
            if re.search(r'NOMOR\s+KENDARA',line,re.I):plate=find_plate(lines[i+1]);break
    dist=''
    for i,line in enumerate(lines[:-1]):
        if re.search(r'SHIP\s+TO\s+DESCRIPTION',line,re.I):
            dist=clean_distributor(lines[i+1]);break
    transporter=''
    for i,line in enumerate(lines):
        m=re.search(r'PERUSAHAAN\s+ANGKUTAN\s*/?\s*(?:JENIS\s+KENDARAAN)?\s*[:| -]*(.*)$',line,re.I)
        if m:
            transporter=clean_transporter(m[1])
            if not transporter and i+1<len(lines):transporter=clean_transporter(lines[i+1])
            break
    driver=''
    for i,line in enumerate(lines[:-1]):
        if line.lower()=='driver':driver=clean_driver(lines[i+1]);break
    anchors=sum(bool(re.search(x,s,re.I)) for x in [r'BUKTI\s+MUAT',r'NO\s*D[O0]',r'NO\s+TRUCK|NOMOR\s+KENDARA',r'SHIP\s+TO\s+DESCRIPTION',r'\bDRIVER\b'])
    return {'no_do':find_do(s),'nopol':plate,'distributor':dist,'supir':driver,'transporter':transporter},anchors>=3

def scan_bytes(blob):
    ready,msg=availability()
    if not ready:raise ScanError(msg)
    if not slots.acquire(blocking=False):raise ScanError('OCR sedang digunakan. Coba lagi beberapa saat.')
    try:
        from PIL import Image,ImageOps,ImageFilter
        try:
            with Image.open(io.BytesIO(blob)) as raw:
                if raw.format not in ('JPEG','PNG','WEBP'):raise ScanError('Gunakan foto JPG, PNG, atau WebP.')
                if raw.width*raw.height>16_000_000:raise ScanError('Resolusi foto terlalu besar.')
                im=ImageOps.exif_transpose(raw).convert('RGB')
        except ScanError:raise
        except Exception:raise ScanError('Foto tidak dapat dibaca. Ambil foto ulang.')
        if im.width<240 or im.height<300:raise ScanError('Foto terlalu kecil. Ambil foto lebih dekat.')
        # Portrait required; no guessed field coordinates for landscape cards.
        if im.width>im.height:raise ScanError('Putar foto agar Bukti Muat tegak (portrait).')
        box=paper_rect(im)
        if box:page=im.transform((1200,1700),Image.Transform.QUAD,box,Image.Resampling.BICUBIC)
        else:
            page=im.resize((1200,round(im.height*1200/im.width)),Image.Resampling.BICUBIC)
        page=ImageOps.autocontrast(ImageOps.grayscale(page))
        exe=engine()
        with tempfile.TemporaryDirectory(prefix='sbi-ocr-') as td:
            path=Path(td)/'scan.png'
            def recognize(crop,mode=7,digits=False):
                crop=ImageOps.autocontrast(crop);crop.save(path)
                cmd=[exe,str(path),'stdout','-l','eng','--psm',str(mode)]
                if digits:cmd+=['-c','tessedit_char_whitelist=0123456789']
                try:
                    out=subprocess.run(cmd,capture_output=True,timeout=12,check=False,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
                except subprocess.TimeoutExpired:raise ScanError('OCR melebihi waktu proses. Foto ulang dengan pencahayaan baik.')
                except OSError:raise ScanError('Tesseract tidak dapat dijalankan.')
                if out.returncode:raise ScanError('OCR gagal. Periksa instalasi Tesseract dan bahasa eng.')
                return out.stdout.decode('utf-8','replace')
            def crop(rel):
                return page.crop(tuple(round(v*(page.width if i%2==0 else page.height)) for i,v in enumerate(rel)))
            full=recognize(page,6)
            values,recognized=parse_full(full)
            if recognized:
                # Known form: zones provide better precision than full-page OCR.
                do=norm(recognize(crop((.338,.165,.70,.185)),7,True))
                if re.fullmatch(r'\d{8,14}',do):
                    # If text points to another value, mark unresolved rather than silently choosing.
                    if values['no_do'] and values['no_do']!=do:values['no_do']=''
                    else:values['no_do']=do
                plate=find_plate(recognize(crop((.05,.56,.56,.60)),7))
                if plate and (not values['nopol'] or plate==values['nopol']):values['nopol']=plate
                elif plate and values['nopol']!=plate:values['nopol']=''
                driver=clean_driver(recognize(crop((.06,.79,.25,.84)),7))
                if driver:values['supir']=driver
                dist=clean_distributor(recognize(crop((.032,.634,.92,.666)),7))
                if dist:values['distributor']=dist
                if re.search(r'PERUSAHAAN\s+ANGKUTAN',full,re.I):
                    old=values['transporter']
                    a=clean_transporter(recognize(crop((.025,.688,.94,.73)),7))
                    b=clean_transporter(recognize(crop((.025,.691,.94,.731)),7))
                    # Require two agreeing crops and an existing matching carrier prefix
                    # before correcting an uncertain full-page OCR suffix.
                    if a and a==b and (not old or old.split(' / ')[0]==a.split(' / ')[0]):
                        values['transporter']=a
            # All values are suggestions; never invent text or commit data.
            return {'fields':values,'recognized':recognized,'missing':[k for k,v in values.items() if not v],
                    'message':'Periksa hasil scan dengan Bukti Muat asli. Isi/koreksi kolom yang belum tepat.' if recognized else 'Format Bukti Muat belum dikenali penuh. Periksa semua hasil atau foto ulang.'}
    finally:slots.release()
def scan_data_url(data):
    if not isinstance(data,str) or len(data)>4_000_000 or not re.match(r'^data:image/(jpeg|png|webp);base64,',data):
        raise ScanError('Foto JPG/PNG/WebP maksimal 3 MB setelah kompresi.')
    try:blob=base64.b64decode(data.split(',',1)[1],validate=True)
    except Exception:raise ScanError('Data foto tidak valid.')
    return scan_bytes(blob)
