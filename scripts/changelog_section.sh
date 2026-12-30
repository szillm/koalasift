#!/bin/sh
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
# Prints the section of CHANGELOG.md for one version (without its heading).
# usage: scripts/changelog_section.sh 0.5.0   - fails if the version has no section
set -eu
v="$1"
f="$(dirname "$0")/../CHANGELOG.md"
out="$(awk -v v="$v" '
  /^## \[/ { if (on) exit; if (index($0, "## [" v "]") == 1) { on = 1; next } }
  on { print }
' "$f")"
[ -n "$(printf '%s' "$out" | tr -d '[:space:]')" ] || { echo "no section for $v in CHANGELOG.md" >&2; exit 1; }
printf '%s\n' "$out"
