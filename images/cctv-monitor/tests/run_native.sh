#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
python -m compileall -q server host tests
for f in *.sh tests/*.sh; do bash -n "$f"; done
for f in tests/*_test.js; do node "$f"; done
for f in tests/{storage_recovery_smoke,storage_mount_smoke,accounts_smoke,store_setup_smoke,smoke,live_smoke}.py; do
  echo "=== $f ==="
  python "$f"
done
