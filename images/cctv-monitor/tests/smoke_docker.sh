#!/usr/bin/env bash
set -euo pipefail
image="${1:?Image required}"
root=$(mktemp -d)
container="cctv-ci-$$"
trap 'docker rm -f "$container" >/dev/null 2>&1 || true; rm -rf "$root"' EXIT
mkdir "$root/data" "$root/recordings"
touch "$root/recordings/.cctv-volume"
docker run -d --name "$container" --init --user "$(id -u):$(id -g)" \
  --cap-drop ALL --security-opt no-new-privileges \
  -p 127.0.0.1::8092 \
  -e CCTV_DATA=/data -e CCTV_RECORDINGS=/recordings \
  -e CCTV_ADMIN_PASSWORD=ci-only-generated-admin \
  --mount "type=bind,src=$root/data,dst=/data" \
  --mount "type=bind,src=$root/recordings,dst=/recordings" "$image"
port=$(docker port "$container" 8092/tcp | awk -F: 'NR==1{print $NF}')
if ! python - "$port" <<'PY'
import json,sys,time,urllib.request,urllib.error,http.cookiejar
base='http://127.0.0.1:'+sys.argv[1]
opener=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
for i in range(90):
    try:
        assert json.load(opener.open(base+'/health',timeout=3))['status']=='ok'
        break
    except (OSError,ValueError,AssertionError):
        time.sleep(1)
else: raise RuntimeError('Health endpoint failed')
try:
    opener.open(base+'/api/status')
except urllib.error.HTTPError as e: assert e.code==401
else: raise AssertionError('Unauthenticated status unexpectedly allowed')
req=urllib.request.Request(base+'/api/login',data=json.dumps({'username':'admin','password':'ci-only-generated-admin'}).encode(),headers={'Content-Type':'application/json','X-CCTV-Request':'1'})
assert opener.open(req,timeout=10).status==200
storage=json.load(opener.open(base+'/api/storage',timeout=10))
assert storage['ready'] and storage['total']>0, storage
print('PASS: real container HTTP, authentication, mounted writable storage.')
PY
then
  docker logs --tail 80 "$container"
  exit 1
fi
test -s "$root/data/users.sqlite3"
