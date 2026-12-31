"""Launch isolated Store edition as non-root with a persistent, one-time setup code."""
import argparse
import fcntl
import os
import sys
from pathlib import Path
import docker_manage
import server
import store_setup

def main():
    p=argparse.ArgumentParser()
    p.add_argument('--db', type=Path, default=Path('/data/pallet.db'))
    p.add_argument('--port', type=int, default=8082)
    args=p.parse_args()
    db=args.db.resolve()
    os.umask(0o077)
    os.environ.update(SBI_DOCKER='1', SBI_STORE='1')
    try:
        db.parent.mkdir(parents=True, exist_ok=True)
        fd=os.open(db.parent/'.store.lock', os.O_CREAT|os.O_RDWR|getattr(os,'O_NOFOLLOW',0), 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX|fcntl.LOCK_NB)
            code,msg=docker_manage.status(db)
            if code not in (0,10,12):
                raise RuntimeError(msg)
            if code==10:
                server.DB=db
                server.init()
            if code in (10,12):
                store_setup.ensure_code(db)
                print('SETUP ADMIN diperlukan. Ambil kode secara privat dari terminal CasaOS:',flush=True)
                print('sudo docker exec kubikomid-sbi-pallet cat /data/.setup-code',flush=True)
            else:
                store_setup.consume(db)
                print(msg,flush=True)
            ready,msg=server.ocr.availability()
            if not ready:
                raise RuntimeError(msg)
            sys.argv=[str(Path(server.__file__)), '--db',str(db),'--port',str(args.port),'--strict-port','--no-browser']
            return server.main()
        finally:
            os.close(fd)
    except (OSError,RuntimeError,ValueError) as e:
        print('START DIBATALKAN (database tidak dihapus):',str(e),flush=True)
        return 1

if __name__=='__main__':
    sys.exit(main())
