# CCTV Monitoring Professional V2.3.5 — CasaOS Docker Edition

Edisi server Linux + web dashboard berdasarkan source Windows V2.2.23 Professional Storage UI. Source Windows tetap tersedia pada arsip baseline V2.3.5 asli; tidak disertakan pada source Docker ini. Versi Docker tidak menjalankan EXE Windows atau Tkinter; dashboard dibuka melalui Chrome/Edge/Firefox pada komputer atau HP di LAN.

## 1. Instalasi melalui CasaOS

Persyaratan: CasaOS pada Linux amd64 atau arm64, Docker Engine dan Docker Compose v2, akses terminal/SSH dan internet untuk menarik image Docker Hub (atau build lokal). Gunakan storage terpisah untuk rekaman.

1. Extract ZIP di server CasaOS, misalnya `/DATA/AppData/cctv-monitor-build/`.
2. Masuk ke folder hasil extract yang memuat `Dockerfile`, `compose.yaml`, `install.sh`.
3. Jalankan:

```bash
sudo bash install.sh
```

4. Pilih folder database, lalu folder HDD/NAS. Default:
   - Data/config: `/DATA/AppData/cctv-monitor/data`
   - Rekaman: `/DATA/Media/CCTV`
   - Jika memakai HDD/NAS terpisah, mount dahulu tepat pada path rekaman. Jawab `y` ketika diminta. Script berhenti bila mount tidak tersedia.
5. Tunggu penarikan image dan startup selesai.
6. Buka `http://IP-CASAOS:8092`, misalnya `http://192.168.1.100:8092` (ganti IP contoh dengan IP server sendiri).
7. Login sebagai `admin` untuk konfigurasi, atau `viewer` untuk monitoring/playback. Password acak ditulis ke `.env` (mode 600). Lihat pada terminal server:

```bash
sudo grep '^CCTV_ADMIN_PASSWORD=' .env
sudo grep '^CCTV_VIEWER_PASSWORD=' .env
sudo docker compose ps
```

**V2.3.1 mengubah login menjadi formulir web dan sesi server-side.** Password dari `.env` dipakai hanya pada startup pertama untuk memigrasikan akun admin/viewer ke `users.sqlite3` pada volume data. Setelah migrasi, ganti password melalui menu akun, bukan dengan mengubah `.env`. Akun dan password baru tidak direset setelah restart. Dashboard **Users** tersedia untuk admin: Add User, Edit Role/Status, Reset Password pengguna lain dan Delete. Semua user bisa mengganti password sendiri dengan password sebelumnya. Password pengguna di-hash PBKDF2-HMAC-SHA256 dengan salt acak unik dan 600.000 iterasi; kredensial kamera pada database lama tetap disimpan sebagaimana baseline, yaitu plaintext.

Gunakan hanya pada LAN tepercaya jika masih menggunakan HTTP. Jangan port-forward dari internet. Untuk akses di luar LAN gunakan VPN dan HTTPS reverse proxy yang dikonfigurasi dengan benar. Role Viewer dapat melihat live, snapshot, playback, download, status penyimpanan dan mengganti password sendiri, tidak dapat mengatur kamera, PTZ, recording, storage atau akun lain. API versi lama yang menggunakan Basic Auth harus beralih ke login sesi baru. Lihat `docs/UPGRADE_ID.md` untuk upgrade instalasi yang sudah ada, penanganan password awal di `.env`, dan pemulihan Administrator via console.

### CasaOS App dashboard

Compose mengandung metadata `x-casaos`. Setelah container berjalan, jika versi CasaOS mendukung, gunakan fitur **Import from Docker / External App** untuk menampilkan container yang sudah ada sebagai aplikasi. Jika tidak muncul, gunakan URL langsung atau buat shortcut ke URL di dashboard CasaOS. Instalasi terminal adalah jalur yang disediakan; image registry digunakan setelah rilis Docker Hub berhasil. Instalasi satu klik belum disediakan; siapkan data, password dan mount melalui installer.

Dokumentasi rujukan: https://wiki.casaos.io/en/apps dan https://docs.docker.com/compose/how-tos/networking/.

