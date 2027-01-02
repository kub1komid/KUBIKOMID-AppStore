import asyncio
from contextlib import asynccontextmanager
import datetime as dt
import os
from pathlib import Path
import shutil
import subprocess
import threading
import time
from urllib.parse import urlsplit
from fastapi import FastAPI, Request, Depends, HTTPException
from fastapi.responses import FileResponse, StreamingResponse, JSONResponse, Response, RedirectResponse
from starlette.background import BackgroundTask
import core
import discovery
import accounts

STATIC=Path(__file__).parent/"static"
PTZ_LOCK=threading.Lock()

@asynccontextmanager
async def lifespan(app):
    core.init();accounts.init();core.SHUTDOWN.clear();core.reset_health()
    threads=[threading.Thread(target=f,daemon=True) for f in (core.health_monitor,core.scheduler,core.cleanup_monitor)]
    for t in threads:t.start()
    yield
    core.shutdown()
    for t in threads:t.join(timeout=1)

app=FastAPI(title="CCTV Monitoring Professional CasaOS",version="2.3.5",lifespan=lifespan,docs_url=None,redoc_url=None,openapi_url=None)

def actor(request:Request):
    user=accounts.session(request.cookies.get(accounts.COOKIE))
    if not user:raise HTTPException(401,"Login diperlukan. Silakan login kembali.")
    return user

def role(user=Depends(actor)):
    return user["role"]

def csrf(request:Request):
    if request.method not in ("GET","HEAD") and request.headers.get("X-CCTV-Request")!="1":
        raise HTTPException(403,"Request header tidak valid")

def admin(request:Request,r=Depends(role)):
    if r!="admin":raise HTTPException(403,"Hanya Administrator")
    csrf(request)
    return r

def clear_cookie(response, request):
    response.delete_cookie(accounts.COOKIE,path="/",httponly=True,samesite="strict",secure=request.url.scheme=="https")
    return response

@app.exception_handler(accounts.AccountError)
async def account_error(request,exc):
    return JSONResponse({"detail":str(exc)},status_code=exc.status)

@app.middleware("http")
async def headers(request,call_next):
    res=await call_next(request)
    res.headers["Cache-Control"]="no-store"
    res.headers["X-Content-Type-Options"]="nosniff"
    res.headers["X-Frame-Options"]="DENY"
    res.headers["Referrer-Policy"]="no-referrer"
    res.headers["Content-Security-Policy"]="default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' blob: data:; media-src 'self' blob:; connect-src 'self'; frame-ancestors 'none'"
    return res

@app.exception_handler(ValueError)
async def value_error(request,exc):return JSONResponse({"detail":core.sanitize(exc)},status_code=400)
@app.exception_handler(KeyError)
async def key_error(request,exc):return JSONResponse({"detail":"Item tidak ditemukan"},status_code=404)
@app.exception_handler(OSError)
async def io_error(request,exc):return JSONResponse({"detail":core.sanitize(exc)},status_code=503)
@app.exception_handler(Exception)
async def unexpected(request,exc):return JSONResponse({"detail":"Operasi gagal: "+type(exc).__name__},status_code=500)

@app.get("/health")
def health():return {"status":"ok"}

@app.get("/")
def home(request:Request):
    if not accounts.session(request.cookies.get(accounts.COOKIE)):
        return RedirectResponse("/login",status_code=303)
    return FileResponse(STATIC/"index.html")

@app.get("/login")
def login_page(request:Request):
    if accounts.session(request.cookies.get(accounts.COOKIE)):
        return RedirectResponse("/",status_code=303)
    return FileResponse(STATIC/"login.html")

@app.get("/assets/{name}")
def assets(name:str):
    if name not in ("app.js","style.css","icon.svg","login.js","menu-layout.js","mobile-layout.js"):raise HTTPException(404)
    return FileResponse(STATIC/name)

@app.get("/api/setup/status")
def setup_status():
    return {"required": accounts.setup_required()}

@app.post("/api/setup",dependencies=[Depends(csrf)])
def setup(request:Request,body:dict):
    ip=request.client.host if request.client else "unknown"
    accounts.complete_setup(body,ip)
    return {"ok":True,"detail":"Administrator siap. Silakan login."}

