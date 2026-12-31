"""Regression: file install must occur only after every SQLite connection closes."""
import pathlib, sqlite3, tempfile, sys
from unittest.mock import patch
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/'images'/'sbi-pallet'/'app'))
import server
with tempfile.TemporaryDirectory() as directory:
    root=pathlib.Path(directory)
    source=root/'legacy.db';server.DB=root/'new'/'pallet.db'
    c=sqlite3.connect(source)
    c.executescript("CREATE TABLE users(name TEXT PRIMARY KEY,password TEXT,role TEXT); CREATE TABLE tx(id TEXT PRIMARY KEY,no INTEGER UNIQUE,data TEXT,returned INTEGER DEFAULT 0,approved INTEGER DEFAULT 0);")
    c.execute("INSERT INTO users VALUES('admin','placeholder','admin')");c.commit();c.close()
    original=source.read_bytes();real_connect=sqlite3.connect;real_link=server.os.link
    handles=set();attempts=[]
    class Tracked(sqlite3.Connection):
        def __init__(self,*a,**k):
            super().__init__(*a,**k);handles.add(id(self))
        def close(self):
            try:return super().close()
            finally:handles.discard(id(self))
    def connect(*a,**k):return real_connect(*a,**k,factory=Tracked)
    def install(a,b):
        assert not handles, "SQLite handles still open during file installation"
        attempts.append(1)
        if len(attempts)==1:raise PermissionError("Simulated transient Windows lock")
        return real_link(a,b)
    with patch.object(server.sqlite3,'connect',connect),patch.object(server.os,'link',install):
        server.import_old(source)
        assert not handles
    assert server.check_database(server.DB)=={'users':1,'tx':0}
    assert original==source.read_bytes()
    assert len(attempts)==2
    assert not list(server.DB.parent.glob('pallet-import-*.tmp'))
    try:server.import_old(source)
    except RuntimeError as e:assert 'sudah ada' in str(e)
    else:raise AssertionError("Overwrite should be refused")
    print("PASS: all SQLite handles explicitly closed, transient file-lock retry, source unchanged, no temporary leftovers, no overwrite")