**Port:** 8092 harus tersedia. Jika bentrok, ubah port di Dockerfile (CMD + EXPOSE), compose healthcheck, `x-casaos.port_map` dan URL. Host networking digunakan untuk ONVIF multicast pada LAN Linux, sehingga tidak ada `ports:` mapping. Jangan jalankan dua instance pada port sama. Container berjalan non-root, tanpa Linux capabilities tambahan, dan tanpa privileged mode.

## 2. Mengelola container

```bash
sudo docker compose ps
sudo docker compose logs --tail 100 cctv-monitor
sudo docker compose stop
sudo docker compose up -d
sudo docker compose down
```

Restart policy `unless-stopped` membuat aplikasi kembali berjalan setelah Docker/host restart, selama tidak dihentikan manual. Jadwal dan status rekaman manual V2.3.5 dipertahankan; rekaman dilanjutkan ketika storage siap. Data SQLite dan video tetap di host bind mounts. Jangan hapus folder host. Untuk upgrade, backup dahulu, gunakan source baru, pertahankan `.env` dan path host, kemudian `sudo docker compose pull && sudo docker compose up -d --no-build`.

## 3. Memindahkan database Windows lama (opsional)

**Jangan menyalin database yang aktif ditulis. Jangan menjalankan aplikasi Windows dan Docker pada database yang sama.**

1. Tutup aplikasi Windows, hentikan recording, backup seluruh folder `%USERPROFILE%\.cctv_monitor` beserta video. Simpan backup asli dan jangan ubah.
2. Setelah melakukan instalasi awal di server, hentikan container: `sudo docker compose stop`.
3. Backup pula folder data server jika telah berisi data. Salin isi folder Windows (termasuk `enterprise.sqlite3`, `recordings.sqlite3`, `storage_settings.json`, `cameras.json` bila ada) ke folder data server. Proses bukan merge database. Jangan timpa konfigurasi server yang masih dibutuhkan.
4. Salin file rekaman lama ke lokasi host storage yang dipetakan sebagai `/recordings` di container, dengan struktur direktori yang sama di bawah prefix asal. Kamera ID, urutan, username, password, ONVIF dan extra config tetap digunakan.
5. Peta ulang path Windows **pada salinan** database. Contoh jika dahulu footage ada di `D:\CCTV\...` dan sekarang isinya ada di `/DATA/Media/CCTV/...`:

```bash
sudo python3 server/migrate_paths.py --data /DATA/AppData/cctv-monitor/data --old 'D:\CCTV' --new /recordings
```

Periksa jumlah path yang berubah, lalu terapkan:

```bash
sudo python3 server/migrate_paths.py --data /DATA/AppData/cctv-monitor/data --old 'D:\CCTV' --new /recordings --apply
```

Ulangi untuk setiap disk/UNC prefix lama (contoh `'\\NAS\share\CCTV'` ke `/recordings/nas-lama`). Script membuat backup SQLite/pengaturan sebelum menulis. Folder schedule dan lokasi indeks ikut dipetakan; rekaman asli tidak diubah. Path yang tidak terpetakan tetap tersimpan dan akan tampil sebagai missing jika tidak tersedia. Jika `storage_settings.json` mempunyai folder kosong atau path Windows yang belum dipetakan, ubah ke `/recordings` di dashboard sebelum recording. Cleanup dinonaktifkan oleh script migrasi agar lokasi baru diperiksa sebelum overwrite diaktifkan kembali.

6. Pastikan file DB dapat ditulis UID/GID yang didefinisikan di `.env`, contoh jika keduanya 1000:
```bash
sudo chown -R 1000:1000 /DATA/AppData/cctv-monitor/data
sudo chmod 700 /DATA/AppData/cctv-monitor/data
sudo docker compose up -d
```
Untuk database dan recording folder nondefault gunakan path sebenarnya. Jika memakai NAS, UID/GID dan izin mount harus sesuai dengan user container. Periksa jumlah kamera, Test Connection, lokasi recording, playback file lama, dan jadwal.

## 4. Storage LAN / HDD

