#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
[ "$(id -u)" -eq 0 ] || { echo "Jalankan dengan sudo/root."; exit 1; }
[ "$#" -ge 1 ] && [ "$#" -le 3 ] || { echo "Usage: sudo bash install_storage_watchdog.sh /path/HDD [--auto-restart] [--store]"; exit 2; }
prefix=cctv-storage-watchdog
flags=()
auto=0
store=0
for flag in "${@:2}"; do
  case "$flag" in
    --auto-restart) [ "$auto" = 0 ] || exit 2; auto=1; flags+=("$flag") ;;
    --store) [ "$store" = 0 ] || exit 2; store=1; flags+=("$flag"); prefix=cctv-store-storage-watchdog ;;
    *) echo "Opsi tidak dikenal: $flag"; exit 2 ;;
  esac
done
for cmd in python3 findmnt stat blkid docker systemctl install sed; do command -v "$cmd" >/dev/null || { echo "Tidak tersedia: $cmd"; exit 1; }; done
umask 077
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
# Enroll only while the real disk is mounted and its exact mapping is verified.
python3 host/storage_watchdog.py --enroll "$1" "${flags[@]}" > "$tmp/config.json"
install -d -m 0755 -o root -g root "/usr/local/lib/$prefix"
install -m 0644 -o root -g root host/storage_watchdog.py "/usr/local/lib/$prefix/storage_watchdog.py"
install -m 0600 -o root -g root "$tmp/config.json" "/etc/$prefix.json"
install -d -m 0700 -o root -g root "/var/lib/$prefix"
sed "s/cctv-storage-watchdog/$prefix/g" host/cctv-storage-watchdog.service > "$tmp/$prefix.service"
sed "s/cctv-storage-watchdog/$prefix/g" host/cctv-storage-watchdog.timer > "$tmp/$prefix.timer"
if [ "$store" = 1 ]; then sed -i '/^ExecStart=/s/$/ --store/' "$tmp/$prefix.service"; fi
install -m 0644 -o root -g root "$tmp/$prefix.service" "$tmp/$prefix.timer" /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now "$prefix.timer"
echo "Watchdog aktif. Log: journalctl -u $prefix.service -n 30 --no-pager"
