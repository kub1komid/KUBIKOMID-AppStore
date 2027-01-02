"""Persistence and headless CCTV processing for the CasaOS edition."""
import datetime as dt
import errno
import json
import logging
import os
from pathlib import Path
import re
import selectors
import shutil
import signal
import sqlite3
import subprocess
import tempfile
import threading
import time
import uuid
from urllib.parse import quote, urlsplit, urlunsplit
import storage_mount

DATA = Path(os.getenv("CCTV_DATA", "/data")).resolve()
RECORDINGS = Path(os.path.abspath(os.getenv("CCTV_RECORDINGS", "/recordings"))) # do not stat a potentially disconnected mount at import
DB = DATA / "enterprise.sqlite3"
INDEX = DATA / "recordings.sqlite3"
SETTINGS = DATA / "storage_settings.json"
MAX_LIVE = min(128, max(1, int(os.getenv("CCTV_MAX_LIVE", "32"))))
MAX_RECORD = min(128, max(1, int(os.getenv("CCTV_MAX_RECORD", "32"))))
MARKER = RECORDINGS / ".cctv-volume"
REQUIRE_MOUNT = os.getenv("CCTV_REQUIRE_MOUNT", "1" if str(RECORDINGS)=="/recordings" else "0") == "1"
FIELDS = ("name", "username", "password", "url", "record_url", "onvif_url",
          "onvif_host", "onvif_port", "onvif_username", "onvif_password")
DEFAULT = {"enabled": False, "threshold": 80, "target": 75,
           "folder": str(RECORDINGS), "channels":16, "codec":"h265",
           "bitrate":210, "segment_minutes":5}
LOCK = threading.RLock()
FILE_LOCK = threading.RLock() # isolate storage/playback I/O from live/status lock

def db(path):
    conn = sqlite3.connect(path, timeout=15)
    conn.row_factory = sqlite3.Row
    return conn

def init():
    DATA.mkdir(parents=True, exist_ok=True)
    with db(DB) as c:
        c.execute("CREATE TABLE IF NOT EXISTS cameras (position INTEGER PRIMARY KEY, config TEXT NOT NULL)")
        c.execute("CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT)")
        if not c.execute("SELECT 1 FROM settings WHERE key='migrated'").fetchone():
            # Do not overwrite existing rows even if the original migration marker is absent.
            if not c.execute("SELECT 1 FROM cameras LIMIT 1").fetchone():
                old = DATA / "cameras.json"
                if old.exists():
                    rows = json.loads(old.read_text(encoding="utf-8"))
                    c.executemany("INSERT INTO cameras VALUES (?,?)",
                                  [(i,json.dumps(x)) for i,x in enumerate(rows)])
            c.execute("INSERT OR IGNORE INTO settings VALUES ('migrated','1')")
        for row in c.execute("SELECT * FROM cameras").fetchall():
            cfg = json.loads(row["config"])
            if not cfg.get("record_id"):
                cfg["record_id"] = uuid.uuid4().hex
                c.execute("UPDATE cameras SET config=? WHERE position=?", (json.dumps(cfg),row["position"]))
    with db(INDEX) as c:
        c.execute("CREATE TABLE IF NOT EXISTS segments(camera TEXT,path TEXT,start REAL,end REAL,mode TEXT)")
        c.execute("CREATE TABLE IF NOT EXISTS schedules(camera TEXT PRIMARY KEY,start TEXT,end TEXT,folder TEXT,enabled INTEGER)")
        c.execute("CREATE TABLE IF NOT EXISTS record_control(camera TEXT PRIMARY KEY, mode TEXT NOT NULL, folder TEXT, until REAL)")
        c.execute("CREATE INDEX IF NOT EXISTS casaos_segments_time ON segments(camera,start,end)")
        c.execute("CREATE INDEX IF NOT EXISTS casaos_segments_path ON segments(path)")
    if not SETTINGS.exists():
        save_config(DEFAULT)

def cameras():
    with db(DB) as c:
        return [json.loads(r[0]) for r in c.execute("SELECT config FROM cameras ORDER BY position")]

def camera(cid):
    for c in cameras():
        if c["record_id"] == cid:
            return c
    raise KeyError("Kamera tidak ditemukan")

def save_cameras(rows):
    if len(rows)>128: raise ValueError("Maksimal 128 kamera")
    with LOCK, db(DB) as c:
        c.execute("DELETE FROM cameras")
        c.executemany("INSERT INTO cameras VALUES (?,?)",[(i,json.dumps(x,ensure_ascii=False)) for i,x in enumerate(rows)])

