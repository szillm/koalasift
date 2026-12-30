#!/bin/bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
# Stops KoalaSift (macOS/Linux). Data in the folder "data" and your pictures stay untouched.
cd "$(dirname "$0")" || exit 1
export PATH="$PATH:/usr/local/bin:/opt/homebrew/bin:$HOME/.docker/bin:/Applications/Docker.app/Contents/Resources/bin"
if docker compose down; then
  echo "KoalaSift has stopped."
  sleep 3
else
  echo "Stopping failed. Is Docker Desktop running?"
  read -r -p "Press Enter to close ..." _
  exit 1
fi
