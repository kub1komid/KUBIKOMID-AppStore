#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
[ "$(id -u)" -eq 0 ] || { echo "Jalankan dengan sudo/root."; exit 1; }
[ "$#" -ge 1 ] && [ "$#" -le 2 ] || { echo "Usage: sudo bash install_storage_watchdog.sh /path/HDD [--auto-restart]"; exit 2; }
[ "$#" -eq 1 ] || [ "$2" = "--auto-restart" ] || exit 2
for cmd in python3 findmnt stat blkid docker systemctl install; do command -v "$cmd" >/dev/null || { echo "Tidak tersedia: $cmd"; exit 1; }; done
umask 077
tmp="$(mktemp)"; trap 'rm -f "$tmp"' EXIT
# Enroll only while the real disk is mounted and its exact mapping is verified.
python3 host/storage_watchdog.py --enroll "$@" > "$tmp"
install -d -m 0755 -o root -g root /usr/local/lib/cctv-storage-watchdog
install -m 0644 -o root -g root host/storage_watchdog.py /usr/local/lib/cctv-storage-watchdog/storage_watchdog.py
install -m 0600 -o root -g root "$tmp" /etc/cctv-storage-watchdog.json
install -d -m 0700 -o root -g root /var/lib/cctv-storage-watchdog
install -m 0644 -o root -g root host/cctv-storage-watchdog.service host/cctv-storage-watchdog.timer /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now cctv-storage-watchdog.timer
echo "Watchdog aktif. Log: journalctl -u cctv-storage-watchdog.service -n 30 --no-pager"