def validate_camera(body, old=None, require_url=True):
    cfg = dict(old or {})
    for k in FIELDS:
        if k in body:
            if not isinstance(body[k], str): raise ValueError("Nilai konfigurasi tidak valid")
            cfg[k] = body[k].strip() if not k.endswith("password") else body[k]
    cfg.setdefault("name","")
    cfg.setdefault("url","")
    if require_url and not cfg["name"]: raise ValueError("Nama kamera wajib diisi")
    for k in ("url","record_url","onvif_url"):
        value=cfg.get(k,"")
        if not value:
            if k=="url" and require_url: raise ValueError("Live URL wajib diisi")
            continue
        u=urlsplit(value); _=u.port
        allowed=("http","https") if k=="onvif_url" else ("rtsp","rtsps","http","https")
        if u.scheme.lower() not in allowed or not u.hostname: raise ValueError("URL kamera tidak valid")
    if cfg.get("onvif_port") and not 1<=int(cfg["onvif_port"])<=65535:
        raise ValueError("Port ONVIF harus 1–65535")
    cfg.setdefault("record_id",uuid.uuid4().hex)
    return cfg

def stream_url(c, record=False):
    url = c.get("record_url") if record else ""
    url = url or c["url"]
    u=urlsplit(url)
    if c.get("username"):
        auth=quote(c["username"],safe="")+":"+quote(c.get("password",""),safe="")
        return urlunsplit((u.scheme,auth+"@"+u.netloc.rsplit("@",1)[-1],u.path,u.query,u.fragment))
    return url

def input_args(url):
    if urlsplit(url).scheme.lower() in ("rtsp","rtsps"):
        return ["-rtsp_transport","tcp","-timeout","5000000","-i",url]
    return ["-rw_timeout","5000000","-i",url]

def sanitize(message):
    return re.sub(r"(?i)(?:rtsps?|https?)://[^\s<>]+", "[stream URL]", str(message))[:500]

def config():
    data=dict(DEFAULT)
    if SETTINGS.exists():
        data.update(json.loads(SETTINGS.read_text(encoding="utf-8")))
    return data

def save_config(cfg):
    DATA.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile("w",dir=DATA,delete=False,encoding="utf-8") as f:
        json.dump(cfg,f,indent=2); temp=f.name
    os.replace(temp,SETTINGS)

def storage_error_message(e):
    code=getattr(e,"errno",None)
    labels={errno.ENOTCONN:"HDD/mount terputus (Errno 107). Periksa mount host; watchdog memulihkan container hanya bila HDD sehat.",
            errno.ESTALE:"Mount rekaman stale. Periksa HDD dan bind mount Docker.",
            errno.EIO:"Gangguan I/O HDD. Cek kabel, daya dan kesehatan disk.",
            errno.ENODEV:"Perangkat HDD tidak tersedia.",errno.EROFS:"HDD read-only.",
            errno.ENOSPC:"Penyimpanan penuh."}
    return labels.get(code,sanitize(e))

def require_volume(writable=False, expected=None):
    info=storage_mount.inspect(RECORDINGS,DATA,REQUIRE_MOUNT)
    if expected is not None and info["token"]!=expected:
        raise ValueError("Volume rekaman berubah/terputus. Operasi dihentikan.")
    if writable and info["read_only"]:
        raise ValueError("HDD terdeteksi tetapi read-only. Periksa mount RW.")
    return info

def storage_path(path, must_exist=False, expected=None):
    require_volume(expected=expected)
    p=Path(path)
    if not p.is_absolute(): raise ValueError("Folder harus berupa path absolut Linux")
    p=p.resolve()
    if not p.is_relative_to(RECORDINGS): raise ValueError("Lokasi harus berada di /recordings (peta ulang path Windows terlebih dahulu)")
    if must_exist and not p.is_file(): raise FileNotFoundError("File rekaman tidak tersedia")
    # Reject nested mounts / paths delivering to another device.
    parent=p
    while not parent.exists() and parent!=RECORDINGS:parent=parent.parent
    if parent.stat().st_dev!=RECORDINGS.stat().st_dev:
        raise ValueError("Path menunjuk filesystem di luar volume rekaman")
    return p

