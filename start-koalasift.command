#!/bin/bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
# Starts KoalaSift with Docker Desktop and opens it in the browser (macOS; works on Linux too).
cd "$(dirname "$0")" || exit 1
export PATH="$PATH:/usr/local/bin:/opt/homebrew/bin:$HOME/.docker/bin:/Applications/Docker.app/Contents/Resources/bin"

pause_exit() { echo; read -r -p "Press Enter to close ..." _; exit "${1:-1}"; }

if ! command -v docker >/dev/null 2>&1; then
  echo "Docker Desktop is not installed. Please install it first: https://www.docker.com/products/docker-desktop/"
  pause_exit 1
fi

if ! docker info >/dev/null 2>&1; then
  echo "Starting Docker Desktop ..."
  open -a Docker 2>/dev/null
  for _ in $(seq 90); do docker info >/dev/null 2>&1 && break; sleep 2; done
  if ! docker info >/dev/null 2>&1; then
    echo "Docker Desktop does not respond. Please start Docker Desktop and try again."
    pause_exit 1
  fi
fi

placeholder() { grep -q '^KS_LIBRARY_HOST_PATH=/path/to/' .env; }
if [ ! -f .env ] || placeholder; then
  [ -f .env ] || cp .env.example .env
  echo
  echo "The settings file .env now opens."
  echo "Enter your picture folder at KS_LIBRARY_HOST_PATH, e.g. /Users/name/Pictures,"
  echo "save the file and then run this script again."
  if command -v open >/dev/null 2>&1; then open -e .env; else "${EDITOR:-nano}" .env; fi
  pause_exit 0
fi

PORT=$(grep -E '^KS_PORT=' .env | tail -n1 | cut -d= -f2 | tr -d "\"' \r")
PORT=${PORT:-8765}

echo "Starting KoalaSift ..."
docker compose up -d || { echo "Start failed, see the messages above."; pause_exit 1; }

echo "Waiting for KoalaSift to be ready ..."
for _ in $(seq 60); do
  if curl -fs -o /dev/null "http://localhost:$PORT/api/health"; then
    URL="http://localhost:$PORT/"
    if command -v open >/dev/null 2>&1; then open "$URL"; elif command -v xdg-open >/dev/null 2>&1; then xdg-open "$URL"; fi
    echo "KoalaSift is running: $URL  (stop it with stop-koalasift.command)"
    sleep 3
    exit 0
  fi
  sleep 2
done
echo "KoalaSift does not respond yet. Open http://localhost:$PORT/ in your browser in a moment."
pause_exit 1