@app.post("/api/login",dependencies=[Depends(csrf)])
def login(request:Request,body:dict):
    ip=request.client.host if request.client else "unknown"
    token,user=accounts.login(body.get("username"),body.get("password"),ip)
    accounts.logout(request.cookies.get(accounts.COOKIE))
    response=JSONResponse({"ok":True,"user":user})
    response.set_cookie(accounts.COOKIE,token,max_age=accounts.TTL,httponly=True,
        samesite="strict",secure=request.url.scheme=="https",path="/")
    return response

@app.post("/api/logout",dependencies=[Depends(csrf)])
def logout(request:Request):
    accounts.logout(request.cookies.get(accounts.COOKIE))
    return clear_cookie(JSONResponse({"ok":True}),request)

@app.get("/api/me")
def me(user=Depends(actor)):
    return {k:v for k,v in user.items() if k!="version"}

@app.post("/api/password",dependencies=[Depends(csrf)])
def change_password(request:Request,body:dict,user=Depends(actor)):
    accounts.change_password(user,body)
    return clear_cookie(JSONResponse({"ok":True,"detail":"Password berhasil diubah. Login kembali."}),request)

@app.get("/api/users",dependencies=[Depends(admin)])
def list_users(user=Depends(actor)):
    return accounts.list_users(user)

@app.post("/api/users",dependencies=[Depends(admin)])
def add_user(body:dict,user=Depends(actor)):
    return accounts.add_user(user,body)

@app.put("/api/users/{uid}",dependencies=[Depends(admin)])
def edit_user(uid:str,body:dict,user=Depends(actor)):
    return accounts.set_user(user,uid,body)

@app.delete("/api/users/{uid}",dependencies=[Depends(admin)])
def delete_user(uid:str,user=Depends(actor)):
    accounts.delete_user(user,uid)
    return {"ok":True}

@app.post("/api/users/{uid}/password",dependencies=[Depends(admin)])
def reset_password(uid:str,body:dict,user=Depends(actor)):
    accounts.reset_password(user,uid,body)
    return {"ok":True}

@app.get("/api/status")
def status(user=Depends(actor)):
    r=user["role"]
    rows=[];sc=core.schedules();controls=core.controls();health=core.health_snapshot()
    with core.LOCK:
        for i,c in enumerate(core.cameras()):
            cid=c["record_id"];l=core.LIVE.get(cid);rec=core.RECORDERS.get(cid)
            req=controls.get(cid);sch=sc.get(cid,{})
            desired=bool(req and req["mode"]=="manual") or bool(sch.get("enabled") and core.schedule_active(sch["start"],sch["end"],dt.datetime.now().strftime("%H:%M")) and not core.active_pause(req))
            waiting=("Queued" if health["ready"] else "Storage offline") if desired else "Stopped"
            rows.append({"id":cid,"name":c.get("name","Camera"),"position":i+1,
                "live":l.status if l else "Idle","recording":rec.status if rec and rec.thread.is_alive() and not rec.stop.is_set() else waiting,
                "record_error":rec.error if rec else core.STATUS["schedule_errors"].get(cid,""),
                "schedule":bool(sc.get(cid,{}).get("enabled"))})
    return {"role":r,"username":user["username"],"user_id":user["id"],"cameras":rows,"max_live":core.MAX_LIVE,"max_record":core.MAX_RECORD,
            "storage_warning":health["error"] or core.STATUS["storage_error"],"deleted":core.STATUS["deleted"],"time":dt.datetime.now().isoformat(timespec="seconds")}

@app.get("/api/cameras/{cid}",dependencies=[Depends(admin)])
def camera_detail(cid:str):return core.camera(cid)
@app.post("/api/cameras",dependencies=[Depends(admin)])
def create(body:dict):
    with core.LOCK:
        rows=core.cameras();c=core.validate_camera(body);rows.append(c);core.save_cameras(rows)
    return {"id":c["record_id"]}
@app.put("/api/cameras/{cid}",dependencies=[Depends(admin)])
def update(cid:str,body:dict):
    with core.LOCK:
        if (cid in core.RECORDERS and core.RECORDERS[cid].thread.is_alive()) or core.controls().get(cid,{}).get("mode")=="manual":raise ValueError("Hentikan recording sebelum edit kamera")
        rows=core.cameras();old=core.camera(cid);rows[rows.index(old)]=core.validate_camera(body,old);core.save_cameras(rows);core.reset_live(cid)
    return {"ok":True}