- Mount SMB/CIFS atau NFS pada Linux host CasaOS, dengan hak akses read/write untuk `CCTV_UID` dan `CCTV_GID`. Gunakan pengelola mount CasaOS atau fstab dengan file kredensial mode 600; jangan simpan password NAS di repo atau command history.
- Stop container sebelum mengganti mount. Set `CCTV_RECORD_DIR` di `.env` ke mount point host; folder dalam web UI selalu `/recordings` atau subfoldernya.
- V2.3.4: HDD eksternal yang dipetakan dari **root volume terpisah** ke `/recordings` terdeteksi otomatis melalui mountinfo Linux, tanpa file marker. Filesystem dan device yang dikenali ditampilkan di Storage Management.
- Untuk bind folder lokal lama atau subfolder HDD/NAS, marker `.cctv-volume` tetap merupakan opt-in yang diperlukan. Gunakan `sudo bash prepare_storage.sh /path/ke/HDD/subfolder` hanya setelah volume ter-mount. Script menolak root filesystem host dan folder mount yang belum aktif. Jangan membuat marker pada fallback directory.
- Aplikasi memeriksa mount yang sebenarnya, status read-only, kapasitas, dan uji tulis/baca/hapus file sementara. Jika kapasitas tidak dapat diverifikasi tampil “—”, bukan 0 GB palsu. Permission ditolak: atur ownership/opsi mount sesuai UID/GID yang berjalan dalam container, bukan chmod 777 seluruh HDD. 
- Setelah mount ulang cek read/write di host, lalu `sudo docker compose up -d --force-recreate`. Bind mount container tidak otomatis mengikuti seluruh perubahan mount host; recreate diperlukan. Guard mount dan pemeriksaan device/mount ID saat recording/cleanup mengurangi risiko fallback; bukan jaminan mendeteksi semua kegagalan HDD/NAS (mis. I/O yang menggantung).
- Storage Management > Test storage, Save policy. Default penghapusan otomatis OFF pada instalasi baru. Setelah dikonfirmasi, aktifkan `Hapus otomatis`, ambang 80%, target 75%. Hanya MP4 selesai, sesuai pola nama baseline, yang terindeks dan berada di volume rekaman dapat dihapus otomatis. Penghapusan permanen; backup footage penting. File lain, video yang tidak terindeks dan file invalid tidak ikut dihapus.
- Storage Management menampilkan kapasitas total, penggunaan, free, jumlah segmen, estimasi retensi. Jika satu mount berisi disk lain, angka dan cleanup berpatokan pada mount utama saja; gunakan satu filesystem untuk folder rekaman.
- H.265 210 kbps (default baseline) menghasilkan estimasi 88,2 hari untuk 16 kamera 24/7 pada HDD 4 TB dengan ambang 80%, jika disk kosong dan bitrate benar-benar stabil; overhead, varian bitrate, dan file lainnya mengurangi retensi. **Kualitas tidak dijamin tanpa penurunan pada bitrate rendah**. Mode Stream Copy menyalin video tanpa re-encode, ukuran mengikuti bitrate input. Audio tidak direkam pada edisi ini.

## 5. Pengoperasian

### V2.3.4 — External HDD Auto Detection
- Untuk CasaOS UI, ubah Host pada volume recording ke mount HDD sebenarnya, misalnya `/media/devmon/DTCCTV`, dan biarkan Container `/recordings`. Volume data `/data` tidak diubah.
- Save di CasaOS lalu buka Storage > Refresh > Test storage. Jika HDD belum mount, read-only, atau UID/GID tidak cocok, pesan diagnostik ditampilkan dan recording tidak dimulai.
- Jika melakukan build/upgrade via terminal, jalankan `bash configure_recording_volume.sh /media/devmon/DTCCTV` setelah ekstrak dan sebelum Compose up. Script memvalidasi mount eksternal, mempertahankan lokasi /data aktual dari container lama dan membuat backup .env, supaya pemetaan baru tidak dikembalikan ke path lama.
- Pengaturan, akun, jadwal, dan indeks lama tetap dipertahankan. File fisik tidak otomatis dipindah; saat volume lama tidak terpasang, file lama tidak bisa dimainkan. File baru direkam ke volume baru. Jadwal enabled dicoba kembali setelah volume siap.
- Guard tidak menerima otomatis bind folder kosong pada disk sistem tanpa marker. Root volume external yang berbeda dari filesystem /data dan root container diterima; beberapa filesystem/subvolume memerlukan marker terverifikasi. Recreate container setelah disk dicabut/dipasang kembali.

