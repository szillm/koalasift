#!/bin/bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
# Third-party test: a fresh instance started exactly like the README's `docker run`, on a
# synthetic picture folder without Nextcloud, then tests/e2e_thirdparty.py against it.
#
#   bash tests/thirdparty_fresh.sh [image]        (default image: koalasift:local)
#
# Everything lives in data/thirdparty (removed and recreated on every run):
#   data/thirdparty/photos          synthetic library (tests/fixtures/generate.py --layout folder)
#   data/thirdparty/koalasift-data  the instance's data folder
# Environment: KS_TP_PORT (default 8768), KS_TP_HOST (default 127.0.0.1), KS_PASS.
set -u
cd "$(dirname "$0")/.."
IMAGE=${1:-koalasift:local}
NAME=koalasift-thirdparty
PORT=${KS_TP_PORT:-8768}
HOST=${KS_TP_HOST:-127.0.0.1}
DIR=data/thirdparty
PUID=$(id -u); PGID=$(id -g)

docker rm -f "$NAME" >/dev/null 2>&1
docker run --rm -v "$PWD/data:/d" --entrypoint sh "$IMAGE" -c "rm -rf /d/thirdparty"
mkdir -p "$DIR" data/fixture-cache
docker run --rm --user "$PUID:$PGID" --entrypoint python \
  -v "$PWD/tests:/tests:ro" -v "$PWD/$DIR:/out" -v "$PWD/data/fixture-cache:/cache" \
  "$IMAGE" /tests/fixtures/generate.py /out/photos --layout folder --meta /out --cache /cache || exit 1

start() {
  # the README command (port, image and container name adapted to the test host)
  (cd "$DIR" && docker run -d --name "$NAME" -p "$HOST:$PORT:8765" \
    -e PUID="$PUID" -e PGID="$PGID" \
    -v "$PWD/photos:/photos" \
    -v ./koalasift-data:/data \
    "$IMAGE") >/dev/null || exit 1
  for _ in $(seq 60); do
    curl -fs "http://$HOST:$PORT/api/health" >/dev/null && break
    sleep 1
  done
}

start
KS_URL="http://$HOST:$PORT" KS_APP="$NAME" KS_WORKER="$NAME" KS_LIB="$PWD/$DIR/photos" \
  KS_PUID="$PUID" KS_PGID="$PGID" KS_PASS="${KS_PASS:-thirdparty-pass-1234}" \
  python3 -u tests/e2e_thirdparty.py
rc=$?
echo "data folder owner: $(stat -c %u:%g "$DIR/koalasift-data")  (expected $PUID:$PGID)"

# second fresh instance on the same pictures: setup and wizard in the browser (English)
docker rm -f "$NAME" >/dev/null
docker run --rm -v "$PWD/$DIR:/d" --entrypoint sh "$IMAGE" -c \
  "rm -rf /d/koalasift-data /d/photos/.koalasift-id /d/photos/_KoalaSift-Cleanup"
start
docker run --rm --network host -e KS_URL="http://$HOST:$PORT" -e KS_USER=wizard -e KS_PASS="${KS_PASS:-thirdparty-pass-1234}" \
  -v "$PWD/tests/ui:/work" -v "$PWD/data/logs/uishots:/out" koalasift-uitest:local python ui_wizard.py || rc=1

# third fresh instance: the picture folder is a Nextcloud data folder (<user>/files)
docker rm -f "$NAME" >/dev/null
docker run --rm -v "$PWD/$DIR:/d" --entrypoint sh "$IMAGE" -c "rm -rf /d/koalasift-data /d/photos /d/*.json"
docker run --rm --user "$PUID:$PGID" --entrypoint python \
  -v "$PWD/tests:/tests:ro" -v "$PWD/$DIR:/out" -v "$PWD/data/fixture-cache:/cache" \
  "$IMAGE" /tests/fixtures/generate.py /out/photos --layout nextcloud --meta /out --cache /cache || exit 1
start
KS_URL="http://$HOST:$PORT" KS_APP="$NAME" KS_WORKER="$NAME" KS_LIB="$PWD/$DIR/photos" \
  KS_PUID="$PUID" KS_PGID="$PGID" KS_PASS="${KS_PASS:-thirdparty-pass-1234}" \
  python3 -u tests/e2e_thirdparty_nc.py || rc=1

[ "${KS_TP_KEEP:-}" = 1 ] || docker rm -f "$NAME" >/dev/null
exit $rc