@app.delete("/api/cameras/{cid}",dependencies=[Depends(admin)])
def delete(cid:str):
    with core.LOCK:
        if cid in core.RECORDERS and core.RECORDERS[cid].thread.is_alive():raise ValueError("Hentikan recording sebelum hapus kamera")
        core.camera(cid);core.clear_control(cid);core.save_cameras([c for c in core.cameras() if c["record_id"]!=cid]);core.reset_live(cid)
        # Keep old index and schedule rows; removing camera never removes video.
    return {"ok":True}
@app.post("/api/reorder",dependencies=[Depends(admin)])
def reorder(body:dict):
    with core.LOCK:
        rows=core.cameras();ids=body.get("ids",[]);lookup={c["record_id"]:c for c in rows}
        if len(ids)!=len(rows) or set(ids)!=set(lookup):raise ValueError("Urutan kamera tidak valid")
        core.save_cameras([lookup[cid] for cid in ids])
    return {"ok":True}

@app.post("/api/test",dependencies=[Depends(admin)])
def test(body:dict):
    cfg=core.validate_camera(body,require_url=False)
    url=core.stream_url(cfg,body.get("record",False))
    if not url:raise ValueError("Masukkan URL stream")
    try:
        r=subprocess.run(["ffmpeg","-hide_banner","-loglevel","error",*core.input_args(url),"-map","0:v:0","-frames:v","1","-f","null","-"],capture_output=True,timeout=18)
        if r.returncode:raise ValueError("Video tidak diterima. "+core.sanitize(r.stderr.decode(errors="replace")))
    except subprocess.TimeoutExpired:raise ValueError("Timeout koneksi kamera")
    return {"detail":"Koneksi berhasil, frame video diterima"}

@app.post("/api/discover",dependencies=[Depends(admin)])
def scan():
    known={c.get("onvif_url") for c in core.cameras()}
    return [{"host":host,"url":url,"new":url not in known} for host,url in discovery.discover()]
@app.post("/api/onvif",dependencies=[Depends(admin)])
def onvif(body:dict):
    cfg=core.validate_camera(body,require_url=False)
    try:
        cam,media,profiles=discovery.connect(cfg)
        if body.get("action") in ("live","record"):
            def pixels(p):
                res=getattr(getattr(p,"VideoEncoderConfiguration",None),"Resolution",None)
                return (getattr(res,"Width",0) or 0)*(getattr(res,"Height",0) or 0)
            p=max(profiles,key=pixels) if body["action"]=="record" else min(profiles,key=pixels)
            uri=media.GetStreamUri({"StreamSetup":{"Stream":"RTP-Unicast","Transport":{"Protocol":"RTSP"}},"ProfileToken":p.token}).Uri
            return {"url":uri}
        info=cam.create_devicemgmt_service().GetDeviceInformation()
        return {"model":str(info.Model),"manufacturer":str(info.Manufacturer),"firmware":str(info.FirmwareVersion),"profiles":len(profiles),"ptz":sum(bool(getattr(p,"PTZConfiguration",None)) for p in profiles)}
    except Exception as e:raise ValueError(core.sanitize(e))

@app.post("/api/ptz/{cid}",dependencies=[Depends(admin)])
def ptz(cid:str,body:dict):
    c=core.camera(cid);action=body.get("action")
    with PTZ_LOCK:
        try:
            cam,_,profiles=discovery.connect(c,require_ptz=True)
            p=profiles[0];svc=cam.create_ptz_service();token=p.token
            if action=="presets":
                return [{"name":str(x.Name or x.token),"token":str(x.token)} for x in svc.GetPresets({"ProfileToken":token}) or []]
            if action=="goto":svc.GotoPreset({"ProfileToken":token,"PresetToken":str(body.get("token",""))})
            elif action=="save":svc.SetPreset({"ProfileToken":token,"PresetName":str(body.get("name",""))[:80]})
            elif action=="stop":svc.Stop({"ProfileToken":token,"PanTilt":True,"Zoom":True})
            elif action=="move":
                x,y,z=[max(-0.5,min(.5,float(body.get(k,0)))) for k in ("x","y","z")]
                vel={"Zoom":{"x":z}} if z else {"PanTilt":{"x":x,"y":y}}
                try:svc.ContinuousMove({"ProfileToken":token,"Velocity":vel,"Timeout":"PT1S"});time.sleep(.35)
                finally:svc.Stop({"ProfileToken":token,"PanTilt":not bool(z),"Zoom":bool(z)})
            else:raise ValueError("Aksi PTZ tidak valid")
        except Exception as e:raise ValueError(core.sanitize(e))
    return {"ok":True}

