#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
umask 077
case "${1:-}" in
  "") compose=(docker compose -f compose.yaml); mode=registry ;;
  --build-local) compose=(docker compose -f compose.local.yaml); mode=local ;;
  *) echo "Usage: bash install.sh [--build-local]" >&2; exit 2 ;;
esac
if [ "$#" -gt 1 ]; then exit 2; fi
if ! command -v docker >/dev/null; then echo "Docker harus terpasang pada CasaOS."; exit 1; fi
docker compose version >/dev/null
if [ ! -e .env ]; then
  if docker container inspect cctv-monitor >/dev/null 2>&1; then
    echo "Container lama ditemukan tanpa .env di folder ini. Gunakan panduan upgrade; jangan membuat database baru." >&2
    exit 1
  fi
  if ! command -v openssl >/dev/null; then echo "openssl diperlukan untuk membuat password."; exit 1; fi
  data="/DATA/AppData/cctv-monitor/data"
  record="/DATA/Media/CCTV"
  read -r -p "Folder data [${data}]: " answer; data=${answer:-$data}
  read -r -p "Folder HDD/NAS rekaman [${record}]: " answer; record=${answer:-$record}
  read -r -p "Apakah folder rekaman berada pada HDD/NAS mount terpisah? [y/N]: " remote
  if [[ "$data" != /* || "$record" != /* || "$data" =~ [[:space:]\#\$\'\"] || "$record" =~ [[:space:]\#\$\'\"] ]]; then echo "Gunakan path absolut tanpa spasi atau karakter khusus."; exit 1; fi
  if [[ "$remote" =~ ^[yY] ]]; then
    if ! mountpoint -q "$record"; then echo "Mount HDD/NAS tepat pada $record terlebih dahulu. Instalasi dihentikan agar tidak merekam ke disk sistem."; exit 1; fi
  fi
  uid=${SUDO_UID:-$(id -u)}; gid=${SUDO_GID:-$(id -g)}
  if [ "$uid" = 0 ]; then uid=1000; gid=1000; fi
  mkdir -p "$data" "$record"
  chown "$uid:$gid" "$data"
  if [[ ! "$remote" =~ ^[yY] ]]; then chown "$uid:$gid" "$record"; fi
  chmod 700 "$data"
  touch "$record/.cctv-volume"
  cat > .env <<EOF
CCTV_ADMIN_PASSWORD=$(openssl rand -hex 16)
CCTV_VIEWER_PASSWORD=$(openssl rand -hex 16)
CCTV_UID=$uid
CCTV_GID=$gid
CCTV_DATA_DIR=$data
CCTV_RECORD_DIR=$record
CCTV_MAX_LIVE=32
CCTV_MAX_RECORD=32
TZ=Asia/Jakarta
EOF
fi
chmod 600 .env
# Compose validates the environment without printing secrets.
"${compose[@]}" config --quiet
if [ "$mode" = registry ]; then
  "${compose[@]}" pull
  "${compose[@]}" up -d --no-build
else
  "${compose[@]}" up -d --build
fi
echo "CCTV Monitoring: http://IP-CASAOS:8092"
echo "Login admin atau viewer. Pada instalasi/migrasi pertama gunakan password awal dari .env."
echo "Setelah migrasi, kelola akun dan password melalui dashboard; .env tidak mereset akun."
echo "Cek: docker compose ps"
