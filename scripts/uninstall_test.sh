#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
# Full install -> use -> uninstall test of KoalaSift in a throw-away copy, then a check
# that nothing is left: no containers, images, volumes, networks, files or caches.
#
#   bash scripts/uninstall_test.sh        (run in the project folder, uses data/testlib)
#
# The copy lives in data/uninstall-test/koalasift with its own compose project
# (koalasift-uninst), image tag (koalasift:uninst) and port (8769). It reads the test
# library only. The real installation is not touched.
set -u
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
BASE="$ROOT/data/uninstall-test"
P="$BASE/koalasift"
PROJ=koalasift-uninst
IP="$(grep -E '^KS_BIND_IP=' "$ROOT/.env" | cut -d= -f2)"
PORT=8769
URL="http://$IP:$PORT"
PASS="uninstall-test-$RANDOM-$RANDOM"
say() { printf '\n== %s\n' "$*"; }

say "install a copy (git HEAD) in $P"
rm -rf "$BASE"; mkdir -p "$P"
git -C "$ROOT" archive HEAD | tar -x -C "$P"
cat > "$P/.env" <<ENV
COMPOSE_PROJECT_NAME=$PROJ
COMPOSE_FILE=compose.yaml:compose.build.yaml
KS_IMAGE=koalasift
KS_IMAGE_TAG=uninst
KS_BIND_IP=$IP
KS_PORT=$PORT
KS_LIBRARY_HOST_PATH=$ROOT/data/testlib/root
KS_LAYOUT=nextcloud
KS_NC_USERS=testuser
KS_FILE_UID=33
KS_FILE_GID=0
TZ=Europe/Berlin
ENV
# optional: UNINSTALL_TEST_MODELS=<data/models folder> copies already downloaded models
# instead of loading them again (the download button is then skipped)
if [ -n "${UNINSTALL_TEST_MODELS:-}" ]; then
  mkdir -p "$P/data/models" && cp -r "$UNINSTALL_TEST_MODELS"/. "$P/data/models/"
fi
touch "$BASE/.marker"
(cd "$P" && docker compose up -d --build 2>&1 | tail -3)
sleep 8

say "use it: setup, scan, load both models, faces + classification"
KS_URL="$URL" KS_PASS="$PASS" python3 - <<'PY'
import json, os, time, urllib.request, http.cookiejar
U, PW = os.environ["KS_URL"], os.environ["KS_PASS"]
op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
def req(m, p, b=None):
    r = urllib.request.Request(U + p, data=json.dumps(b).encode() if b is not None else None, method=m,
                               headers={"Content-Type": "application/json", "X-KoalaSift": "1"})
    with op.open(r, timeout=600) as resp:
        return json.loads(resp.read() or b"null")
def wait(kind):
    while True:
        j = req("GET", "/api/jobs/current")["job"]
        if j and j["kind"] == kind and j["status"] not in ("queued", "running", "paused"):
            print(f"   {kind}: {j['status']} {j['done']}/{j['total']} {j.get('message') or ''}")
            return j
        time.sleep(2)
req("POST", "/api/setup", {"username": "tester", "password": PW, "password2": PW})
req("POST", "/api/login", {"username": "tester", "password": PW})
req("POST", "/api/jobs/list"); wait("list")
for f in ("testuser/files/Regression", "testuser/files/WhatsApp Test"):
    req("POST", "/api/folders/toggle", {"path": f})
req("POST", "/api/scan/start"); wait("scan")
m = {x["key"]: x["present"] for x in req("GET", "/api/models")["items"]}
if not m["faces"]: req("POST", "/api/faces/models"); wait("models")
req("POST", "/api/faces/start"); wait("faces")
if not m["clip"]: req("POST", "/api/suggest/models"); wait("clipmodels")
req("POST", "/api/suggest/start"); wait("classify")
for m in req("GET", "/api/models")["items"]:
    print(f"   {m['label']}: {m['bytes'] / 1e6:.0f} MB in {m['path']}")
PY

say "before uninstall"
du -sh "$P/data" "$P/data/models"/* "$P/data/cache" 2>/dev/null
echo "container writes outside the bind mounts:"
for c in $(docker ps -q --filter "label=com.docker.compose.project=$PROJ"); do
  docker diff "$c" | grep -vE ' /(data|library|usr|usr/sbin|usr/sbin/docker-init)$' || echo "   none ($(docker inspect -f '{{.Name}}' "$c"))"
done
echo "mount types: $(docker inspect -f '{{range .Mounts}}{{.Type}} {{end}}' $(docker ps -q --filter "label=com.docker.compose.project=$PROJ"))"

echo "folders not deletable by the host user: $(find "$P/data" -type d ! -perm -0007 | head -3)"

say "uninstall exactly as in the README"
(cd "$P" && docker compose down --rmi all --volumes --remove-orphans 2>&1 | tail -6)
rm -rf "$P" && echo "rm -rf ok (no sudo needed)"

say "check: nothing left"
fail=0
chk() { if [ -z "$2" ]; then echo "   OK   $1"; else echo "   LEFT $1: $2"; fail=1; fi; }
chk "containers"  "$(docker ps -aq --filter "label=com.docker.compose.project=$PROJ")"
chk "image koalasift:uninst" "$(docker images -q koalasift:uninst)"
chk "volumes"     "$(docker volume ls -q --filter "label=com.docker.compose.project=$PROJ")"
chk "networks"    "$(docker network ls -q --filter "label=com.docker.compose.project=$PROJ")"
chk "project folder" "$(ls -A "$P" 2>/dev/null)"
chk "new files in \$HOME outside the project folder" "$(find "$HOME" -xdev -newer "$BASE/.marker" -not -path "$ROOT/*" \
     -not -path "$HOME/.bash_history" -not -path "$HOME/.lesshst" -not -path "$HOME/.docker/*" -type f 2>/dev/null | head -5)"
rm -rf "$BASE"
echo
[ $fail = 0 ] && echo "UNINSTALL TEST PASSED" || echo "UNINSTALL TEST FAILED"