@app.get("/api/live/{cid}",dependencies=[Depends(role)])
async def live(cid:str,request:Request):
    # One FFmpeg process per camera shared among web viewers.
    core.camera(cid);w=core.live(cid)
    async def frames():
        seen=0;last_check=0
        while not await request.is_disconnected() and not core.SHUTDOWN.is_set():
            if time.monotonic()-last_check>2:
                last_check=time.monotonic()
                if not accounts.session(request.cookies.get(accounts.COOKIE)):break
            if w.stop.is_set() or not w.thread.is_alive():break
            w.last_use=time.monotonic()
            if w.frame and w.stamp!=seen:
                seen=w.stamp;frame=w.frame
                yield b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: "+str(len(frame)).encode()+b"\r\n\r\n"+frame+b"\r\n"
            await asyncio.sleep(.13)
    return StreamingResponse(frames(),media_type="multipart/x-mixed-replace; boundary=frame")
@app.get("/api/frame/{cid}",dependencies=[Depends(role)])
def frame(cid:str,since:float=0):
    w=core.live(cid)
    stamp=w.stamp; image=w.frame
    if not image or stamp<=since:return Response(status_code=204)
    return Response(image,media_type="image/jpeg",headers={"X-Frame-Stamp":str(stamp)})

@app.get("/api/snapshot/{cid}",dependencies=[Depends(role)])
def snapshot(cid:str):
    w=core.live(cid)
    if not w.frame:raise HTTPException(503,"Live belum menerima frame")
    return Response(w.frame,media_type="image/jpeg",headers={"Content-Disposition":'attachment; filename="cctv-snapshot.jpg"'})
@app.post("/api/reconnect/{cid}",dependencies=[Depends(admin)])
def reconnect(cid:str):
    core.camera(cid);core.reset_live(cid);return {"ok":True}

@app.post("/api/record/{cid}",dependencies=[Depends(admin)])
def record(cid:str,body:dict):
    core.camera(cid)
    if body.get("action")=="start":
        core.manual_start(cid,body.get("folder") or core.config()["folder"])
    elif body.get("action")=="stop":
        core.manual_stop(cid)
    else:raise ValueError("Aksi recording tidak valid")
    return {"ok":True}

@app.get("/api/schedule/{cid}",dependencies=[Depends(role)])
def schedule(cid:str):
    core.camera(cid)
    return core.schedules().get(cid,{"start":"00:00","end":"00:00","enabled":0,"folder":core.config()["folder"]})
@app.put("/api/schedule/{cid}",dependencies=[Depends(admin)])
def set_schedule(cid:str,body:dict):
    core.camera(cid)
    a,b=[dt.datetime.strptime(body.get(k,""),"%H:%M").strftime("%H:%M") for k in ("start","end")]
    folder=str(core.folder_test(body.get("folder") or core.config()["folder"]))
    with core.LOCK,core.db(core.INDEX) as c:
        c.execute("INSERT OR REPLACE INTO schedules VALUES (?,?,?,?,?)",(cid,a,b,folder,int(bool(body.get("enabled")))))
        c.execute("DELETE FROM record_control WHERE camera=? AND mode='paused'",(cid,))
    return {"ok":True}

@app.get("/api/storage",dependencies=[Depends(role)])
def storage():
    result=core.health_snapshot()
    with core.db(core.INDEX) as c:count=c.execute("SELECT COUNT(*) FROM segments").fetchone()[0]
    result.update(config=core.config(),segments=count,deleted=core.STATUS["deleted"])
    # Mount/write errors are real-time; avoid displaying an older mount error after reconnect.
    result["cleanup_warning"]=core.STATUS["storage_error"] if result["ready"] and "ambang" in core.STATUS["storage_error"] else ""
    return result
@app.put("/api/storage",dependencies=[Depends(admin)])
def set_storage(body:dict):
    cfg=core.config()
    for k in core.DEFAULT:
        if k in body:cfg[k]=body[k]
    cfg["target"]=int(cfg["target"]);cfg["threshold"]=int(cfg["threshold"]);cfg["channels"]=int(cfg["channels"])
    cfg["bitrate"]=int(cfg["bitrate"]);cfg["segment_minutes"]=int(cfg["segment_minutes"])
    if not 1<=cfg["target"]<cfg["threshold"]<=99 or not 1<=cfg["channels"]<=128 or not 100<=cfg["bitrate"]<=16000 or not 1<=cfg["segment_minutes"]<=30 or cfg["codec"] not in ("copy","h265","h264"):raise ValueError("Pengaturan storage tidak valid")
    cfg["enabled"]=bool(cfg["enabled"]);cfg["folder"]=str(core.folder_test(cfg["folder"]))
    core.save_config(cfg);return {"ok":True}
