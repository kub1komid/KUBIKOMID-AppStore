"""HTTP integration for approval, durable WhatsApp queue, and mocked Meta templates."""
import http.cookiejar,json,pathlib,sys,tempfile,threading,time,urllib.request,urllib.error,uuid
from urllib.parse import urlsplit,parse_qs
from unittest.mock import patch
ROOT=pathlib.Path(__file__).resolve().parents[1]/'images'/'sbi-pallet'/'app';sys.path.insert(0,str(ROOT))
import server,whatsapp_cloud as wa
sig='data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII='
class Client:
    def __init__(self,url):
        self.url=url; self.csrf='';self.opener=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    def req(self,path,d=None,status=200):
        h={'Content-Type':'application/json','Origin':self.url,'X-CSRF':self.csrf} if d is not None else {}
        request=urllib.request.Request(self.url+'/api/mobile/'+path,data=json.dumps(d).encode() if d is not None else None,headers=h)
        try:r=self.opener.open(request,timeout=10)
        except urllib.error.HTTPError as e:r=e
        body=r.read();assert r.status==status,(path,r.status,body[:250]);return json.loads(body)
    def auth(self,name,p):self.csrf=self.req('login',{'name':name,'password':p})['csrf']
def transaction():
    return {'id':str(uuid.uuid4()),'tanggal':'2026-12-18','jumlah':24,'terima':24,'supir':'TEST SUPIR','nopol':'BE TEST','hp':'081111111111','jabatan':'Tally','pallet':'Kayu','sig0':sig,'sig1':sig}
