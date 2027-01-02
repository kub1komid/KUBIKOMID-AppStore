# KUBIKOMID App Store V1.0.2

Private-maintained, publicly distributed CasaOS **legacy ZIP app catalogue**.
V1.0.2 memuat SBI Pallet Management V3.6.4 Store Edition (image 3.6.4-store.1, tidak diubah) dan CCTV Monitoring Professional (image 2.3.5-store.1). Rilis lama tetap tersedia.
App Store ini bukan katalog resmi CasaOS. Katalog ZIP diterbitkan melalui GitHub Actions setelah verifikasi image Docker Hub.

## Isi
- Apps/SBI-Pallet dan Apps/CCTV-Monitor — template Compose CasaOS dan ikon.
- images/sbi-pallet dan images/cctv-monitor — kode produk dan Dockerfile terpisah.
- scripts — generator katalog, uji regresi, pengujian container di runner CI.
- tests — pengujian native dan katalog.
- .github/workflows/appstore.yml — validasi, build amd64/arm64, publish Docker Hub, release ZIP.

Paket ini adalah **source repository**, bukan file ZIP App Store yang diimpor.
File katalog yang benar dihasilkan oleh workflow sebagai **KUBIKOMID-AppStore.zip**.

## A. Publikasikan (sekali untuk V1.0)
**Penting:** sebelum membuat repositori/image publik, pastikan Anda berwenang
mempublikasikan kode dan aset SBI, termasuk logo. Paket ini tidak menyertakan
database, foto transaksi, password produksi maupun token WhatsApp.
Jangan upload file .env atau backup; cek isi commit sebelum push.

1. Buat akun di https://hub.docker.com/signup. Pilih username Docker Hub yang tersedia;
   boleh berbeda dengan username GitHub.
2. Di Docker Hub, Create repository bernama **sbi-pallet-management**, Visibility **Public**.
   Buat Personal Access Token dengan izin Read & Write untuk push. Jangan kirim token
   melalui chat atau commit ke repositori.
3. GitHub: https://github.com/new, pemilik **kub1komid**, nama **KUBIKOMID-AppStore**,
   Public hanya setelah otorisasi publikasi dipastikan, tanpa inisialisasi README.
4. Ekstrak paket sumber. Masuk ke folder **KUBIKOMID-AppStore-V1.0** lalu upload seluruh
   isinya, termasuk folder tersembunyi .github. Contoh melalui Git di komputer:

   ```bash
   git init -b main
   git add .
   git status
   git commit -m "KUBIKOMID App Store V1.0"
   git remote add origin https://github.com/kub1komid/KUBIKOMID-AppStore.git
   git push -u origin main
   ```

   Login ke GitHub pada prompt resmi. Jika repo sudah berisi commit, jangan force push;
   gunakan clone repo lalu salin folder sumber dengan hati-hati.
5. Buka repo GitHub > Settings > Secrets and variables > Actions.
   - Settings > Environments > **DOCKERHUB_USERNAME**: Environment secret **DOCKERHUB_TOKEN** = Personal Access Token (Read & Write).
   - Workflow menggunakan username publik **kubikomid** dan environment ini. Repository Docker Hub harus Public; nilai token tidak pernah dimasukkan ke kode.
6. Menu Actions > **KUBIKOMID App Store**. Push pertama hanya melakukan validasi.
   Setelah sukses, pilih Run workflow pada branch main.
   Workflow memvalidasi lagi, melakukan smoke test Docker nyata, build dua arsitektur,
   push image, logout, periksa manifest image publik, lalu publish GitHub Release v1.0.2. Workflow baru hanya membangun/mempush image CCTV Store; tag SBI yang ada tidak ditimpa.
   Jika build atau verifikasi gagal, file katalog tidak dipublikasikan oleh workflow.
7. Setelah workflow hijau, cek GitHub Releases v1.0.2 dan image Docker Hub tersedia.
   URL berikut baru valid sesudah rilis:

   **https://github.com/kub1komid/KUBIKOMID-AppStore/releases/latest/download/KUBIKOMID-AppStore.zip**

   Repo ini hanya ditujukan untuk format legacy-v1 ZIP CasaOS. Bukan endpoint
   protocol v2 ZimaOS. Untuk menambah rilis selanjutnya, perbarui STORE_TAG,
   STORE_VERSION, IMAGE_TAG, tag Compose dan Dockerfile, serta validasi ulang.
   Jangan memaksa mengganti tag release yang sudah dipublikasikan.

