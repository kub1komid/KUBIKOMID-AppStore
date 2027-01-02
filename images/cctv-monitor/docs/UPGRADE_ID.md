# V2.3.5 CasaOS — Storage Recovery & Watchdog
Baseline V2.3.4. Upgrade source ini tidak membawa video, .env, kredensial atau database. Hanya tabel tambahan record_control dibuat oleh migrasi idempotent. Backup dahulu.

## 1. Pulihkan HDD sekarang bila muncul Errno 107
```bash
lsblk -f
findmnt --mountpoint /mnt/cctv
timeout 10 df -h /mnt/cctv
docker inspect cctv-monitor --format '{{range .Mounts}}{{println .Source "->" .Destination}}{{end}}'
```
Apabila host sendiri tidak bisa membaca HDD, stop CCTV dan pulihkan mount di CasaOS/Linux (cek kabel, daya, log kernel). Jangan format, unmount paksa, chmod 777 atau membuat marker di folder mount kosong. Jika host normal dan hanya container error, rebuild/recreate sesuai langkah 2.

## 2. Backup dan upgrade
Jalankan di terminal CasaOS, menggunakan root atau sudo yang diperlukan. Rekaman/live terhenti sementara saat container di-recreate. Nonaktifkan timer watchdog dulu jika telah dipasang:
```bash
systemctl disable --now cctv-storage-watchdog.timer
```
Jika belum terpasang, abaikan pesan unit tidak ditemukan.
```bash
cd /DATA/AppData/CCTV_Monitor_CasaOS
docker stop cctv-monitor
backup="/DATA/AppData/cctv-backup-$(date +%Y%m%d-%H%M%S)"
mkdir -m 700 "$backup"
cp -p .env compose.yaml "$backup"/
data="$(docker inspect cctv-monitor --format '{{range .Mounts}}{{if eq .Destination "/data"}}{{.Source}}{{end}}{{end}}')"
test -n "$data" && test -d "$data" && cp -a "$data" "$backup/data"
```
Pastikan semua backup berhasil. File video penting backup terpisah. Simpan pengaturan compose custom (UID/GID, GPU, port, jaringan).
Gunakan file source baru di direktori deployment lama (pertahankan .env, data, dan Compose custom), lalu:
```bash
cd /DATA/AppData/CCTV_Monitor_CasaOS
bash configure_recording_volume.sh /mnt/cctv && docker compose config --quiet && docker compose pull && docker compose up -d --no-build --force-recreate
```
Ganti path sesuai mount yang benar. Script menjaga lokasi /data aktual container lama. Jika CasaOS mengatur Compose berbeda, gunakan mekanisme update yang sama dengan sebelumnya, dengan /data dan /recordings tetap. Jangan gunakan down -v. Setelah Ready, uji Start recording manual kembali satu kali jika sebelumnya merekam dengan V2.3.4; perintah Start versi baru akan persisten. Jadwal lama dilanjutkan saat HDD siap. Tekan Stop jika tidak ingin merekam setelah restart.

## 3. Aktifkan watchdog (opsional, host systemd, HDD lokal mount root)
Pastikan dashboard Ready, `findmnt --mountpoint /mnt/cctv` dan df normal. Watchdog mengunci UUID saat instalasi; bila ganti HDD, jalankan ulang instalasi hanya setelah mount baru benar.
Monitor-only:
```bash
sudo bash install_storage_watchdog.sh /mnt/cctv
```
Monitor + restart otomatis container (dapat memutus live/recording sesaat dan hanya setelah 3 probe stale):
```bash
sudo bash install_storage_watchdog.sh /mnt/cctv --auto-restart
```
Pilih satu opsi. Timer root systemd bernama cctv-storage-watchdog.timer; interval sekitar 30 detik setelah pemeriksaan sebelumnya selesai. Verifikasi:
```bash
systemctl status cctv-storage-watchdog.timer
journalctl -u cctv-storage-watchdog.service -n 30 --no-pager
```
Jika host HDD tidak sehat, UUID berbeda, mount belum benar, container stop, izin ditolak atau Docker exec timeout ambigu, watchdog **tidak** merestart. Jika stale terkonfirmasi (errno 107/ESTALE/EIO/ENODEV atau device mismatch), host dan container diverifikasi ulang sebelum restart. Maksimal 2 percobaan dalam satu insiden, cooldown 10 menit. Restart belum tentu memperbarui bind yang lama; jika masih error, validasi HDD lalu jalankan configure_recording_volume.sh dan docker compose up -d --force-recreate secara manual. Watchdog tidak mengubah Compose/.env, menghapus data, mount/unmount, atau mengakses socket Docker dari dalam container. Watchdog mendukung hanya full local mount dengan UUID, bukan SMB/SSHFS/subfolder; aplikasi tetap mendukung storage sesuai V2.3.4. I/O yang tersangkut di kernel dapat menghalangi timeout/recovery sehingga memerlukan intervensi host.