@app.post("/api/storage/test",dependencies=[Depends(admin)])
def storage_test(body:dict):
    core.folder_test(body.get("folder",""));core.HEALTH_WAKE.set();return {"detail":"Read/write/delete OK"}

@app.get("/api/segments",dependencies=[Depends(role)])
def segments(cid:str,date:str):
    datum=dt.date.fromisoformat(date);a=dt.datetime.combine(datum,dt.time());b=a+dt.timedelta(days=1)
    # IDs are index rowids, never use client-supplied filesystem paths.
    with core.db(core.INDEX) as c:
        rows=c.execute("SELECT rowid AS id,camera,path,start,end,mode FROM segments WHERE camera=? AND end>? AND start<? ORDER BY start LIMIT 5000",(cid,a.timestamp(),b.timestamp())).fetchall()
    out=[];h=core.health_snapshot();ready=h["mounted"] and h["total"]>0 and not h["probe_stale"]
    for r in rows:
        try:available=bool(ready and core.storage_path(r["path"],True))
        except (ValueError,OSError):available=False
        out.append({"id":r["id"],"start":r["start"],"end":r["end"],"mode":r["mode"],"available":available,"name":Path(r["path"].replace("\\","/")).name})
    return {"start":a.timestamp(),"end":b.timestamp(),"rows":out}
@app.get("/api/playback-cameras",dependencies=[Depends(role)])
def playback_cameras():
    rows={c["record_id"]:c.get("name","Camera") for c in core.cameras()}
    with core.db(core.INDEX) as c:
        for r in c.execute("SELECT DISTINCT camera FROM segments"):rows.setdefault(r[0],"Archived "+str(r[0])[:8])
    return [{"id":k,"name":v} for k,v in rows.items()]

def segment_path(sid):
    with core.db(core.INDEX) as c:r=c.execute("SELECT path FROM segments WHERE rowid=?",(sid,)).fetchone()
    if not r:raise HTTPException(404,"Rekaman tidak ditemukan")
    return core.storage_path(r[0],True)

def protect(p,delta):
    with core.FILE_LOCK:
        k=str(p);core.PLAYING[k]=core.PLAYING.get(k,0)+delta
        if core.PLAYING[k]<=0:core.PLAYING.pop(k,None)

def reserve_playback(sid):
    h=core.health_snapshot()
    if not h["mounted"] or not h["total"] or h["probe_stale"]:raise HTTPException(503,"Storage is offline; rekaman tidak dihapus.")
    with core.FILE_LOCK:p=segment_path(sid);protect(p,1)
    return p

@app.get("/api/download/{sid}",dependencies=[Depends(role)])
def download(sid:int):
    p=reserve_playback(sid)
    return FileResponse(p,media_type="video/mp4",filename=p.name,background=BackgroundTask(protect,p,-1))
@app.get("/api/play/{sid}",dependencies=[Depends(role)])
async def play(sid:int,request:Request,offset:float=0):
    p=await asyncio.to_thread(reserve_playback,sid)
    # H.264 compatible on-demand playback of original H.265 recordings.
    try:
        proc=await asyncio.create_subprocess_exec("ffmpeg","-hide_banner","-loglevel","error","-ss",str(max(0,offset)),"-i",str(p),"-map","0:v:0","-an","-vf","scale=1280:-2","-c:v","libx264","-pix_fmt","yuv420p","-preset","ultrafast","-threads","2","-movflags","+frag_keyframe+empty_moov+default_base_moof","-f","mp4","pipe:1",stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.DEVNULL)
    except BaseException:await asyncio.to_thread(protect,p,-1);raise
    async def stream():
        try:
            last_check=0
            while not await request.is_disconnected():
                if time.monotonic()-last_check>2:
                    last_check=time.monotonic()
                    if not accounts.session(request.cookies.get(accounts.COOKIE)):break
                data=await proc.stdout.read(65536)
                if not data:break
                yield data
        finally:
            if proc.returncode is None:
                try:proc.kill()
                except ProcessLookupError:pass
                await proc.wait()
            await asyncio.to_thread(protect,p,-1)
    return StreamingResponse(stream(),media_type="video/mp4")