## B. Tambahkan App Store ke CasaOS
1. Buka dashboard CasaOS > App Store.
2. Pilih More Apps / Add Source / tambah sumber (label tergantung versi CasaOS).
3. Tempel URL **KUBIKOMID-AppStore.zip** di atas, bukan URL ZIP kode sumber.
4. Pilih SBI Pallet Management (8182) atau CCTV Monitoring Professional (8093) > Install. Baca instruksi setup masing-masing, pastikan port tersedia.
   Alternatif CLI untuk versi CasaOS yang mendukungnya:

   ```bash
   sudo casaos-cli app-management register app-store https://github.com/kub1komid/KUBIKOMID-AppStore/releases/latest/download/KUBIKOMID-AppStore.zip
   ```

   Jika penambahan sumber tidak berhasil, gunakan file docker-compose.yml dari
   halaman Release pada Custom Install > Import; jangan gunakan template yang
   belum dirender dari folder Apps.
5. Buka aplikasi dari dashboard, atau http://IP-CASAOS:8182 (SBI) / http://IP-CASAOS:8093 (CCTV).

## C. Setup Admin pertama SBI Pallet (aman)
Tidak ada password bawaan dan tidak boleh ada akun admin yang bisa dibuat tanpa kode.
Ambil kode sekali pakai di terminal server CasaOS (hanya pemilik/admin server):

```bash
sudo docker exec kubikomid-sbi-pallet cat /data/.setup-code
```

Tempel kode pada form setup pertama, isi nama Admin dan buat password kuat (minimal
10 karakter). Kode dihapus setelah akun terbuat, dan pembuatan admin pertama ditolak
selamanya jika sudah ada akun. Jangan membagikan kode. Jika form belum tampil,
cek `sudo docker logs --tail 40 kubikomid-sbi-pallet`. Kode tidak ditulis ke log.
Jangan mengekspos port HTTP ke internet; gunakan jaringan tepercaya/VPN. Paket
publik ≠ database atau server Anda harus dapat diakses publik.

## D. Tidak mengganggu instalasi lama
| Komponen | V3.6.3 lama | Store Edition |
|---|---|---|
| Container | sbi-pallet-casaos | kubikomid-sbi-pallet |
| Port default | 8082 | 8182 |
| Volume | sbi_pallet_casaos_data | kubikomid_sbi_pallet_store_data |

Edisi Store adalah **instalasi baru dengan database kosong**. Data V3.6.3 lama tidak
diimpor otomatis, tidak diubah dan tidak dihapus. Mulai V3.6.4, Admin dapat memulihkan backup SQLite yang kompatibel melalui web. Jika port 8182 sudah dipakai,
ubah port host sebelum install jika UI CasaOS memungkinkan. Jangan memetakan
kedua server ke volume lama yang sama. Untuk migrasi, unduh backup SQLite dari aplikasi lama lalu ikuti bagian F. Jangan gunakan down -v, docker
volume rm, atau prune untuk memperbaiki masalah.

Data aplikasi tersimpan pada volume bernama `kubikomid_sbi_pallet_store_data`.
Inisialisasi Docker menggunakan user non-root 10001. Jangan ganti storage ke bind
mount lama. Jika startup gagal dengan izin tulis, periksa volume yang dipasang;
jangan mengubah izin file database lama. Kode setup juga ada dalam volume dan
hilang setelah akun dibuat. Backup dari menu admin tersedia sebagaimana V3.6.3.
Untuk WhatsApp resmi, isi variabel SBI_WA_* pada Settings container CasaOS dengan
kredensial resmi Meta. Default kosong, sehingga pengiriman langsung tidak aktif.

## E. Pengembangan
Pengujian native:
```bash
python -m pip install -r images/sbi-pallet/requirements.txt PyYAML==6.0.3
python scripts/test_all.py
```
Tesseract perlu terpasang pada host untuk beberapa tes. Paket catalog lokal uji:
```bash
python scripts/build_store.py --dockerhub-user NAMA_USER_DOCKER_HUB --repo kub1komid/KUBIKOMID-AppStore --ref v1.0.2
```
Ganti placeholder dengan username huruf kecil yang valid. File dist hasil lokal
belum berfungsi melalui CasaOS sampai image dan aset publik tersedia. Test Docker
nyata di GitHub Actions (bukan pada volume produksi).

