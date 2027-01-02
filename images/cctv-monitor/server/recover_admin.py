"""Run only from the CasaOS host console: docker compose exec cctv-monitor python recover_admin.py."""
from getpass import getpass
import accounts

if __name__=="__main__":
    try:
        username=input("Username Administrator aktif: ")
        password=getpass("Password baru (12–128 karakter): ")
        if getpass("Konfirmasi password: ")!=password:
            raise accounts.AccountError("Konfirmasi password tidak sama.")
        accounts.recover_admin(username,password)
        print("Password Administrator diperbarui. Login kembali.")
    except (accounts.AccountError, EOFError, KeyboardInterrupt) as e:
        print("Gagal:",e)
        raise SystemExit(1)
