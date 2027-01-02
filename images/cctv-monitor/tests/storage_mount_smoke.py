"""Synthetic mountinfo + real temporary directory API/I/O regression.

No host disks mounted or modified by this test. Real Docker/HDD validation is UAT.
"""
import os
import sqlite3
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"server"))
import storage_mount as sm

fixture = """10 1 0:25 / / rw,relatime - overlay overlay rw
20 10 8:1 /DATA/AppData/cctv-monitor/data /data rw - ext4 /dev/sda1 rw
21 10 8:17 / /recordings rw - ext4 /dev/sdb1 rw
22 10 8:1 /media/devmon/DTCCTV /fallback rw - ext4 /dev/sda1 rw
23 10 8:17 /CCTV /subfolder rw - ext4 /dev/sdb1 rw
24 10 0:38 / /nas rw - cifs //nas/CCTV rw
25 10 0:39 / /usb ro - fuseblk /dev/sdc1 ro
26 10 8:18 /My\\040CCTV /some\\040path rw - ext4 /dev/sdd1 rw
"""
entries=sm.parse_mountinfo(fixture)
def m(path,dev):return sm.find_exact(entries,Path(path),dev)
def reject(mount,marker=False,required=True):
    try:sm.classify(mount,marker,"8:1","0:25",required)
    except ValueError:return
    raise AssertionError("Unsafe volume accepted")
assert sm.classify(m("/recordings","8:17"),False,"8:1","0:25")=="auto-mounted"
assert sm.classify(m("/nas","0:38"),False,"8:1","0:25")=="auto-mounted"
assert sm.classify(m("/usb","0:39"),False,"8:1","0:25")=="auto-mounted" # read-only detected separately
reject(m("/fallback","8:1"))
reject(m("/subfolder","8:17"))
reject(None,True)
reject(m("/","0:25"),True)
assert sm.classify(m("/subfolder","8:17"),True,"8:1","0:25")=="legacy-marker"
assert sm.classify(m("/fallback","8:1"),True,"8:1","0:25")=="legacy-marker" # explicitly provisioned old local folder
assert sm.classify(None,True,"8:1","0:25",False)=="legacy-marker"
reject(None,False,False)
assert m("/some path","8:18")["root"]=="/My CCTV"
assert m("/recordings","8:1") is None

with tempfile.TemporaryDirectory() as tmp:
    root=Path(tmp);data=root/"data";record=root/"recordings";data.mkdir();record.mkdir()
    os.environ.update(CCTV_DATA=str(data),CCTV_RECORDINGS=str(record),CCTV_ADMIN_PASSWORD="test-admin-password",CCTV_VIEWER_PASSWORD="test-viewer-password")
    import core
    from app import app
    core.init()
    # Use a real directory for capacity/write tests but mock the detected external mount.
    info={"mode":"auto-mounted","mountpoint":str(record),"filesystem":"ext4","source":"/dev/sdb1","device":"8:17","read_only":False,"marker":False,"token":("8:17","21","/")}
    with sqlite3.connect(core.INDEX) as c:
        c.execute("INSERT INTO segments VALUES (?,?,?,?,?)",("legacy",str(record/"missing.mp4"),1,2,"manual"))
    core.REQUIRE_MOUNT=True
    # This fixture controls probe results explicitly; disable the periodic health
    # worker for this synthetic-mount test so its temporary write check cannot
    # race the assertion about cleanup of the API write-probe file.
    # Real background health remains covered by recovery and container tests.
    with patch.object(core,"health_monitor",side_effect=lambda:core.SHUTDOWN.wait()), TestClient(app) as client:
        h={"X-CCTV-Request":"1"}
        def probe_api():
            # Deterministically refresh the cache with the injected mount metadata.
            core.publish_health(core.storage_status())
            return client.get("/api/storage").json()
        assert client.post("/api/login",headers=h,json={"username":"admin","password":"test-admin-password"}).status_code==200
        with patch.object(sm,"inspect",return_value=info):
            s=probe_api()
            assert s["ready"] and s["mounted"] and s["mode"]=="auto-mounted" and s["total"]>0 and s["segments"]==1,s
            assert client.post("/api/storage/test",headers=h,json={"folder":str(record)}).status_code==200
            assert not (record/".cctv-volume").exists()
            assert not list(record.glob(".cctv-test-*")), "Write probe left a temporary file"
            assert core.require_volume(expected=info["token"])["mode"]=="auto-mounted"
            assert client.post("/api/storage/test",headers=h,json={"folder":str(root)}).status_code==400
            with patch.object(core.tempfile,"NamedTemporaryFile",side_effect=PermissionError("denied")):
                s=probe_api()
                assert s["mounted"] and not s["ready"] and s["total"]>0 and "izin tulis" in s["error"],s
        with patch.object(sm,"inspect",return_value=dict(info,read_only=True)):
            s=probe_api()
            assert s["mounted"] and not s["ready"] and s["total"]>0 and "read-only" in s["error"],s
        with patch.object(sm,"inspect",side_effect=ValueError("Mount /recordings tidak terdeteksi")):
            s=probe_api()
            assert not s["mounted"] and not s["ready"] and s["total"]==0 and s["segments"]==1,s
            assert client.post("/api/storage/test",headers=h,json={"folder":str(record)}).status_code==400
            try:core.cleanup()
            except ValueError:pass
            else:raise AssertionError("Cleanup must fail closed with missing HDD")
        with patch.object(sm,"inspect",return_value=dict(info,token=("8:18","30","/"))):
            try:core.require_volume(writable=True,expected=info["token"])
            except ValueError:pass
            else:raise AssertionError("Changed volume accepted")
        # Legacy original local test branch is still compatible outside Docker.
        core.REQUIRE_MOUNT=False
        (record/".cctv-volume").touch()
        s=probe_api()
        assert s["ready"] and s["mode"]=="legacy-marker" and s["segments"]==1,s
print("PASS: markerless external HDD/NAS policy, fallback/missing mount rejection, subfolder marker, real disk usage and write probe, readonly/permission diagnostics, identity change and legacy index retention")
