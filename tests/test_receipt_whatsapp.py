"""Test real HTTP PDF delivery and WhatsApp API payloads with mock provider only."""
import base64, http.cookiejar, json, pathlib, re, struct, sys, tempfile, threading, urllib.request, urllib.error, uuid, zlib
from urllib.parse import urlsplit,parse_qs
from unittest.mock import patch
ROOT=pathlib.Path(__file__).resolve().parents[1]/'images'/'sbi-pallet'/'app'
sys.path.insert(0,str(ROOT))
import server, whatsapp_cloud as wa
from pdf_a5 import W,H
def signature():
    w,h=80,25
    rows=[]
    for y in range(h):
        row=bytearray()
        for x in range(w):row.extend((15,60,40,255 if abs(y-(x%20+3))<2 else 0))
        rows.append(b'\x00'+row)
    def chunk(k,b):return struct.pack('>I',len(b))+k+b+struct.pack('>I',zlib.crc32(k+b)&0xffffffff)
    data=b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',w,h,8,6,0,0,0))+chunk(b'IDAT',zlib.compress(b''.join(rows)))+chunk(b'IEND',b'')
    return 'data:image/png;base64,'+base64.b64encode(data).decode()
with tempfile.TemporaryDirectory() as tmp:
    server.DB=pathlib.Path(tmp)/'pallet.db';server.init()
    httpd=server.ThreadingHTTPServer(('127.0.0.1',0),server.Handler)
    thread=threading.Thread(target=httpd.serve_forever,daemon=True);thread.start()
    origin='http://127.0.0.1:'+str(httpd.server_address[1])
    jar=http.cookiejar.CookieJar();opener=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar));csrf=''
    def req(path,body=None,status=200,raw=False):
        headers={'Origin':origin,'Content-Type':'application/json','X-CSRF':csrf} if body is not None else {}
        q=urllib.request.Request(origin+path,data=json.dumps(body).encode() if body is not None else None,headers=headers)
        try:r=opener.open(q,timeout=8)
        except urllib.error.HTTPError as e:r=e
        data=r.read();assert r.status==status,(path,r.status,data[:300])
        return (data,r.headers) if raw else json.loads(data)
    try:
        csrf=req('/api/mobile/setup',{'password':'Test-Password-2026'})['csrf']
        identifier=str(uuid.uuid4());d=dict(id=identifier,tanggal='2026-12-17',jumlah=24,terima=24,supir='TEST SUPIR',nopol='BE 1234 TEST',hp='0812-3456-7890',petugas='TEST TALLY',jabatan='Tally',pallet='Pallet Kayu',sig0=signature(),sig1=signature())
        req('/api/mobile/transactions',d,status=201)
        endpoint='/api/mobile/transactions/'+identifier
        req(endpoint+'/approve',{'leader':'TEST LEADER','signature':signature()})
        pdf,headers=req(endpoint+'/pdf-a5',raw=True)
        assert headers['Content-Type']=='application/pdf'
        assert 'attachment' in headers['Content-Disposition'] and '-A5.pdf' in headers['Content-Disposition']
        assert headers['X-Paper-Size']=='A5 148x210 mm'
        match=re.search(rb'/MediaBox \[0 0 ([0-9.]+) ([0-9.]+)\]',pdf)
        assert abs(float(match[1])-W)<.001 and abs(float(match[2])-H)<.001
        assert pdf.count(b'/Subtype /Image')==4
        assert b'TEST SUPIR' in pdf and b'/PrintScaling /None' in pdf
        same,inline=req(endpoint+'/pdf-a5?view=1',raw=True)
        assert pdf==same and inline['Content-Disposition'].startswith('inline')
        print('PASS: actual HTTP endpoint produces one A5 PDF, SBI logo and three real PNG signatures, same PDF for print and download')
        info=req(endpoint+'/share-info');assert info['number']=='6281234567890'
        assert urlsplit(info['chatUrl']).hostname=='wa.me' and urlsplit(info['chatUrl']).path=='/6281234567890'
        assert parse_qs(urlsplit(info['alternateUrl']).query)['phone']==['6281234567890']
        with patch.object(wa,'config',return_value=None):
            assert req(endpoint+'/share-info')['directAvailable'] is False
            req(endpoint+'/send-whatsapp',{'confirmedNumber':info['number'],'consent':True},status=503)
        def mock_post(cfg,route,payload,ct,send_stage=False):
            calls.append(route)
            assert cfg['token']=='not-a-real-token'
            if route=='media':
                assert b'%PDF-1.7' in payload and b'application/pdf' in payload and b'-A5.pdf' in payload
                return {'id':'mock-media-id'}
            assert route=='messages' and send_stage
            payload=json.loads(payload)
            assert payload['to']=='+6281234567890'
            assert payload['type']=='document' and payload['document']['id']=='mock-media-id'
            return {'messages':[{'id':'mock-message-id'}]}
        calls=[]
        with patch.object(wa,'config',return_value={'version':'v0.0','phone':'123456','token':'not-a-real-token'}),patch.object(wa,'post',side_effect=mock_post):
            req(endpoint+'/send-whatsapp',{'confirmedNumber':'6281234','consent':True},status=400)
            req(endpoint+'/send-whatsapp',{'confirmedNumber':info['number'],'consent':False},status=400)
            assert not calls
            answer=req(endpoint+'/send-whatsapp',{'confirmedNumber':info['number'],'consent':True})
            assert answer['status']=='accepted' and calls==['media','messages']
            req(endpoint+'/send-whatsapp',{'confirmedNumber':info['number'],'consent':True},status=409)
            assert len(calls)==2
        assert any(e['kind']=='whatsapp' for e in req(endpoint)['events'])
        print('PASS: target phone normalization, separate chat URLs, unconfigured API blocked, mock media upload + direct document send, consent, duplicate prevention, audit')
        for raw,expected in [('081234567890','6281234567890'),('+62 812 3456 7890','6281234567890'),('6281234567890','6281234567890'),('81234567890','6281234567890'),('bad',None),('02123456789',None)]:
            assert wa.normalize_number(raw)==expected
        print('PASS: phone normalization/validation')
        # Separate, immutable return receipts and a continuously updated summary.
        import return_receipt as rr
        rid=str(uuid.uuid4())
        ret=req(endpoint+'/return',{'qty':4,'note':'Uji pengembalian sebagian','requestId':rid})
        first=ret['return_receipt'];assert (first['qty'],first['returned_total'],first['remaining'])==(4,4,20)
        ret1='/api/mobile/return-receipts/'+first['id']
        first_pdf,headers=req(ret1+'/pdf-a5',raw=True)
        assert b'PENGEMBALIAN SEBAGIAN' in first_pdf and b'BUKTI PENGEMBALIAN PALLET' in first_pdf
        assert first_pdf.count(b'/Subtype /Image')==1 and b'BA/2026/' in first_pdf
        assert headers['X-Paper-Size']=='A5 148x210 mm'
        assert req(endpoint+'/return',{'qty':4,'requestId':rid})['returned']==4
        req(endpoint+'/return',{'qty':5,'requestId':rid},status=409)
        req(endpoint+'/return',{'qty':21},status=400)
        second=req(endpoint+'/return',{'qty':20,'note':'Uji seluruh pallet kembali','requestId':str(uuid.uuid4())})['return_receipt']
        assert (second['qty'],second['returned_total'],second['remaining'])==(20,24,0)
        ret2='/api/mobile/return-receipts/'+second['id']
        second_pdf,hdr=req(ret2+'/pdf-a5',raw=True)
        assert b'SUDAH DIKEMBALIKAN SELURUHNYA' in second_pdf
        match=re.search(rb'/MediaBox \[0 0 ([0-9.]+) ([0-9.]+)\]',second_pdf)
        assert abs(float(match[1])-W)<.001 and abs(float(match[2])-H)<.001
        assert req(ret1+'/pdf-a5',raw=True)[0]==first_pdf
        assert req(ret2+'/pdf-a5?view=1',raw=True)[0]==second_pdf
        assert len(req(endpoint)['return_receipts'])==2
        info=req(ret2+'/share-info')
        assert info['number']=='6281234567890' and info['filename'].startswith('BUKTI-PENGEMBALIAN-BP-')
        assert 'Sisa 0 pcs' in parse_qs(urlsplit(info['chatUrl']).query)['text'][0]
        with patch.object(wa,'config',return_value=None):
            req(ret2+'/send-whatsapp',{'confirmedNumber':info['number'],'consent':True},status=503)
        calls=[]
        def mock_return(cfg,route,payload,ct,send_stage=False):
            calls.append(route)
            if route=='media':
                assert second_pdf in payload and info['filename'].encode() in payload
                return {'id':'mock-return-media'}
            payload=json.loads(payload)
            assert payload['to']=='+6281234567890'
            assert payload['document']['id']=='mock-return-media'
            assert payload['document']['filename']==info['filename']
            assert 'Sisa 0 pcs' in payload['document']['caption']
            return {'messages':[{'id':'mock-return-message'}]}
        with patch.object(wa,'config',return_value={'version':'v0.0','phone':'123456','token':'not-a-real-token'}),patch.object(wa,'post',side_effect=mock_return):
            req(ret2+'/send-whatsapp',{'confirmedNumber':'6281234','consent':True},status=400)
            req(ret2+'/send-whatsapp',{'confirmedNumber':info['number'],'consent':False},status=400)
            assert not calls
            assert req(ret2+'/send-whatsapp',{'confirmedNumber':info['number'],'consent':True})['messageId']=='mock-return-message'
            req(ret2+'/send-whatsapp',{'confirmedNumber':info['number'],'consent':True},status=409)
            assert calls==['media','messages']
        assert any(rr.code(second) in e['detail'] and e['kind']=='whatsapp' for e in req(endpoint)['events'])
        assert b'SUDAH DIKEMBALIKAN SELURUHNYA' in req(endpoint+'/return-summary/pdf-a5',raw=True)[0]
        # A historical aggregate imported from an older database has a summary,
        # not invented dates or event receipts.
        old_id=str(uuid.uuid4());d['id']=old_id
        req('/api/mobile/transactions',d,status=201)
        with server.db() as c:c.execute('UPDATE tx SET returned=6 WHERE id=?',(old_id,))
        old_endpoint='/api/mobile/transactions/'+old_id
        assert req(old_endpoint)['return_receipts']==[]
        legacy_pdf,_=req(old_endpoint+'/return-summary/pdf-a5',raw=True)
        assert b'REKAP STATUS PENGEMBALIAN' in legacy_pdf and b'Tidak tercatat' in legacy_pdf
        old_info=req(old_endpoint+'/return-summary/share-info')
        assert 'Sisa 18 pcs' in parse_qs(urlsplit(old_info['chatUrl']).query)['text'][0]
        print('PASS: partial/full A5 receipts, immutable event snapshots, repeat-request idempotency, legacy aggregate summary, WhatsApp mock document & consent, audit')
    finally:httpd.shutdown();httpd.server_close();thread.join()
