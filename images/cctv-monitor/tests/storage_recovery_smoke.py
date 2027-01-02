"""Test recovery policy without mounting or restarting real disks/containers."""
import errno
import importlib.util
import os
from pathlib import Path
import sys
import tempfile
import time
from unittest.mock import patch
root=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location("watchdog",root/"host"/"storage_watchdog.py")
wd=importlib.util.module_from_spec(spec);spec.loader.exec_module(wd)
s={}
for i in range(2):
    s,go=wd.decide(s,"stale",100+i*30,True);assert not go
s,go=wd.decide(s,"stale",160,True);assert go
s.update(last_restart=160,attempts=1,streak=0)
for i in range(3):s,go=wd.decide(s,"stale",190+i*30,True)
assert not go
s,go=wd.decide(s,"stale",800,True);assert go
s.update(attempts=2,last_restart=800)
s,go=wd.decide(s,"stale",2000,True);assert not go
s,go=wd.decide(s,"blocked",2001,True);assert not go and s["streak"]==0
s,go=wd.decide(s,"healthy",2002,True);assert not go and s["attempts"]==0
for i in range(10):s,go=wd.decide(s,"stale",2100+i*30,False);assert not go

with tempfile.TemporaryDirectory() as tmp:
    tmp=Path(tmp);wd.STATE=tmp/"state.json"
    cfg={"path":"/media/devmon/DTCCTV","uuid":"test-uuid","auto_restart":True}
    with patch.object(wd,"host_probe",return_value={"uuid":"test-uuid","device":11}),patch.object(wd,"container_info",return_value=("id",True)),patch.object(wd,"container_probe",return_value={"state":"stale","reason":"errno 107"}),patch.object(wd,"run",return_value="id") as run:
        wd.tick(cfg);wd.tick(cfg);assert not run.called
        wd.tick(cfg);assert run.call_count==1 and run.call_args.args[:3]==("docker","restart","--time")
        wd.tick(cfg);wd.tick(cfg);wd.tick(cfg);assert run.call_count==1
    with patch.object(wd,"host_probe",side_effect=RuntimeError("UUID changed")),patch.object(wd,"run") as run:
        wd.tick(cfg);assert not run.called
    with patch.object(wd,"host_probe",return_value={"uuid":"test-uuid","device":11}),patch.object(wd,"container_info",return_value=("id",False)),patch.object(wd,"run") as run:
        wd.tick(cfg);assert not run.called

    data=tmp/"data";record=tmp/"recordings";data.mkdir();record.mkdir()
    os.environ.update(CCTV_DATA=str(data),CCTV_RECORDINGS=str(record))
    sys.path.insert(0,str(root/"server"))
    import core
    core.init()
    cfg={"name":"test","url":"rtsp://127.0.0.1/test","record_id":"c1"}
    core.save_cameras([cfg])
    core.manual_start("c1",str(record))
    assert core.controls()["c1"]["mode"]=="manual"
    core.init();assert core.controls()["c1"]["folder"]==str(record)
    core.manual_stop("c1");assert "c1" not in core.controls()
    with core.db(core.INDEX) as db:db.execute("INSERT INTO schedules VALUES (?,?,?,?,?)",("c1","00:00","00:00",str(record),1))
    core.manual_stop("c1");assert core.active_pause(core.controls()["c1"])
    core.init();assert core.active_pause(core.controls()["c1"])
    core.clear_pause("c1");assert "c1" not in core.controls()
    with patch.object(core.storage_mount,"inspect",side_effect=OSError(errno.ENOTCONN,"transport endpoint not connected")):
        bad=core.storage_status();assert not bad["ready"] and "107" in bad["error"]
    (record/".cctv-volume").touch()
    with patch.object(core,"test_write",side_effect=OSError(errno.ENOSPC,"disk full")):
        full=core.storage_status();assert not full["ready"] and full["cleanup_safe"] and full["total"]>0
    core.publish_health(bad);assert not core.health_snapshot()["ready"]
    core.publish_health(dict(bad,ready=True,total=100));assert core.health_snapshot()["recoveries"]==1
    with core.HEALTH_LOCK:core.HEALTH["stamp"]=time.monotonic()-60
    snap=core.health_snapshot();assert snap["probe_stale"] and not snap["ready"] and snap["total"]==0
print("PASS: watchdog debounce, cooldown, restart limit, UUID failure, stopped container, persistent intent, manual Stop, error 107 and stale probe")

# Store enrollment targets a distinct container, state directory and config.
from contextlib import redirect_stdout
import io, json
with patch.object(sys,"argv",["storage_watchdog.py","--enroll","/mnt/test-store","--store"]), \
     patch.object(wd,"host_probe",return_value={"uuid":"uuid-store"}), \
     patch.object(wd,"container_info",return_value=("store-id",True)), redirect_stdout(io.StringIO()) as output:
    wd.main()
    assert wd.CONTAINER=="kubikomid-cctv-monitor"
    assert wd.CONFIG.name=="cctv-store-storage-watchdog.json"
    assert wd.STATE.parent.name=="cctv-store-storage-watchdog"
    assert json.loads(output.getvalue())["uuid"]=="uuid-store"
print("PASS: isolated App Store watchdog enrollment.")
