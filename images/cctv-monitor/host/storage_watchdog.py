#!/usr/bin/env python3
"""Host-only watchdog; never mounts/unmounts, deletes recordings or accesses credentials."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

CONFIG=Path("/etc/cctv-storage-watchdog.json")
STATE=Path("/var/lib/cctv-storage-watchdog/state.json")
CONTAINER="cctv-monitor"
INTERVAL_FAILURES=3
COOLDOWN=600
MAX_ATTEMPTS=2

def run(*args, timeout=8):
    r=subprocess.run(args,text=True,capture_output=True,timeout=timeout)
    if r.returncode: raise RuntimeError(f"{args[0]} gagal (exit {r.returncode})")
    return r.stdout.strip()

def host_probe(path, expected_uuid=None):
    # Exact mount only; no accepting a folder on the system disk.
    data=json.loads(run("findmnt","--mountpoint",path,"--json","-o","TARGET,SOURCE,FSTYPE,UUID,OPTIONS"))["filesystems"]
    if len(data)!=1 or data[0]["target"]!=path:raise RuntimeError("Bukan mount HDD yang tepat")
    m=data[0];src=m["source"].split("[",1)[0]
    if not src.startswith("/dev/"):raise RuntimeError("Watchdog UUID hanya untuk HDD/SSD lokal")
    disk_uuid=m.get("uuid") or run("blkid","-s","UUID","-o","value",src)
    if not disk_uuid or (expected_uuid and disk_uuid!=expected_uuid):raise RuntimeError("UUID HDD berbeda/tidak diketahui")
    if "ro" in m["options"].split(","):raise RuntimeError("HDD read-only")
    # stat/df may block on a disconnected FUSE filesystem: separate commands with timeouts.
    dev=run("stat","-c","%d","--",path)
    if dev==run("stat","-c","%d","--","/"):raise RuntimeError("Path mengarah ke disk sistem")
    if int(run("stat","-f","-c","%b","--",path))<=0:raise RuntimeError("Kapasitas HDD tidak valid")
    return {"uuid":disk_uuid,"device":int(dev),"filesystem":m["fstype"]}

def container_info(path):
    # Do not inspect the environment containing passwords.
    ident=json.loads(run("docker","inspect","--format","{{json .Id}}",CONTAINER))
    running=json.loads(run("docker","inspect","--format","{{json .State.Running}}",ident))
    mounts=json.loads(run("docker","inspect","--format","{{json .Mounts}}",ident))
    rec=[m for m in mounts if m.get("Destination")=="/recordings"]
    if len(rec)!=1 or rec[0].get("Type")!="bind" or rec[0].get("Source")!=path or not rec[0].get("RW"):
        raise RuntimeError("Pemetaan /recordings tidak sesuai; periksa CasaOS, restart tidak dijalankan")
    return ident,running

PROBE="""import os,sys,json,errno
try:
 p='/recordings';d=os.stat(p).st_dev
 if d!=int(sys.argv[1]): print(json.dumps({'state':'stale','reason':'device berbeda dari HDD host'}))
 else:
  v=os.statvfs(p)
  if v.f_flag & getattr(os,'ST_RDONLY',1): print(json.dumps({'state':'blocked','reason':'read-only'}))
  elif not os.access(p,os.W_OK|os.X_OK): print(json.dumps({'state':'blocked','reason':'izin container tidak cukup'}))
  else: print(json.dumps({'state':'healthy','reason':'device cocok'}))
except OSError as e:
 print(json.dumps({'state':'stale' if e.errno in (errno.ENOTCONN,errno.ESTALE,errno.ENODEV,errno.EIO) else 'blocked','reason':'errno '+str(e.errno)}))