def test_write(p, expected):
    require_volume(writable=True,expected=expected)
    try:
        with tempfile.NamedTemporaryFile(prefix=".cctv-test-",dir=p) as f:
            f.write(b"CCTV"); f.flush(); os.fsync(f.fileno()); f.seek(0)
            if f.read()!=b"CCTV":raise OSError("Gagal membaca kembali file tes")
    except PermissionError as e:
        raise ValueError("HDD terdeteksi tetapi izin tulis ditolak. Periksa UID/GID container dan ownership/opsi mount.") from e
    require_volume(writable=True,expected=expected)

def folder_test(folder):
    info=require_volume(writable=True)
    p=storage_path(folder,expected=info["token"])
    p.mkdir(parents=True,exist_ok=True)
    test_write(p,info["token"])
    return p

def storage_status():
    result={"ready":False,"mounted":False,"total":0,"used":0,"free":0,
            "mountpoint":str(RECORDINGS),"filesystem":"","source":"","device":"",
            "mode":"","marker":False,"read_only":False,"error":"","cleanup_safe":False}
    try:
        info=require_volume()
        result.update({k:v for k,v in info.items() if k!="token"})
        result["mounted"]=True
        result["total"],result["used"],result["free"]=shutil.disk_usage(RECORDINGS)
        test_write(RECORDINGS,info["token"])
        result["ready"]=True;result["cleanup_safe"]=True
    except (OSError,ValueError) as e:
        result["error"]=storage_error_message(e)
        # A full, verified RW disk still needs indexed overwrite; do not bypass
        # guard for a missing, stale, read-only or permission-denied mount.
        if result["mounted"] and result["total"] and not result["read_only"] and getattr(e,"errno",None) in (errno.ENOSPC,errno.EDQUOT):
            result["cleanup_safe"]=True
    return result

# Only one probe worker; stale result fails closed even if a kernel I/O hangs.
HEALTH_LOCK=threading.Lock()
HEALTH={"result":None,"stamp":0.0,"checked_at":None,"last_ready":None,"outage_since":None,"recoveries":0}
HEALTH_WAKE=threading.Event()

def publish_health(result):
    with HEALTH_LOCK:
        at=time.time()
        prior=HEALTH["result"]
        if result["ready"]:
            if HEALTH["outage_since"] is not None:HEALTH["recoveries"]+=1
            HEALTH["last_ready"]=at;HEALTH["outage_since"]=None
        elif HEALTH["outage_since"] is None:HEALTH["outage_since"]=at
        HEALTH.update(result=dict(result),stamp=time.monotonic(),checked_at=at)

def health_snapshot():
    with HEALTH_LOCK:
        h=dict(HEALTH)
    out=dict(h["result"] or {"ready":False,"mounted":False,"total":0,"used":0,"free":0,"mountpoint":str(RECORDINGS),"filesystem":"","source":"","device":"","mode":"","marker":False,"read_only":False,"error":"Memeriksa storage..."})
    stale=h["result"] is not None and time.monotonic()-h["stamp"]>45
    if stale:
        out.update(ready=False,cleanup_safe=False,total=0,used=0,free=0,error="Storage probe timeout/stale. Recording tidak dimulai sampai HDD kembali terverifikasi.")
    out.update(checked_at=h["checked_at"],last_ready=h["last_ready"],outage_since=h["outage_since"],recoveries=h["recoveries"],probe_stale=stale,monitor_interval=15)
    return out

def health_monitor():
    while not SHUTDOWN.is_set():
        HEALTH_WAKE.clear()
        try:publish_health(storage_status())
        except Exception as e:publish_health(dict(ready=False,mounted=False,total=0,used=0,free=0,mountpoint=str(RECORDINGS),error=storage_error_message(e)))
        HEALTH_WAKE.wait(15)

def reset_health():
    with HEALTH_LOCK:HEALTH.update(result=None,stamp=0.0,checked_at=None,last_ready=None,outage_since=None,recoveries=0)

def schedule_active(start,end,now):
    return start==end or (start<=now<end if start<end else now>=start or now<end)

def schedules():
    with db(INDEX) as c:return {r["camera"]:dict(r) for r in c.execute("SELECT * FROM schedules")}

def stop_proc(proc, graceful=False):
    if proc is None:return
    if proc.poll() is None:
        try:
            if graceful and proc.stdin:
                proc.stdin.write(b"q\n");proc.stdin.flush()
            else:proc.terminate()
            proc.wait(timeout=5)
        except (OSError,subprocess.TimeoutExpired):
            proc.kill();proc.wait()
    for f in (proc.stdin,proc.stdout):
        if f:f.close()

