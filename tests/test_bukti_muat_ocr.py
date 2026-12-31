"""OCR and new field tests. Optional SBI_TEST_IMAGE points to the supplied form photo."""
import base64,http.cookiejar,io,json,os,pathlib,sys,tempfile,threading,urllib.error,urllib.request,uuid,zipfile
from unittest.mock import patch
ROOT=pathlib.Path(__file__).resolve().parents[1]/'images'/'sbi-pallet'/'app';sys.path.insert(0,str(ROOT))
import server,bukti_muat_ocr as o
sig='data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII='
expected={'supir':'GATOT','nopol':'BE8154GM','no_do':'5210090977','distributor':'GDG TSB JATI AGUNG','transporter':'LOCO - PICK UP / G4'}
assert o.find_do('No SO SBI 3512599364\nNo SO MD 0014521114\nNo DO | 5210090977')=='5210090977'
assert o.find_do('No SO SBI 3512599364\nNo SO MD 0014521114')==''
assert o.clean_distributor('GOG TSB JATI AGUNG (SA18-I251PK)')=='GDG TSB JATI AGUNG'
assert o.find_plate('No Truck: BE 8154 GM')=='BE8154GM'
class Client:
    def __init__(self,url):
        self.url=url;self.csrf='';self.opener=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    def req(self,p,d=None,status=200,raw=False):
        h={'Content-Type':'application/json','Origin':self.url,'X-CSRF':self.csrf} if d is not None else {}
        q=urllib.request.Request(self.url+'/api/mobile/'+p,data=json.dumps(d).encode() if d is not None else None,headers=h)
        try:r=self.opener.open(q,timeout=50)
        except urllib.error.HTTPError as e:r=e
        b=r.read();assert r.status==status,(p,r.status,b[:300]);return b if raw else json.loads(b)
with tempfile.TemporaryDirectory() as tmp:
    server.DB=pathlib.Path(tmp)/'pallet.db';server.init()
    httpd=server.ThreadingHTTPServer(('127.0.0.1',0),server.Handler)
    th=threading.Thread(target=httpd.serve_forever,daemon=True);th.start()
    url='http://127.0.0.1:'+str(httpd.server_address[1]);c=Client(url)
    try:
        c.req('ocr/scan',{'photo':sig},401)
        c.csrf=c.req('setup',{'password':'Test-Admin-2026','fullName':'TEST ADMIN'})['csrf']
        c.req('ocr/status')
        c.req('ocr/scan',{'photo':'invalid'},422)
        sample=os.getenv('SBI_TEST_IMAGE')
        if sample:
            from PIL import Image
            # Simulate browser JPEG conversion (photo remains the actual provided sample).
            with Image.open(sample) as img: 
                b=io.BytesIO();img.convert('RGB').save(b,'JPEG',quality=91)
            data='data:image/jpeg;base64,'+base64.b64encode(b.getvalue()).decode()
            result=c.req('ocr/scan',{'photo':data})
            assert result['recognized'] and result['fields']==expected,(result,expected)
            print('PASS: actual user sample via authenticated OCR HTTP endpoint: all five fields correct')
        else:
            data=sig
            with patch.object(o,'scan_data_url',return_value={'fields':expected,'recognized':True,'missing':[]}):
                assert c.req('ocr/scan',{'photo':data})['fields']==expected
            print('PASS: OCR endpoint mock (set SBI_TEST_IMAGE for real sample)')
        d={'id':str(uuid.uuid4()),'tanggal':'2026-12-18','jumlah':24,'terima':24,'hp':'081234567890','jabatan':'Tally','pallet':'Kayu','sig0':sig,'sig1':sig,'photo':data,**expected}
        c.req('transactions',{**d,'no_do':'ABC'},400)
        r=c.req('transactions',d,201);assert all(r[k]==v for k,v in expected.items())
        base='transactions/'+d['id'];r=c.req(base);assert all(r[k]==v for k,v in expected.items()) and r['photo']==data
        pdf=c.req(base+'/pdf-a5',raw=True)
        assert all(v.encode() in pdf for v in expected.values())
        f=c.req('excel',raw=True)
        with zipfile.ZipFile(io.BytesIO(f)) as z:
            sheet=z.read('xl/worksheets/sheet1.xml');assert b'A1:Q2' in sheet and b'Nama Distributor' in sheet
            assert all(v.encode() in sheet for v in expected.values())
        rec=c.req(base+'/return',{'qty':4})['return_receipt']
        assert rec['no_do']==expected['no_do'] and rec['distributor']==expected['distributor'] and rec['transporter']==expected['transporter']
        pdf2=c.req('return-receipts/'+rec['id']+'/pdf-a5',raw=True);assert expected['no_do'].encode() in pdf2 and expected['distributor'].encode() in pdf2 and expected['transporter'].encode() in pdf2
        # Old clients/records without the two fields remain compatible.
        old=dict(d,id=str(uuid.uuid4()));old.pop('no_do');old.pop('distributor');old.pop('transporter')
        assert c.req('transactions',old,201)['no_do']==''
        assert c.req('transactions/'+old['id'])['transporter']==''
        c.req('transactions',{**d,'id':str(uuid.uuid4()),'transporter':'X'*101},400)
        c.req('transactions',{**d,'id':str(uuid.uuid4()),'transporter':{'wrong':1}},400)
        assert any(z['transporter']==expected['transporter'] for z in c.req('approval/queue')['items'])
        print('PASS: new fields validated and persisted, photo, XLSX and both A5 PDFs, legacy compatibility')
    finally:httpd.shutdown();httpd.server_close();th.join()
