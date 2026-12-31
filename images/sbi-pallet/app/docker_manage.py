"""Explicit administrative commands for the persistent Docker volume."""
import argparse,datetime as dt,getpass,os,sqlite3,sys,tempfile
from contextlib import closing
from pathlib import Path
import server

DEFAULT=Path('/data/pallet.db')
def status(db):
    if not db.exists():return 10,'Database belum ada. Impor database lama atau buat admin baru secara eksplisit.'
    try:counts=server.check_database(db)
    except Exception as e:return 11,'Database tidak valid: '+str(e)
    if not counts['users']:return 12,'Database terdeteksi tetapi belum ada akun. Buat admin melalui CLI.'
    return 0,f"DATABASE OK | Akun: {counts['users']} | Transaksi: {counts['tx']}"
def prepare_volume(db):
    if os.geteuid()!=0:raise RuntimeError('Persiapan izin volume harus melalui container user 0.')
    if db!=DEFAULT:raise RuntimeError('Persiapan khusus volume /data/pallet.db.')
    db.parent.mkdir(parents=True,exist_ok=True)
    os.chown(db.parent,10001,10001)
    os.chmod(db.parent,0o750)
    for suffix in ('','-wal','-shm'):
        p=Path(str(db)+suffix)
        if p.is_file():
            os.chown(p,10001,10001)
            os.chmod(p,0o640)
    print('Volume siap untuk user aplikasi non-root.')
def bootstrap(db,password,full_name):
    if not isinstance(password,str) or not 10<=len(password)<=128:raise RuntimeError('Password minimal 10 dan maksimal 128 karakter.')
    code,msg=status(db)
    if code not in (10,12):raise RuntimeError('Tidak mengubah database: '+msg)
    server.DB=db
    server.init()
    with server.db() as c:
        c.execute('BEGIN IMMEDIATE')
        if c.execute('SELECT 1 FROM users LIMIT 1').fetchone():raise RuntimeError('Akun sudah ada, tidak ditimpa.')
        c.execute('INSERT INTO users VALUES(?,?,?)',('admin',server.password_hash(password),'admin'))
        if server.txt(full_name):server.set_full_name(c,'admin',server.txt(full_name))
        c.execute('INSERT INTO audit VALUES(?,?,?)',(server.now(),'admin','setup administrator via Docker CLI'))
    print('Admin dibuat. Login dengan username admin dan password yang baru Anda masukkan.')
def backup(db,dest):
    code,msg=status(db)
    if code!=0:raise RuntimeError(msg)
    if dest.exists():raise RuntimeError('File backup tujuan sudah ada.')
    dest.parent.mkdir(parents=True,exist_ok=True)
    fd,temp=tempfile.mkstemp(prefix='.pallet-backup-',dir=str(dest.parent));os.close(fd)
    tmp=Path(temp)
    try:
        with closing(sqlite3.connect(db.as_uri()+'?mode=ro',uri=True,timeout=15)) as src,closing(sqlite3.connect(str(tmp))) as dst:
            src.backup(dst,pages=128,sleep=.1);dst.commit();dst.execute('PRAGMA journal_mode=DELETE')
        counts=server.check_database(tmp)
        os.link(tmp,dest) # atomic no-overwrite on Linux volume/container FS
        print(f"BACKUP OK: {dest} | Akun: {counts['users']} | Transaksi: {counts['tx']}")
    finally:tmp.unlink(missing_ok=True)
def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--db',type=Path,default=DEFAULT)
    parser.add_argument('action',choices=['prepare-volume','status','import','bootstrap','backup','start'])
    parser.add_argument('path',nargs='?',type=Path)
    args=parser.parse_args();db=args.db.resolve()
    try:
        if args.action=='prepare-volume':prepare_volume(db);return 0
        if args.action=='status':
            code,msg=status(db);print(msg);return code
        if args.action=='import':
            if not args.path:raise RuntimeError('Tentukan path snapshot database lama.')
            server.DB=db;server.import_old(str(args.path));return 0
        if args.action=='bootstrap':
            code,msg=status(db)
            if code not in (10,12):raise RuntimeError('Tidak mengubah database: '+msg)
            print('Pembuatan administrator baru. Jangan gunakan jika seharusnya mengimpor database lama.')
            if input('Ketik BUAT ADMIN untuk konfirmasi: ').strip()!='BUAT ADMIN':raise RuntimeError('Dibatalkan.')
            name=input('Nama lengkap administrator: ').strip()
            pwd=getpass.getpass('Password admin (min. 10 karakter): ')
            if pwd!=getpass.getpass('Ulangi password: '):raise RuntimeError('Password tidak sama.')
            bootstrap(db,pwd,name);return 0
        if args.action=='backup':
            if not args.path:raise RuntimeError('Tentukan file tujuan backup.')
            backup(db,args.path.resolve());return 0
        if args.action=='start':
            code,msg=status(db);print(msg,flush=True)
            if code:return code
            ready,msg=server.ocr.availability();print(msg,flush=True)
            if not ready:raise RuntimeError('Mesin OCR image tidak siap. Build ulang Docker image.')
            os.environ['SBI_DOCKER']='1'
            os.execv(sys.executable,[sys.executable,str(Path(server.__file__).resolve()),'--db',str(db),'--port','8082','--strict-port','--no-browser'])
    except (RuntimeError,ValueError,OSError,sqlite3.Error) as e:print('ERROR:',e,flush=True);return 1
    return 1
if __name__=='__main__':sys.exit(main())