class Live:
    def __init__(self, camera):
        self.camera=camera; self.frame=None; self.stamp=0; self.status="Connecting"
        self.last_use=time.monotonic(); self.stop=threading.Event()
        self.thread=threading.Thread(target=self.run,daemon=True)
        self.thread.start()
    def run(self):
        while not self.stop.is_set() and time.monotonic()-self.last_use<25:
            p=None
            try:
                self.status="Connecting"; self.frame=None
                p=subprocess.Popen(["ffmpeg","-hide_banner","-loglevel","error",*input_args(stream_url(self.camera)),
                    "-an","-vf","fps=4,scale=640:-2","-c:v","mjpeg","-threads","1","-q:v","6","-f","image2pipe","pipe:1"],
                    stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
                buf=b""; last=time.monotonic()
                with selectors.DefaultSelector() as sel:
                    sel.register(p.stdout,selectors.EVENT_READ)
                    while not self.stop.is_set() and time.monotonic()-self.last_use<25:
                        if p.poll() is not None or time.monotonic()-last>15:break
                        if not sel.select(.5):continue
                        chunk=os.read(p.stdout.fileno(),65536)
                        if not chunk:break
                        buf+=chunk
                        while True:
                            a=buf.find(b"\xff\xd8"); b=buf.find(b"\xff\xd9",max(0,a+2))
                            if a<0 or b<0:break
                            self.frame=buf[a:b+2]; self.stamp=time.monotonic(); self.status="Online";last=self.stamp;buf=buf[b+2:]
                        if len(buf)>5_000_000:buf=b""
            except (OSError,ValueError):pass
            finally:stop_proc(p)
            self.frame=None; self.status="Reconnecting";self.stop.wait(3)
        self.status="Idle";self.frame=None

LIVE={}
RECORDERS={}
MANUAL_STOP=set()
PLAYING={}
STATUS={"deleted":0,"storage_error":"","schedule_errors":{}}
def live(cid):
    with LOCK:
        w=LIVE.get(cid)
        if w and not w.thread.is_alive():LIVE.pop(cid,None);w=None
        if w is None:
            for key,worker in list(LIVE.items()):
                if not worker.thread.is_alive():LIVE.pop(key,None)
            if len(LIVE)>=MAX_LIVE:raise ValueError("Batas live stream server tercapai; kurangi layout")
            w=LIVE[cid]=Live(camera(cid))
        w.last_use=time.monotonic()
        return w

def reset_live(cid):
    with LOCK:
        w=LIVE.pop(cid,None)
        if w:w.stop.set()

def duration(path):
    r=subprocess.run(["ffprobe","-v","error","-select_streams","v:0","-show_entries","stream=codec_type:format=duration","-of","json",str(path)],capture_output=True,timeout=15,check=True)
    d=json.loads(r.stdout)
    seconds=float(d.get("format",{}).get("duration",0)) if d.get("streams") else 0
    if seconds>0:
        subprocess.run(["ffmpeg","-v","error","-i",str(path),"-map","0:v:0","-frames:v","1","-f","null","-"],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=15,check=True)
    return seconds

class Recorder:
    def __init__(self,c,folder,mode):
        self.c=c; self.folder=folder; self.mode=mode; self.stop=threading.Event()
        self.status="Connecting";self.error=""
        self.thread=threading.Thread(target=self.run,daemon=True);self.thread.start()
    def run(self):
        cid=self.c["record_id"]
        while not self.stop.is_set():
            p=None; path=None; volume_token=None
            try:
                if not health_snapshot()["ready"]:raise ValueError("Storage offline: menunggu verifikasi HDD")
                cfg=config(); volume_token=require_volume(writable=True)["token"]; folder=folder_test(self.folder)
                require_volume(writable=True,expected=volume_token)
                name=re.sub(r"[^\w-]+","_",self.c.get("name","camera"))[:60] or "camera"
                path=folder/(name+"_"+dt.datetime.now().strftime("%Y%m%d_%H%M%S")+"_"+uuid.uuid4().hex[:8]+".mp4")
                start=time.time()
                codec=cfg.get("codec","h265"); bitrate=max(100,min(16000,int(cfg.get("bitrate",210))))
                enc=["-c:v","copy"] if codec=="copy" else ["-c:v","libx265" if codec=="h265" else "libx264","-preset","ultrafast","-b:v",f"{bitrate}k","-maxrate",f"{bitrate+10}k","-bufsize",f"{bitrate*2}k","-pix_fmt","yuv420p","-threads","2","-g","50"]
                if codec=="h265":enc+=["-tag:v","hvc1","-x265-params","pools=2:frame-threads=2"]
                seconds=max(60,min(1800,int(cfg.get("segment_minutes",5))*60))
                self.status="Connecting"; self.error=""
                with tempfile.TemporaryFile() as log:
                    p=subprocess.Popen(["ffmpeg","-hide_banner","-loglevel","error","-y",*input_args(stream_url(self.c,True)),
                        "-map","0:v:0","-an",*enc,"-t",str(seconds),"-movflags","+frag_keyframe+empty_moov+default_base_moof","-frag_duration","2000000","-flush_packets","1",str(path)],
                        stdin=subprocess.PIPE,stdout=subprocess.DEVNULL,stderr=log)
                    changed=time.monotonic(); size=0
                    while p.poll() is None and not self.stop.wait(.5):
                        if not health_snapshot()["ready"]:raise ValueError("Storage tidak lagi terverifikasi")
                        require_volume(writable=True,expected=volume_token)
                        n=path.stat().st_size if path.exists() else 0
                        if n>size:size=n;changed=time.monotonic();self.status="REC" if n>4096 else "Connecting"
                        if time.monotonic()-changed>90 or time.time()-start>seconds+120:
                            self.error="Recording stalled";break
                    stop_proc(p,True)
                    if p.returncode and not self.stop.is_set():
                        log.seek(0);self.error=sanitize(log.read().decode(errors="replace")[-600:]) or "FFmpeg gagal"
            except Exception as e:self.error=storage_error_message(e)
            finally:
                if p and p.poll() is None:stop_proc(p,True)
            if path and volume_token is not None:
                try:
                    require_volume(expected=volume_token)
                    if not path.is_file():raise FileNotFoundError("Segmen tidak tersedia")
                    d=duration(path)
                    require_volume(expected=volume_token)
                    if d>0:
                        with db(INDEX) as conn:conn.execute("INSERT INTO segments VALUES (?,?,?,?,?)",(cid,str(path),start,start+d,self.mode))
                    else:raise ValueError("Durasi tidak valid")
                except Exception:
                    self.error=self.error or "Segmen belum valid atau gagal diindeks"
                    # Preserve nonempty files for forensic recovery.
                    # Do not delete even empty files when the mount may have changed.
                    pass
            if self.error:self.status="Storage offline" if not health_snapshot()["ready"] else "Reconnecting";self.stop.wait(5)
        self.status="Stopped"

def start_record(cid,folder,mode):
    with LOCK:
        if cid in RECORDERS and RECORDERS[cid].thread.is_alive():return RECORDERS[cid]
        count=sum(r.thread.is_alive() for r in RECORDERS.values())
        if count>=MAX_RECORD:raise ValueError("Batas recording server tercapai")
        c=camera(cid);r=RECORDERS[cid]=Recorder(c,folder,mode);return r

def stop_record(cid):
    with LOCK:
        if cid in RECORDERS:RECORDERS[cid].stop.set()

def controls():
    with db(INDEX) as c:return {r["camera"]:dict(r) for r in c.execute("SELECT * FROM record_control")}

def manual_start(cid,folder):
    # Lexical validation; actual mount/subdirectory and write test occur in the recorder.
    p=Path(folder)
    if not p.is_absolute() or not p.is_relative_to(RECORDINGS) or ".." in p.parts:
        raise ValueError("Folder recording harus berada di /recordings")
    with LOCK:
        camera(cid)
        r=RECORDERS.get(cid)
        if r and r.thread.is_alive() and not r.stop.is_set():
            p=Path(r.folder);r.mode="manual"
        with db(INDEX) as c:c.execute("INSERT OR REPLACE INTO record_control VALUES (?,?,?,?)",(cid,"manual",str(p),None))
        MANUAL_STOP.discard(cid)
        # Scheduler activates the stored request only after a healthy probe.
        HEALTH_WAKE.set()

def manual_stop(cid):
    with LOCK:
        s=schedules().get(cid);now=dt.datetime.now();until=None
        if s and s["enabled"] and schedule_active(s["start"],s["end"],now.strftime("%H:%M")):
            if s["start"]==s["end"]:until=-1 # continuous schedule, paused until changed/start
            else:
                end=dt.datetime.combine(now.date(),dt.time.fromisoformat(s["end"]))
                if end<=now:end+=dt.timedelta(days=1)
                until=end.timestamp()
        with db(INDEX) as c:
            c.execute("DELETE FROM record_control WHERE camera=?",(cid,))
            if until is not None:c.execute("INSERT INTO record_control VALUES (?,?,?,?)",(cid,"paused",None,until))
        stop_record(cid)

def active_pause(control,now=None):
    return bool(control and control["mode"]=="paused" and (control["until"]==-1 or control["until"]>(time.time() if now is None else now)))

def clear_pause(cid):
    with db(INDEX) as c:c.execute("DELETE FROM record_control WHERE camera=? AND mode='paused'",(cid,))

def clear_control(cid):
    with db(INDEX) as c:c.execute("DELETE FROM record_control WHERE camera=?",(cid,))

def cleanup():
    cfg=config(); threshold=int(cfg["threshold"]);target=int(cfg["target"])
    if not 1<=target<threshold<=99:raise ValueError("Storage threshold tidak valid")
    info=require_volume(writable=True);token=info["token"]
    total,used,free=shutil.disk_usage(RECORDINGS)
    if not cfg.get("enabled") or used/total<threshold/100:return
    with FILE_LOCK,db(INDEX) as c:
        for r in c.execute("SELECT path,MIN(start) FROM segments GROUP BY path ORDER BY MIN(start)").fetchall():
            if used/total<=target/100:break
            try:
                require_volume(writable=True,expected=token)
                p=storage_path(r[0],True,expected=token)
                if not re.search(r"_\d{8}_\d{6}_[0-9a-f]{8}\.mp4$",p.name,re.I) or PLAYING.get(str(p)):continue
                # Only indexed files beneath the configured recordings mount, not arbitrary data.
                if Path(r[0]).is_symlink():continue
                require_volume(writable=True,expected=token)
                p.unlink();c.execute("DELETE FROM segments WHERE path=?",(r[0],));c.commit()
                STATUS["deleted"]+=1;total,used,free=shutil.disk_usage(RECORDINGS)
            except (ValueError,OSError):
                require_volume(writable=True,expected=token)
                continue
    if used/total>=threshold/100:raise ValueError("Storage masih di atas ambang; file yang memenuhi syarat tidak cukup")

SHUTDOWN=threading.Event()
def scheduler():
    while not SHUTDOWN.is_set():
        try:
            now=dt.datetime.now().strftime("%H:%M")
            ready=health_snapshot()["ready"]
            with LOCK:
                rows=schedules();requests=controls()
                for k,r in list(RECORDERS.items()):
                    if not r.thread.is_alive():RECORDERS.pop(k,None)
                for c in cameras():
                    cid=c["record_id"];s=rows.get(cid);req=requests.get(cid)
                    manual=bool(req and req["mode"]=="manual")
                    active=bool(s and s["enabled"] and schedule_active(s["start"],s["end"],now))
                    paused=active_pause(req)
                    if req and req["mode"]=="paused" and not paused:clear_pause(cid)
                    desired=manual or (active and not paused)
                    r=RECORDERS.get(cid)
                    if desired and not r:
                        if not ready:
                            STATUS["schedule_errors"][cid]="Menunggu HDD terverifikasi; recording akan dicoba kembali."
                            continue
                        try:start_record(cid,req["folder"] if manual else s["folder"],"manual" if manual else "scheduled");STATUS["schedule_errors"].pop(cid,None)
                        except Exception as e:STATUS["schedule_errors"][cid]=storage_error_message(e)
                    elif not desired and r:r.stop.set()
                    if not desired:STATUS["schedule_errors"].pop(cid,None)
        except Exception as e:logging.error("Scheduler: %s",sanitize(e))
        SHUTDOWN.wait(3)

def cleanup_monitor():
    while not SHUTDOWN.is_set():
        try:
            if health_snapshot().get("cleanup_safe"):cleanup();STATUS["storage_error"]=""
        except Exception as e:STATUS["storage_error"]=storage_error_message(e)
        SHUTDOWN.wait(60)

def shutdown():
    SHUTDOWN.set();HEALTH_WAKE.set()
    with LOCK:
        workers=list(LIVE.values())+list(RECORDERS.values())
        for w in workers:w.stop.set()
    deadline=time.monotonic()+35
    for w in workers:w.thread.join(max(0,deadline-time.monotonic()))