"""

def container_probe(ident,host):
    # A timed-out Docker exec is ambiguous: do not restart automatically.
    try:return json.loads(run("docker","exec",ident,"python","-c",PROBE,str(host["device"]),timeout=10))
    except (RuntimeError,subprocess.TimeoutExpired,ValueError) as e:
        return {"state":"blocked","reason":f"Probe container gagal/timeout: {type(e).__name__}"}

def decide(state, observation, now, auto):
    """3 consecutive stale tests, cooldown, limit per incident; healthy resets incident."""
    s=dict(state)
    if observation=="healthy":
        s.update(streak=0,attempts=0)
        return s,False
    if observation!="stale":
        s["streak"]=0
        return s,False
    s["streak"]=int(s.get("streak",0))+1
    allowed=(auto and s["streak"]>=INTERVAL_FAILURES and int(s.get("attempts",0))<MAX_ATTEMPTS
             and (not s.get("last_restart") or now-float(s["last_restart"])>=COOLDOWN))
    return s,allowed

def loadstate():
    try:return json.loads(STATE.read_text())
    except (FileNotFoundError,ValueError):return {}

def save(state):
    STATE.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w",dir=STATE.parent,delete=False) as f:
        json.dump(state,f);name=f.name
    os.replace(name,STATE)

def tick(cfg):
    state=loadstate();now=time.time()
    try:
        host=host_probe(cfg["path"],cfg["uuid"])
        ident,running=container_info(cfg["path"])
        probe=container_probe(ident,host) if running else {"state":"blocked","reason":"Container dihentikan; tidak dihidupkan otomatis"}
    except (RuntimeError,OSError,ValueError,subprocess.TimeoutExpired,KeyError) as e:
        probe={"state":"blocked","reason":f"Host/pemetaan belum siap: {e}"}
    state,allowed=decide(state,probe["state"],now,cfg["auto_restart"])
    print(f'HDD Watchdog: {probe["state"]} | {probe["reason"]} | streak={state.get("streak",0)}',flush=True)
    if allowed:
        try:
            # Final check: same UUID, same currently running container and same stale error.
            host=host_probe(cfg["path"],cfg["uuid"])
            new_id,running=container_info(cfg["path"])
            if new_id!=ident or not running or container_probe(ident,host)["state"]!="stale":
                state["streak"]=0;save(state);return
            state.update(streak=0,attempts=int(state.get("attempts",0))+1,last_restart=now)
            save(state)  # cooldown persists even if daemon returns error
            print("HDD sehat; restart container yang sama untuk memperbarui bind mount.",flush=True)
            run("docker","restart","--time","30",ident,timeout=70)
            print("Restart selesai; probe berikutnya memverifikasi pemulihan.",flush=True)
        except (RuntimeError,OSError,ValueError,subprocess.TimeoutExpired) as e:
            print(f"Pemulihan belum terverifikasi: {e}; cek log dan remount/recreate manual.",flush=True)
    elif probe["state"]=="stale" and state.get("attempts",0)>=MAX_ATTEMPTS:
        print("Batas 2 percobaan tercapai; perlu pemeriksaan manual.",flush=True)
    save(state)

def main():
    global CONFIG, STATE, CONTAINER
    p=argparse.ArgumentParser()
    p.add_argument("--enroll",metavar="MOUNT")
    p.add_argument("--auto-restart",action="store_true")
    p.add_argument("--store",action="store_true",help="use separate App Store container, config and state")
    a=p.parse_args()
    if a.store:
        CONFIG=Path("/etc/cctv-store-storage-watchdog.json")
        STATE=Path("/var/lib/cctv-store-storage-watchdog/state.json")
        CONTAINER="kubikomid-cctv-monitor"
    if a.enroll:
        path=os.path.abspath(a.enroll)
        host=host_probe(path)
        container_info(path)
        print(json.dumps({"path":path,"uuid":host["uuid"],"auto_restart":a.auto_restart}))
    else:
        cfg=json.loads(CONFIG.read_text());tick(cfg)

if __name__=="__main__":
    try:main()
    except Exception as e:
        print(f"Watchdog: {e}",file=sys.stderr);sys.exit(1)