with tempfile.TemporaryDirectory() as tmp:
    server.DB=pathlib.Path(tmp)/'pallet.db';server.init()
    httpd=server.ThreadingHTTPServer(('127.0.0.1',0),server.Handler)
    th=threading.Thread(target=httpd.serve_forever,daemon=True);th.start()
    url='http://127.0.0.1:'+str(httpd.server_address[1]);cfg={'version':'v0.0','phone':'123456','token':'FAKE'};t={'name':'approval_pallet','language':{'code':'id'}}
    try:
        admin=Client(url);admin.csrf=admin.req('setup',{'password':'Test-Admin-2026','fullName':'TEST ADMIN'})['csrf']
        for name,role in [('leader','leader'),('leader2','leader'),('tally','petugas')]:
            admin.req('users',{'name':name,'password':'Test-User-2026','fullName':name.upper(),'role':role},201)
        pet=Client(url);pet.auth('tally','Test-User-2026')
        leader=Client(url);leader.auth('leader','Test-User-2026')
        Client(url).req('approval/queue',status=401)
        contact={'name':'leader','number':'0812-3456-7890','autoEnabled':True,'consent':True}
        pet.req('users/approval-contact',contact,403)
        admin.req('users/approval-contact',{**contact,'consent':False},400)
        admin.req('users/approval-contact',{**contact,'number':'not number'},400)
        admin.req('users/approval-contact',{**contact,'name':'tally'},404)
        admin.req('users/approval-contact',contact)
        admin.req('users/approval-contact',{**contact,'name':'leader2'},409)
        admin.req('users/approval-contact',{'name':'leader2','number':'085123456789','autoEnabled':False})
        with patch.object(wa,'config',return_value=None),patch.object(wa,'approval_template',return_value=None):
            manual=transaction();pet.req('transactions',manual,201);base='transactions/'+manual['id']
            assert leader.req('approval/queue')['count']==1
            info=pet.req(base+'/approval-info')
            assert not info['ready'] and len(info['contacts'])==2
            a=info['contacts'][0];assert a['number']=='6281234567890' and a['log'] is None
            msg=parse_qs(urlsplit(a['chatUrl']).query)['text'][0]
            assert 'PERMINTAAN APPROVAL' in msg and '24 pcs' in msg and 'TALLY' in msg and '081111111111' not in msg
            pet.req(base+'/approval-notify',{'recipient':'leader','confirmedNumber':a['number'],'consent':True},503)
        calls=[]
        def mock_post(cfg,route,payload,content_type,send_stage):
            assert route=='messages' and send_stage and content_type=='application/json';body=json.loads(payload)
            assert body['type']=='template' and body['template']['name']=='approval_pallet'
            assert body['template']['language']['code']=='id'
            assert [x['text'] for x in body['template']['components'][0]['parameters']][1:]==['24','TALLY']
            calls.append(body);return {'messages':[{'id':'wamid.mock'+str(len(calls))}]}
        with patch.object(wa,'config',return_value=cfg),patch.object(wa,'approval_template',return_value=t),patch.object(wa,'post',side_effect=mock_post):
            auto=transaction();pet.req('transactions',auto,201);ab='transactions/'+auto['id']
            pet.req('transactions',auto) # retry must not enqueue duplicates
            info=pet.req(ab+'/approval-info')
            assert info['ready'] and info['contacts'][0]['log']['status']=='queued' and info['contacts'][1]['log'] is None
            stop=threading.Event();worker=threading.Thread(target=server.approval_worker,args=(stop,),daemon=True);worker.start()
            try:
                for _ in range(100):
                    if pet.req(ab+'/approval-info')['contacts'][0]['log']['status']=='accepted':break
                    time.sleep(.03)
                else:raise AssertionError('background delivery did not finish')
            finally:stop.set();worker.join(3)
            assert not server.approval_once()
            assert len(calls)==1 and calls[0]['to']=='+6281234567890'
            assert pet.req(ab+'/approval-info')['contacts'][0]['log']['status']=='accepted'
            pet.req(ab+'/approval-notify',{'recipient':'leader','confirmedNumber':'6281234567890','consent':True},409)
            pet.req(ab+'/approval-notify',{'recipient':'leader2','confirmedNumber':'6285123456789','consent':False},400)
            pet.req(ab+'/approval-notify',{'recipient':'leader2','confirmedNumber':'wrong','consent':True},400)
            pet.req(ab+'/approval-notify',{'recipient':'leader2','confirmedNumber':'6285123456789','consent':True},202)
            assert server.approval_once() and calls[-1]['to']=='+6285123456789'
            cancel=transaction();pet.req('transactions',cancel,201);cb='transactions/'+cancel['id']
            assert leader.req('approval/queue')['count']==3
            pet.req(cb+'/approve',{'signature':sig},403)
            leader.req(cb+'/approve',{'signature':sig})
            assert leader.req('approval/queue')['count']==2 and pet.req(cb+'/approval-info')['contacts'][0]['log']['status']=='canceled'
            assert not server.approval_once() and len(calls)==2
            pet.req(cb+'/approval-notify',{'recipient':'leader','confirmedNumber':'6281234567890','consent':True},409)
            lost=transaction();pet.req('transactions',lost,201);lb='transactions/'+lost['id']
            with patch.object(wa,'send_approval',side_effect=wa.WAError('timeout',True)):
                assert server.approval_once()
            assert pet.req(lb+'/approval-info')['contacts'][0]['log']['status']=='uncertain'
            pet.req(lb+'/approval-notify',{'recipient':'leader','confirmedNumber':'6281234567890','consent':True},409)
            changed=transaction();pet.req('transactions',changed,201);ch='transactions/'+changed['id']
            admin.req('users/approval-contact',{'name':'leader','number':'081234567890','autoEnabled':False})
            assert server.approval_once()
            assert pet.req(ch+'/approval-info')['contacts'][0]['log']['status']=='canceled'
            assert len(calls)==2
        assert leader.req('approval/queue')['count']==4
        server.init()
        with server.db() as c:
            assert c.execute("SELECT COUNT(*) FROM approval_notifications WHERE status='accepted'").fetchone()[0]==2
            assert c.execute("SELECT COUNT(*) FROM approval_notifications WHERE status='uncertain'").fetchone()[0]==1
        print('PASS: pending queue, auth and permissions, contact normalization/consent, manual WhatsApp link, automatic configured template, queue idempotency, correct recipient, mock sending, approval and contact cancellation, unknown delivery, persistence')
    finally:httpd.shutdown();httpd.server_close();th.join()