Matikan sebelum pemeliharaan HDD, upgrade, perubahan volume atau ketika tidak ingin restart otomatis:
```bash
sudo systemctl disable --now cctv-storage-watchdog.timer
sudo systemctl stop cctv-storage-watchdog.service
```

## 4. Pencegahan host jangka panjang
- Identifikasi filesystem, UUID, kapasitas menggunakan `lsblk -f`. Gunakan mount permanen berdasarkan UUID dan path tetap; jangan mengandalkan /dev/sdb1. Jangan mengubah /etc/fstab sebelum filesystem dan metode mount CasaOS diverifikasi, dan jangan menjalankan dua auto-mounter pada disk yang sama. Contoh baris fstab untuk EXT4 **hanya setelah UUID diketahui**: UUID=<UUID-aktual> /mnt/cctv ext4 defaults,nofail,x-systemd.device-timeout=15s 0 2. Jangan gunakan baris EXT4 untuk NTFS/exFAT, jangan ubah path /recordings dalam container. Bila mengubah path host, lakukan perubahan dengan container dihentikan, lalu jalankan configure_recording_volume.sh dan enroll ulang watchdog.
- Jika HDD NTFS via FUSE, pertimbangkan native driver yang kompatibel atau EXT4 untuk HDD khusus Linux; perubahan filesystem membutuhkan backup lengkap dan reformat hanya atas persetujuan.
- Cek kabel USB, adaptor daya, port USB, suhu, SMART dan log kernel (`journalctl -k -n 100 --no-pager`). Jika drive sleep/USB autosuspend memicu putus, diagnosa berdasarkan perangkat; jangan mematikan seluruh power management tanpa alasan.
- Gunakan UPS dan shutdown yang normal. Jangan cabut HDD saat recording. Gap video selama gangguan tidak dapat dikembalikan oleh aplikasi.
- Penghapusan otomatis 80% tetap mengikuti pengaturan lama dan hanya file terindeks; backup video penting terpisah.
- UAT: uji mount benar, Storage Ready, recording/playback, Stop, dan simulasi outage dengan container dihentikan terlebih dulu. Jangan cabut disk yang sedang menulis. Tidak perlu menghapus data.


### Watchdog Edisi App Store (opsional)

Untuk container `kubikomid-cctv-monitor` dari katalog V1.0.2, mapping /recordings harus menunjuk ke mount lokal penuh yang sesuai UUID dan tidak digunakan oleh instance recording lain. Jalankan installer dari source ini pada host, bukan di dalam container:
```bash
sudo bash install_storage_watchdog.sh /mnt/cctv-store --store
# Tambahkan --auto-restart hanya jika menghendaki restart otomatis saat stale terkonfirmasi.
```
Mode ini memakai service/timer `cctv-store-storage-watchdog`, file konfigurasi dan state terpisah. Tidak mengganti watchdog lama atau memerlukan Docker socket di container. Sama seperti baseline, hanya HDD lokal mount penuh (bukan SMB/subfolder). Gunakan log `journalctl -u cctv-store-storage-watchdog.service -n 30 --no-pager`.
