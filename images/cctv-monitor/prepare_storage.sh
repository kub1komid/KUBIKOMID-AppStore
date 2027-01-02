#!/usr/bin/env bash
# Optional ONLY for confirmed external-storage subfolder binds or an older release.
set -euo pipefail
if [ "$#" -ne 1 ]; then echo "Usage: sudo bash prepare_storage.sh /path/to/mounted/HDD[/CCTV]"; exit 2; fi
path="$(realpath -e -- "$1")"
[ -d "$path" ] || { echo "Folder tidak ada"; exit 1; }
mount="$(findmnt -rn -o TARGET --target "$path")"
[ -n "$mount" ] && [ "$mount" != "/" ] && mountpoint -q -- "$mount" || { echo "HDD tidak ter-mount. Marker tidak dibuat."; exit 1; }
[ "$(stat -c %d -- "$path")" != "$(stat -c %d /)" ] || { echo "Folder berada pada filesystem root, dibatalkan."; exit 1; }
printf 'Volume terdeteksi:\n'
findmnt --target "$path" -o TARGET,SOURCE,FSTYPE,OPTIONS
[ ! -L "$path/.cctv-volume" ] || { echo "Marker berupa symlink, dibatalkan."; exit 1; }
if [ ! -e "$path/.cctv-volume" ]; then
  (umask 022; set -o noclobber; : > "$path/.cctv-volume")
fi
echo "Marker tersedia di $path/.cctv-volume. Tidak ada rekaman yang dihapus."
echo "Periksa izin tulis sesuai UID/GID container melalui menu Storage > Test storage."
