"""Test Docker storage/admin lifecycle without Docker daemon using temporary SQLite files."""
import http.cookiejar,json,os,pathlib,socket,sqlite3,subprocess,sys,tempfile,time,urllib.error,urllib.request,uuid
ROOT=pathlib.Path(__file__).resolve().parents[1]/'images'/'sbi-pallet'/'app';sys.path.insert(0,str(ROOT))
import docker_manage as m,server
sig='data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII='
def request(url,path,d=None,status=200,client=None,csrf=''):
    op=client or urllib.request
    h={'Content-Type':'application/json','Origin':url,'X-CSRF':csrf} if d is not None else {}
    q=urllib.request.Request(url+'/api/mobile/'+path,data=json.dumps(d).encode() if d is not None else None,headers=h)
    try:r=(op.open(q,timeout=5) if client else op.urlopen(q,timeout=5))
    except urllib.error.HTTPError as e:r=e
    body=r.read();assert r.status==status,(path,r.status,body);return json.loads(body)
with tempfile.TemporaryDirectory() as td:
    temp=pathlib.Path(td)
    data=temp/'data'/'pallet.db';src=temp/'old'/'pallet.db'
    assert m.status(data)[0]==10
    assert subprocess.run([sys.executable,str(ROOT/'docker_manage.py'),'--db',str(data),'start'],capture_output=True).returncode==10
    assert not data.exists()
    m.bootstrap(src,'Test-Admin-2026','ADMIN OLD')
    with server.db() as c:
        ident=str(uuid.uuid4())
        d={'id':ident,'number':1,'tanggal':'2026-12-18','supir':'TEST SUPIR','nopol':'BE8154GM','no_do':'5210090977','distributor':'TEST DISTRIBUTOR','jumlah':24,'terima':24,'hp':'081234567890','petugas':'TEST ADMIN','jabatan':'Tally','pallet':'Pallet Kayu','sig0':sig,'sig1':sig,'sig2':sig}
        c.execute('INSERT INTO tx(id,no,data,returned,approved) VALUES(?,?,?,?,?)',(ident,1,json.dumps(d),4,1))
    old_before=src.read_bytes();server.DB=data;server.import_old(str(src));assert src.read_bytes()==old_before
    assert m.status(data)[0]==0
    try:server.import_old(str(src))
    except RuntimeError:pass
    else:raise AssertionError('import overwrite not rejected')
    try:m.bootstrap(data,'Test-Other-2026','OTHER')
    except RuntimeError:pass
    else:raise AssertionError('existing account overwritten')
    backup=temp/'backup.db';m.backup(data,backup)
    counts=server.check_database(backup);assert counts=={'users':1,'tx':1}
    with sqlite3.connect(backup) as c:assert c.execute('SELECT returned,approved FROM tx').fetchone()==(4,1)
    try:m.backup(data,backup)
    except RuntimeError:pass
    else:raise AssertionError('backup overwrite not rejected')
    # Simulate container env and published-port hostname using local HTTP server process.
    sock=socket.socket();sock.bind(('127.0.0.1',0));port=sock.getsockname()[1];sock.close()
    url='http://127.0.0.1:'+str(port)
    env={**os.environ,'SBI_DOCKER':'1'}
    cmd=[sys.executable,str(ROOT/'server.py'),'--db',str(data),'--port',str(port),'--strict-port','--no-browser']
    def launch():
        proc=subprocess.Popen(cmd,env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        for _ in range(100):
            try:
                status=request(url,'status');assert status['version']=='3.6.3' and not status['local'] and not status['needsSetup']
                return proc
            except OSError:time.sleep(.05)
        proc.terminate();raise AssertionError('server startup failed')
    for _ in range(2):
        proc=launch()
        try:
            request(url,'setup',{'password':'Test-Evil-2026','fullName':'OTHER'},403)
            client=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
            auth=request(url,'login',{'name':'admin','password':'Test-Admin-2026'},client=client)
            assert auth['fullName']=='ADMIN OLD'
            r=request(url,'transactions/'+ident,client=client);assert r['returned']==4 and r['approved'] and r['no_do']=='5210090977' and r['transporter']==''
            assert request(url,'ocr/status',client=client)['ready']
        finally:
            proc.terminate();assert proc.wait(timeout=10)==0
    print('PASS: refused empty-volume start, CLI admin, read-only import, no overwrite, validated backup, Docker remote setup disabled, login and data retained through restart, graceful SIGTERM, OCR status')
