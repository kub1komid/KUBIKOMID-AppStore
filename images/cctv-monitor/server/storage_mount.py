"""Validate the actual container bind mount without requiring a marker on every HDD.

Full, independently mounted storage filesystems can be recognized automatically.
Legacy, intentionally provisioned local/subfolder binds still use .cctv-volume.
Never create a marker automatically on an unknown host path.
"""
import os
import re
from pathlib import Path

# Ordinary Linux disks, USB/NTFS, network storage and FUSE volumes.
STORAGE_FS = {
    "ext2", "ext3", "ext4", "xfs", "btrfs", "f2fs", "zfs",
    "ntfs", "ntfs3", "fuseblk", "exfat", "vfat", "msdos",
    "cifs", "smb3", "nfs", "nfs4", "fuse.sshfs", "fuse.rclone",
    "fuse.mergerfs", "fuse.unionfs", "jfs", "reiserfs", "bcachefs",
    "hfs", "hfsplus", "udf"
}

def unescape(value):
    return re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), value)

def parse_mountinfo(text):
    entries = []
    for line in text.splitlines():
        left, sep, right = line.partition(" - ")
        if not sep:
            continue
        a, b = left.split(), right.split()
        if len(a) < 6 or len(b) < 3:
            continue
        entries.append({
            "id": a[0], "device": a[2], "root": unescape(a[3]),
            "target": unescape(a[4]), "options": a[5].split(","),
            "filesystem": b[0], "source": unescape(b[1]),
            "super_options": b[2].split(","),
        })
    return entries

def device(path):
    dev = os.stat(path).st_dev
    return f"{os.major(dev)}:{os.minor(dev)}"

def find_exact(entries, target, dev):
    matches = [m for m in entries if m["target"] == str(target) and m["device"] == dev]
    return matches[-1] if matches else None

def classify(mount, marker, data_dev, root_dev, require_mount=True):
    """Pure mount policy used by tests; this never writes to storage."""
    if not mount:
        if marker and not require_mount:
            return "legacy-marker"
        raise ValueError("Mount /recordings tidak terdeteksi. Cek HDD di host dan pemetaan Volumes CasaOS.")
    fs = mount["filesystem"]
    if fs not in STORAGE_FS:
        raise ValueError(f"Filesystem {fs} bukan volume penyimpanan yang didukung.")
    # A marker is intentional opt-in for an existing provisioned bind,
    # including the same host disk as /data. It is not auto-created.
    if marker:
        return "legacy-marker"
    # If a host mount disappears, a Docker bind to its empty mount directory
    # normally exposes a non-root subdirectory of the system FS instead.
    # Do not accept it just because it is a bind or it is writable.
    if mount["root"] == "/" and mount["device"] not in (data_dev, root_dev):
        return "auto-mounted"
    raise ValueError("Volume belum terverifikasi: bind bukan root filesystem terpisah. "
                     "Pastikan HDD ter-mount (bukan folder kosong); untuk subfolder gunakan prepare_storage.sh.")

def inspect(recordings, data, require_mount=True):
    p = Path(recordings)
    if not p.is_dir():
        raise ValueError("Folder /recordings tidak tersedia. Periksa mount dan izin akses HDD.")
    dev = device(p)
    entries = parse_mountinfo(Path("/proc/self/mountinfo").read_text()) if Path("/proc/self/mountinfo").exists() else []
    mount = find_exact(entries, p, dev)
    marker_path = p / ".cctv-volume"
    marker = marker_path.is_file() and not marker_path.is_symlink()
    mode = classify(mount, marker, device(data), device("/"), require_mount)
    read_only = bool(mount and ("ro" in mount["options"] or "ro" in mount["super_options"])) or bool(os.statvfs(p).f_flag & getattr(os, "ST_RDONLY", 1))
    # Identity includes mount ID and device; changes stop in-flight operations.
    token = (dev, mount["id"] if mount else None, mount["root"] if mount else str(p))
    return {
        "mode": mode, "mountpoint": str(p), "filesystem": mount["filesystem"] if mount else "local",
        "source": mount["source"] if mount else "local", "device": dev,
        "read_only": read_only, "marker": marker, "token": token,
    }