### V2.3.3 — Mobile Responsive
- Android/iPhone/tablet melalui browser: menu Live View, Playback, Devices, Storage dan Users berada di navigasi bawah (sesuai role); toolbar Tools ringkas di atas dan tertutup secara default saat mobile.
- Layout kamera menyesuaikan lebar dan orientasi: HP portrait 1 kolom pada 1/2 View dan 2 kolom pada layout lebih besar; tablet portrait hingga 3 kolom; landscape pendek hingga 4 kolom. Geser ke bawah pada wall untuk melihat kamera lain. Pilihan 2 dan 6 View ditambahkan. Desktop memakai grid dan menu atas sebelumnya.
- Ketuk ikon perbesar di tile untuk fokus satu kamera, lalu Grid untuk kembali. Fullscreen native bila didukung, mode layar luas dalam halaman sebagai fallback. Preview tetap mempertahankan proporsi video.
- Menu tiga titik pada HP portrait tampil sebagai panel bawah dengan Edit Camera di bagian awal, dan tombol close. Landscape memakai overlay yang mengikuti viewport. Kontrol sentuh, formulir, timeline playback, tampilan Devices, Users dan Storage ditata ulang untuk layar kecil.
- Browser HP mengambil frame kamera yang terlihat di wall, dengan sedikit prefetch di tepi. Polling frame berhenti ketika tab tidak terlihat; proses recording di server tidak ikut berhenti. Batas live server tetap mengikuti MAX_LIVE; gunakan layout yang lebih kecil dan paging bila mencapai limit. Drag-and-drop urutan tetap tersedia pada perangkat dengan mouse; tidak disediakan gesture reorder khusus touch.
- Backend, .env, lokasi volume, database, pengguna, dan recording policy tetap sama dengan V2.3.2.

### V2.3.2 — Compact Live View & Camera Menu Fix (baseline desktop)
- Toolbar Live View sekarang ada pada header yang sama dengan navigasi. Tidak ada lagi baris judul Live View terpisah. ONVIF Scan, Add Camera, Reconnect, pemilihan layout dan paging tetap tersedia. Tombol menu (☰) menyembunyikan/menampilkan aksi admin tanpa menyembunyikan layout/paging. Pada layar kecil, teks aksi diubah menjadi ikon dan header dapat membungkus agar tetap terbaca.
- Jumlah kamera dan status online/recording dipindah ke footer. Wall menggunakan seluruh tinggi area antara header dan footer, dengan scroll internal hanya bila diperlukan.
- Menu tiga titik menggunakan overlay viewport, bukan bagian tile yang terpotong. Edit Camera ditempatkan pertama untuk Administrator. Posisi menu dapat beralih ke atas atau bergeser agar seluruh aksi berada dalam viewport; bila tinggi layar sangat kecil, menu dapat di-scroll. Viewer tetap tidak bisa mengedit kamera. Semua aksi lama tetap ada.
- Navigasi menu mendukung Arrow Up/Down, Home/End dan Escape; menu juga ditutup saat berpindah layout/halaman, kamera dirender ulang, atau klik di luar menu.
- Tidak ada perubahan struktur database, lokasi bind mount, recording, ONVIF, PTZ atau pengelolaan akun dari V2.3.1.



- Live View: layout 1/2/4/6/9/10/12/16/20/25/32/36/48/64/81/100/128, next/previous, fullscreen, menu per kamera, drag-and-drop urutan.
- Add Camera: Live URL, Record URL terpisah, username/password, ONVIF host/port/credential. Manual RTSP/HTTP. Test Live/Record menggunakan FFmpeg, ONVIF Test membaca profil dan info model/firmware.
- ONVIF Scan: WS-Discovery multicast, New Devices Found; auto port 80/8080/8000/8899 jika tidak diberikan; mengambil Live URL (profil resolusi terendah) dan Record URL (tertinggi). Kamera tertentu memerlukan ONVIF diaktifkan atau port khusus. HTTPS ONVIF/custom SOAP endpoint belum didukung oleh baseline.
- Menu per kamera: Snapshot, Playback, Record, Stop, Schedule, Edit, Reconnect, PTZ dan Presets. Saat pengaturan kamera diubah, hentikan recording. PTZ memerlukan kamera yang mendukung ONVIF PTZ.
- Jadwal: pilih start/end HH:MM; sama berarti 24 jam, lintas tengah malam didukung. Manual Stop menahan recording terjadwal sampai jendela jadwal berikutnya atau jadwal disimpan kembali.
- Playback: tanggal, kamera, timeline klik untuk memilih segmen dan offset, auto next, download file original. Preview H.265 ditranscode on demand ke H.264 untuk kompatibilitas browser; kualitas playback preview tidak sama dengan original, unduh original jika diperlukan. Seek scrub panjang native browser pada preview fragmented MP4 dapat terbatas; gunakan timeline. Waktu mengikuti TZ server (default Asia/Jakarta), browser sebaiknya zona waktu sama.
- Maksimum konfigurasi 128 kamera. Default batas live/record bersamaan 32 per jenis, dapat diubah melalui `.env` sampai 128 sesuai kemampuan CPU/RAM/network; layout besar tidak menjamin 128 stream aktif. Live feed memakai JPEG beresolusi preview 640 piksel/lebar dengan 4 fps pada server, berbagi proses decode dan HTTP polling di browser. Original stream/record terpisah. Gunakan substream untuk live. Hardware acceleration/GPU belum dikonfigurasi; transcode CPU H.265 dapat berat, pertimbangkan stream copy jika kamera menyediakan codec/bitrate yang sesuai.