## F. Upload & Restore database (V3.6.4)
1. Login sebagai Admin di Store Edition, buka Laporan > Backup & restore database > Upload backup / Restore.
2. Pilih snapshot SQLite (.db, maksimal 256 MB) dari menu backup SBI Pallet, bukan file aktif yang masih bergantung pada WAL. Pratinjau memeriksa integritas dan skema, lalu membandingkan jumlah akun, pinjaman, bukti pengembalian, outstanding, arsip dengan database aktif.
3. Pastikan file benar; ketik PULIHKAN, masukkan password Admin saat ini dan username/password Admin dalam backup. Restore mengganti seluruh database, tidak menggabungkan data.
4. Sistem menunggu transaksi aktif selesai, menolak permintaan baru sementara, menyimpan snapshot database aktif dalam folder /data/backups, lalu memulihkan ke database yang sama dengan API SQLite. Pengguna wajib login ulang. Reminder dan auto approval WhatsApp dinonaktifkan; review sebelum mengaktifkannya kembali.
5. Backup pengaman dapat diunduh dari Laporan > Backup terjadwal; file bernama pallet-manual-*.db. Backup sumber tetap utuh. Gunakan hanya jaringan internal yang tepercaya; database berisi data personal dan hash password.

Update dari 3.6.3-store.1: jalankan update aplikasi dari CasaOS jika tersedia. Pastikan volume tetap kubikomid_sbi_pallet_store_data dan port tetap 8182. Jangan uninstall dengan penghapusan data. Jika menggunakan Compose, ubah hanya tag image menjadi 3.6.4-store.1 dan gunakan `docker compose pull` serta `docker compose up -d` pada proyek yang sama; backup dahulu. Environment WhatsApp yang lama harus dipertahankan.


## G. CCTV Monitoring Professional — Store Edition

- [`images/cctv-monitor`](images/cctv-monitor/README.md): source Linux, panduan installer/upgrade, watchdog storage, Dockerfile dan tes.
- [`Apps/CCTV-Monitor`](Apps/CCTV-Monitor/README.md): template katalog Store dan template manual lama.
- Workflow **CCTV Monitor - CI and Docker Hub**: uji regresi dan container terlebih dahulu, lalu (Run workflow di main dengan secret yang sama) rilis `docker.io/kubikomid/cctv-monitor:2.3.5` amd64/arm64 dan ZIP source `cctv-v2.3.5`. Buat repository Docker Hub `cctv-monitor` Public sebelum publish. Rilis manual 2.3.5 tetap tersedia dan tidak ditimpa. Untuk katalog, jalankan workflow KUBIKOMID App Store (2.3.5-store.1). Jangan sertakan data atau password produksi.



### Instalasi langsung CCTV dari App Store

Setelah rilis V1.0.2 hijau, gunakan URL terbaru katalog ZIP dari bagian B. Jika sumber lama masih tampil, refresh sumber atau hapus **hanya sumber App Store** lalu tambahkan lagi; jangan uninstall aplikasi yang aktif.

| | CCTV 2.3.5 manual lama | CCTV Store 2.3.5-store.1 |
|---|---|---|
| Container | cctv-monitor | kubikomid-cctv-monitor |
| Port | 8092 | 8093 |
| Database | bind /data lama | kubikomid_cctv_monitor_store_data |
| Recording | bind /recordings lama | /DATA/Media/CCTV-Store awal (belum terverifikasi) |

**Store adalah instalasi baru dengan database kosong terpisah**, bukan upgrade otomatis CCTV lama. Jangan pindahkan atau hapus volume lama. Pilih CCTV Monitoring Professional lalu Install. Buka Web UI di 8093; halaman setup meminta kode sekali pakai. Ambil dari terminal host CasaOS:

```bash
sudo docker exec kubikomid-cctv-monitor cat /data/.setup-code
```

Masukkan kode, buat password sendiri min 12 karakter, login dengan username **admin**. Kode unik tidak ditulis ke log, hanya file 0600 di volume, tidak dapat dipakai untuk login biasa atau digunakan kembali setelah setup. Jika code hilang, gunakan recovery console `sudo docker exec -it kubikomid-cctv-monitor python /app/recover_admin.py` lalu isi username admin dan password baru pada prompt; jangan hapus volume.

Storage default tidak membuat marker atau mengaktifkan rekaman. Di CasaOS Settings container, ubah host mapping /recordings ke HDD/NAS terverifikasi, terpisah dari folder yang sedang dipakai CCTV lama. Pastikan UID/GID 1000 memiliki hak tulis yang tepat. Untuk subfolder HDD yang sudah diverifikasi gunakan panduan `prepare_storage.sh` di source. Cek menu Storage, status Ready dan Test storage sebelum memulai recording. Jangan format HDD atau hapus data. Host watchdog opsional terpisah dapat dipasang lewat `install_storage_watchdog.sh /path/HDD --store` (mount lokal penuh terverifikasi), tidak dipasang otomatis dari container. Lihat panduan source. Jangan ekspos HTTP ke internet.
