"""Run against a COPY of the desktop data, with all CCTV processes stopped."""
import argparse
import datetime as dt
import json
from pathlib import Path, PureWindowsPath, PurePosixPath
import re
import shutil
import sqlite3

def remap(value,old,new):
    if not isinstance(value,str) or not value:return value
    iswin=bool(re.match(r"^[A-Za-z]:|^\\\\",old))
    Cls=PureWindowsPath if iswin else PurePosixPath
    try:
        rel=Cls(value).relative_to(Cls(old))
    except ValueError:return value
    if ".." in rel.parts:raise ValueError("Invalid relative path")
    return str(PurePosixPath(new).joinpath(*rel.parts))

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--data",required=True,type=Path);p.add_argument("--old",required=True);p.add_argument("--new",required=True)
    p.add_argument("--apply",action="store_true")
    a=p.parse_args()
    dest=PurePosixPath(a.new)
    if not dest.is_absolute() or ".." in dest.parts or not dest.is_relative_to("/recordings"):
        p.error("--new must be inside /recordings")
    f=a.data/"recordings.sqlite3";sf=a.data/"storage_settings.json"
    if not a.data.is_dir():p.error("data directory does not exist")
    changes=[]
    if f.exists():
        with sqlite3.connect(f) as c:
            for table,column in (("segments","path"),("schedules","folder")):
                if not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",(table,)).fetchone():continue
                for rowid,value in c.execute(f"SELECT rowid,{column} FROM {table}"):
                    new=remap(value,a.old,a.new)
                    if new!=value:changes.append((table,column,rowid,new))
    cfg=json.loads(sf.read_text()) if sf.exists() else None
    nfolder=remap(cfg.get("folder"),a.old,a.new) if cfg is not None else None
    print(f"{len(changes)} recording/schedule paths match; storage folder changed: {bool(cfg is not None and nfolder!=cfg.get('folder'))}")
    if not a.apply:print("Dry run only; add --apply to write");return
    backup=a.data/("pre-casaos-"+dt.datetime.now().strftime("%Y%m%d-%H%M%S-%f"));backup.mkdir(mode=0o700)
    if f.exists():
        with sqlite3.connect(f) as src,sqlite3.connect(backup/f.name) as dst:src.backup(dst)
        with sqlite3.connect(f) as c:
            for table,col,rowid,new in changes:c.execute(f"UPDATE {table} SET {col}=? WHERE rowid=?",(new,rowid))
    if sf.exists():
        shutil.copy2(sf,backup/sf.name);cfg["folder"]=nfolder
        # Explicit re-authorization before deletion on a new volume.
        cfg["enabled"]=False
        temp=sf.with_suffix(".tmp");temp.write_text(json.dumps(cfg,indent=2));temp.replace(sf)
    print("Applied. Original DB/settings backup:",backup)
if __name__=="__main__":main()