## 6. Pengujian dan keterbatasan

Tersedia smoke test `tests/smoke.py` (FFmpeg + HTTP fixture + API + simulated overwrite), `tests/live_smoke.py` (live decode, shared process, snapshot dan reconnect) dan `tests/browser_smoke.py` (Chromium). Test geometri menu (`node tests/menu_layout_test.js`, 15.235 posisi), layout responsif (`node tests/mobile_layout_test.js`, 153 kombinasi), API kamera/recording, live stream dan account management (`tests/accounts_smoke.py`) lulus pada lingkungan Linux pengembangan; Chromium tidak tersedia secara fungsional sehingga test browser penuh belum dijalankan. Untuk menjalankan di Linux, install ffmpeg/ffprobe, requirements Docker, httpx, playwright dan Chromium. Tests menggunakan folder sementara dan tidak mengakses database/rekaman asli.
 
Koneksi kamera/NAS nyata, interoperabilitas ONVIF model tertentu, PTZ fisik, performa 128 channel, 24/7 soak test, serta build/deploy container pada perangkat CasaOS fisik **perlu UAT**. Tidak ada EXE Windows baru maupun image Docker prebuilt pada ZIP; installer source membangun image saat setup.

## V2.3.5 — Storage Recovery & Watchdog
- Monitor storage di background 15 detik; snapshot dashboard memuat last check, last ready, recovery count, dan status stale/timeout setelah 45 detik. Live view dan konfigurasi tidak perlu menunggu probe HDD. Error 107 dan gangguan I/O diberi diagnostik yang lebih jelas.
- Recording manual yang dimulai di V2.3.5 disimpan sebagai intent pada tabel tambahan `record_control` di database indeks lama. Scheduler mengaktifkannya ketika HDD lolos pemeriksaan; Start saat HDD offline berarti antrian, bukan bukti recording. Stop menghapus intent; jadwal yang dihentikan manual tetap pause sampai akhir periode, atau sampai jadwal diubah/Start kembali untuk jadwal 24 jam. Recording manual dari V2.3.4 tidak dapat diidentifikasi setelah upgrade: pilih Start kembali satu kali. Index, akun, kamera, policy overwrite dan jadwal lama tetap disimpan.
- Host watchdog opsional memeriksa mount HDD lokal melalui UUID, dan kecocokan device antara host dan container. Mode default monitor-only; pilih `--auto-restart` untuk restart container yang sama hanya ketika host HDD telah terdeteksi sehat dan bind container stale selama 3 pemeriksaan. Cooldown 10 menit, maksimum 2 restart per insiden; container yang sengaja dihentikan tidak dinyalakan. Tidak menjalankan format, fsck, unmount, mount, penghapusan atau recreate otomatis. Tidak mengubah /etc/fstab. Tidak menggunakan Docker socket di container.
- HDD fisik/USB/FUSE yang benar-benar putus tetap harus dipulihkan pada host; gunakan mount permanen berbasis UUID dengan satu pengelola mount, dan kabel/daya yang sesuai. Jika restart Docker tidak memperbarui bind, lakukan recreate manual hanya setelah mount host pulih.
- Petunjuk instalasi/perawatan pada `docs/UPGRADE_ID.md`.
