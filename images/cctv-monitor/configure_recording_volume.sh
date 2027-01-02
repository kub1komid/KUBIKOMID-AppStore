#!/usr/bin/env bash
# Persist a CasaOS UI host bind into .env so Compose will not restore the old bind.
set -euo pipefail
cd "$(dirname "$0")"
umask 077
[ -f .env ] || { echo ".env belum ada; gunakan install.sh untuk instalasi baru." >&2; exit 1; }
if [ "$#" -gt 1 ]; then echo "Usage: bash configure_recording_volume.sh [/path/to/HDD]"; exit 2; fi
path="${1:-}"
if [ -z "$path" ]; then
  path="$(docker inspect cctv-monitor --format '{{range .Mounts}}{{if eq .Destination "/recordings"}}{{.Source}}{{end}}{{end}}')"
fi
[ -n "$path" ] && [ -d "$path" ] || { echo "Path HDD tidak ada." >&2; exit 1; }
path="$(realpath -e -- "$path")"
if [[ "$path" =~ [[:space:]\#\$\'\"] ]]; then echo "Gunakan folder tanpa spasi atau karakter khusus."; exit 1; fi
mount="$(findmnt -rn -o TARGET --target "$path")"
[ -n "$mount" ] && [ "$mount" != "/" ] && mountpoint -q -- "$mount" || { echo "HDD eksternal belum ter-mount; konfigurasi tidak diubah."; exit 1; }
[ "$(stat -c %d -- "$path")" != "$(stat -c %d /)" ] || { echo "Folder berada di filesystem root; konfigurasi tidak diubah."; exit 1; }
findmnt --target "$path" -o TARGET,SOURCE,FSTYPE,OPTIONS
# Avoid replacing the existing bind to /data if CasaOS UI and .env differ.
data="$(docker inspect cctv-monitor --format '{{range .Mounts}}{{if eq .Destination "/data"}}{{.Source}}{{end}}{{end}}')" || {
  echo "Container lama harus masih ada agar lokasi database dapat diverifikasi."; exit 1;
}
[ -n "$data" ] && [ -d "$data" ] || { echo "Lokasi database lama tidak ditemukan, dibatalkan."; exit 1; }
if [[ "$data" =~ [[:space:]\#\$\'\"] ]]; then echo "Path database memiliki karakter khusus; ubah .env secara manual."; exit 1; fi
if [ "$path" = "$data" ]; then echo "Folder rekaman dan database tidak boleh sama."; exit 1; fi
backup=".env.before-storage-$(date +%Y%m%d-%H%M%S)-$$"
cp -p -- .env "$backup"
chmod 600 "$backup"
tmp="$(mktemp .env.storage.XXXXXX)"
trap 'rm -f "$tmp"' EXIT
awk '!/^CCTV_RECORD_DIR=/ && !/^CCTV_DATA_DIR=/' .env > "$tmp"
printf '\nCCTV_RECORD_DIR=%s\nCCTV_DATA_DIR=%s\n' "$path" "$data" >> "$tmp"
chmod 600 "$tmp"
mv -f -- "$tmp" .env
echo "CCTV_RECORD_DIR=$path"
echo "CCTV_DATA_DIR=$data (database yang sudah digunakan container)"
echo "Jalankan docker compose pull && docker compose up -d --no-build --force-recreate setelah source diperbarui."
