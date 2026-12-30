#!/bin/bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
# README screenshots: a fresh instance (README `docker run`) on the synthetic library with
# English folder names, English interface; PNGs end up in data/screenshots (copy the good
# ones to docs/screenshots by hand).
#   bash tests/screenshots_fresh.sh [image]
set -u
cd "$(dirname "$0")/.."
IMAGE=${1:-koalasift:local}
NAME=koalasift-screenshots
PORT=${KS_SHOT_PORT:-8769}
DIR=data/shots
PUID=$(id -u); PGID=$(id -g)

docker rm -f "$NAME" >/dev/null 2>&1
docker run --rm -v "$PWD/data:/d" --entrypoint sh "$IMAGE" -c "rm -rf /d/shots /d/screenshots"
mkdir -p "$DIR" data/fixture-cache data/screenshots
docker run --rm --user "$PUID:$PGID" --entrypoint python \
  -v "$PWD/tests:/tests:ro" -v "$PWD/$DIR:/out" -v "$PWD/data/fixture-cache:/cache" \
  "$IMAGE" /tests/fixtures/generate.py /out/photos --layout folder --names en --meta /out --cache /cache || exit 1
(cd "$DIR" && docker run -d --name "$NAME" -p "127.0.0.1:$PORT:8765" \
  -e PUID="$PUID" -e PGID="$PGID" -v "$PWD/photos:/photos" -v ./koalasift-data:/data "$IMAGE") >/dev/null || exit 1
for _ in $(seq 60); do curl -fs "http://127.0.0.1:$PORT/api/health" >/dev/null && break; sleep 1; done
docker run --rm --network host -e KS_URL="http://127.0.0.1:$PORT" -e KS_USER=demo -e KS_PASS=demo-pass-12345 \
  -v "$PWD/tests/ui:/work" -v "$PWD/data/screenshots:/out" koalasift-uitest:local python screenshots.py
rc=$?
docker rm -f "$NAME" >/dev/null
exit $rc
