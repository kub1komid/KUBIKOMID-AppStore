# CCTV Monitoring Professional — CasaOS 2.3.5

Distribusi source resmi di KUBIKOMID-AppStore, baseline CasaOS V2.3.5 Storage Recovery.
Tidak menyertakan source desktop Windows lama, database, rekaman, .env, API token, atau password produksi.

Target image: `docker.io/kubikomid/cctv-monitor:2.3.5` (amd64, arm64).
Image hanya dapat dipakai setelah workflow publish berhasil; tidak ada klaim bahwa tag telah terbit.

## Instalasi baru (CasaOS / Linux)

Pastikan Docker Compose v2, openssl dan path HDD/NAS sebenarnya tersedia. Dari direktori ini:

```bash
sudo bash install.sh
```

Installer membuat folder data, password acak, .env mode 600 serta marker volume yang diminta.
Untuk storage eksternal pilih mount terpisah; installer akan menolak mount yang belum tersedia.
Buka http://IP-CASAOS:8092 pada LAN tepercaya. Ambil password awal dari .env secara lokal;
ganti password pada menu akun. Jangan kirim password atau file .env.
Untuk build dari source (tanpa Docker Hub CCTV), gunakan `sudo bash install.sh --build-local`;
kelola instance tersebut dengan `docker compose -f compose.local.yaml`.

## Upgrade container lama (jangan instal ulang)

1. Cek mount host aktual: `docker inspect cctv-monitor --format '{{range .Mounts}}{{println .Source "->" .Destination}}{{end}}'`.
2. Di direktori deployment lama, backup .env, Compose custom, dan **seluruh data SQLite saat container berhenti**. Backup rekaman penting terpisah.
3. Gunakan file Compose lama yang benar-benar mengelola container (CasaOS UI atau Compose CLI). **Pertahankan** bind /data dan /recordings, UID/GID, network mode dan konfigurasi. Hanya ganti service image menjadi `docker.io/kubikomid/cctv-monitor:2.3.5` dan hapus kunci build jika ada. Bila menggunakan source registry Compose baru, cocokkan dahulu path .env dengan mount aktual container; gunakan panduan upgrade. Jangan menjalankan installer baru pada instalasi lama dari folder lain.
4. Setelah image publik terverifikasi, jalankan `docker compose pull` lalu `docker compose up -d --no-build --force-recreate` dari project yang sama; gunakan CasaOS Settings jika project dikelola UI. Live dan rekaman berhenti sesaat.
5. Cek login lama, kamera, jadwal, Storage Ready, rekaman/playback dan watchdog. Jangan menggunakan `down -v`, reset database, atau mengubah /recordings. Rollback dengan image/Compose sebelumnya dan backup database bila diperlukan.

## Dokumentasi

- [Panduan pengguna](docs/USER_GUIDE_ID.md)
- [Upgrade serta mitigasi HDD/Errno 107](docs/UPGRADE_ID.md)
- [Hasil uji baseline (historis)](docs/BASELINE_TEST_RESULTS.txt)

CasaOS memerlukan password awal dan volume rekaman yang benar, sehingga distribusi ini **bukan** instalasi katalog satu klik. Setelah install terminal, tambahkan container sebagai aplikasi eksternal bila CasaOS mendukung. Template Compose registry berada di sini dan Apps/CCTV-Monitor.

## Pengembangan
`server/` API, storage, accounts, ONVIF dan frontend statis; `host/` watchdog host opsional; `tests/` regresi; `docs/` dokumentasi. Image hanya menyalin server/ dan requirements. Jangan expose HTTP ke internet; gunakan VPN/HTTPS.
`bash tests/run_native.sh` menjalankan unit/regresi Python dan Node setelah memasang requirements-docker.txt, httpx, FFmpeg dan Node.
