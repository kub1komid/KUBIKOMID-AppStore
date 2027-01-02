# CCTV Monitoring Professional — App Store Edition
Template katalog legacy CasaOS: `docker-compose.yml`, dirender oleh generator.
Versi image `2.3.5-store.1`, container `kubikomid-cctv-monitor`, port 8093, volume database `kubikomid_cctv_monitor_store_data`.
Database baru terpisah dari CCTV 2.3.5 yang sudah ada. Jangan jalankan dua aplikasi pada database atau folder rekaman yang sama.
Ambil kode sekali pakai dari terminal: `sudo docker exec kubikomid-cctv-monitor cat /data/.setup-code`; buka aplikasi, isi kode dan password admin baru (minimal 12 karakter), lalu login admin. Kode tidak ditulis ke log dan dihapus setelah berhasil. Untuk pemulihan gunakan panduan source; jangan hapus volume.
Recording: ubah host bind /recordings pada Settings CasaOS ke folder HDD/NAS yang benar-benar mounted, writable oleh UID 1000. Default /DATA/Media/CCTV-Store hanya folder awal tanpa marker, bukan kapasitas rekaman terverifikasi. Tidak ada marker otomatis. Pastikan status Storage Ready sebelum merekam. Watchdog host opsional dapat dipasang dengan `install_storage_watchdog.sh /path/HDD --store` untuk mount lokal penuh yang terverifikasi; timer dan state terpisah dari CCTV lama.
`compose.manual.yaml` adalah template lama untuk instalasi manual / upgrade image asli 2.3.5 port 8092. Jangan gunakan template katalog sebagai upgrade langsung CCTV lama.
