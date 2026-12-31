"""Optional official WhatsApp Cloud API. No credentials shipped; no requests without explicit user action."""
import json, os, re, secrets, urllib.request, urllib.error
from urllib.parse import urlencode
from pdf_a5 import ba,filename
class WAError(Exception):
    def __init__(self,message,uncertain=False):
        super().__init__(message);self.uncertain=uncertain
def normalize_number(raw):
    raw=str(raw or '').strip()
    if not raw or not re.fullmatch(r'\+?[0-9\s().-]+',raw):return None
    n=re.sub(r'\D','',raw)
    if not raw.startswith('+'):
        if n.startswith('0062'):n=n[2:]
        elif n.startswith('0'):n='62'+n[1:]
        elif n.startswith('8'):n='62'+n
    if not re.fullmatch(r'[1-9][0-9]{7,14}',n):return None
    if n.startswith('62') and not re.fullmatch(r'628[0-9]{7,12}',n):return None
    return n
def message(r):
    return f"Yth. {r.get('supir','')}, berikut bukti peminjaman pallet {ba(r)} tanggal {r.get('tanggal','')} sebanyak {r.get('jumlah','')} pcs. Terima kasih. PT Solusi Bangun Indonesia - Packing Plant Tarahan."
def chat_url(r,n):
    return 'https://wa.me/'+n+'?'+urlencode({'text':message(r)})
def alternate_url(r,n):
    return 'https://api.whatsapp.com/send?'+urlencode({'phone':n,'text':message(r)})
def config():
    v=os.getenv('SBI_WA_API_VERSION','').strip()
    p=os.getenv('SBI_WA_PHONE_NUMBER_ID','').strip()
    t=os.getenv('SBI_WA_ACCESS_TOKEN','').strip()
    if not (re.fullmatch(r'v[0-9]+\.[0-9]+',v) and re.fullmatch(r'[0-9]{5,30}',p) and t):return None
    return {'version':v,'phone':p,'token':t}
def post(cfg,route,payload,content_type,send_stage=False):
    url=f"https://graph.facebook.com/{cfg['version']}/{cfg['phone']}/{route}"
    req=urllib.request.Request(url,data=payload,headers={'Authorization':'Bearer '+cfg['token'],'Content-Type':content_type},method='POST')
    try:
        with urllib.request.urlopen(req,timeout=40) as resp:
            result=json.loads(resp.read(200000))
            return result
    except urllib.error.HTTPError as e:
        try:code=json.loads(e.read(200000)).get('error',{}).get('code','')
        except Exception:code=''
        code=f' (kode Meta {code})' if isinstance(code,int) else ''
        raise WAError('WhatsApp Business API menolak permintaan'+code+'. Periksa konfigurasi, izin kontak, dan jendela layanan 24 jam.',send_stage and e.code>=500)
    except (OSError,ValueError) as e:
        raise WAError('Respons WhatsApp Business API tidak tersedia. Periksa internet dan konfigurasi. '+('Cek chat sebelum mencoba kirim ulang.' if send_stage else ''),send_stage)
def upload_pdf(cfg,pdf,fn):
    boundary='----SBIPallet'+secrets.token_hex(16)
    crlf=b'\r\n';pieces=[]
    for key,value in [('messaging_product','whatsapp'),('type','application/pdf')]:
        pieces.extend([('--'+boundary).encode(),f'Content-Disposition: form-data; name="{key}"'.encode(),b'',value.encode()])
    pieces.extend([('--'+boundary).encode(),f'Content-Disposition: form-data; name="file"; filename="{fn}"'.encode(),b'Content-Type: application/pdf',b'',pdf,('--'+boundary+'--').encode(),b''])
    result=post(cfg,'media',crlf.join(pieces),'multipart/form-data; boundary='+boundary)
    media=result.get('id') if isinstance(result,dict) else None
    if not media:raise WAError('Upload media tidak memberikan ID; dokumen belum dikirim.')
    return str(media)
def send_document(cfg,pdf,n,fn,caption):
    media=upload_pdf(cfg,pdf,fn)
    payload={'messaging_product':'whatsapp','recipient_type':'individual','to':'+'+n,'type':'document','document':{'id':media,'filename':fn,'caption':caption[:1024]}}
    result=post(cfg,'messages',json.dumps(payload,ensure_ascii=False).encode(),'application/json',True)
    messages=result.get('messages',[]) if isinstance(result,dict) else []
    messageid=messages[0].get('id') if messages and isinstance(messages[0],dict) else None
    if not messageid:raise WAError('API tidak memberikan ID pesan. Cek chat sebelum mengirim ulang.',True)
    return str(messageid)


def send_pdf(cfg,r,pdf,n):
    return send_document(cfg,pdf,n,filename(r),message(r))

def approval_template():
    name=os.getenv('SBI_WA_APPROVAL_TEMPLATE','').strip()
    lang=os.getenv('SBI_WA_APPROVAL_LANGUAGE','id').strip()
    if re.fullmatch(r'[a-z0-9_]{1,512}',name) and re.fullmatch(r'[a-z]{2,3}(?:_[A-Z]{2})?',lang):
        return {'name':name,'language':{'code':lang}}
    return None

def send_approval(cfg,template,n,r):
    vals=[ba(r),str(r['jumlah']),' '.join(str(r.get('petugas','-')).split()) or '-']
    payload={'messaging_product':'whatsapp','recipient_type':'individual','to':'+'+n,
             'type':'template','template':{**template,'components':[{'type':'body','parameters':[{'type':'text','text':v} for v in vals]}]}}
    result=post(cfg,'messages',json.dumps(payload,ensure_ascii=False).encode(),'application/json',True)
    messages=result.get('messages',[]) if isinstance(result,dict) else []
    messageid=messages[0].get('id') if messages and isinstance(messages[0],dict) else None
    if not messageid:raise WAError('API tidak memberikan ID pesan. Cek chat sebelum mengirim ulang.',True)
    return str(messageid)
