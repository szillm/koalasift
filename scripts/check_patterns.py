#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Scan repository files for things that must never be published.

  python3 scripts/check_patterns.py [FILE ...]      (default: all files tracked by git)

Findings (exit code 1):
  - IPv4 addresses from private ranges (10.x, 172.16-31.x, 192.168.x) other than the
    documentation examples 192.168.1.x, 10.0.0.x and Docker's 172.17.0.1
  - e-mail addresses other than noreply / example addresses
  - absolute home paths of real users (/home/<name>/, /Users/<name>/, C:\\Users\\<name>\\)
    other than placeholders such as /home/user/ or /home/<user>/
  - binary files other than the logo/brand folder, fonts and docs/screenshots
Used by the GitHub Actions check (.github/workflows/check.yml) and by local git hooks.
"""
from __future__ import annotations

import fnmatch
import os
import re
import subprocess
import sys

BINARY_OK = ["frontend/public/brand/*", "frontend/public/brand/**", "docs/screenshots/*.png", "*.woff2", "*.woff"]
IP_RX = re.compile(r"(?<![\d.])(?:10\.\d{1,3}|172\.(?:1[6-9]|2\d|3[01])|192\.168)\.\d{1,3}\.\d{1,3}(?![\d.])")
IP_OK = re.compile(r"^(192\.168\.1\.\d+|10\.0\.0\.\d+|172\.17\.0\.1)$")
MAIL_RX = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)*\.[a-z]{2,}", re.I)
MAIL_OK = re.compile(r"(noreply|no-reply|example\.(com|org|net)|users\.noreply\.github\.com)", re.I)
HOME_RX = re.compile(r"(?:/home/|/Users/|[A-Za-z]:\\\\?Users\\\\?)([A-Za-z0-9._-]+)")
HOME_OK = {"user", "username", "you", "me", "runner", "node", "app", "koalasift", "your-user", "yourname", "name"}
SKIP_TEXT = ["frontend/package-lock.json"]          # package hashes and versions only


def tracked() -> list[str]:
    out = subprocess.run(["git", "ls-files", "-z"], capture_output=True, check=True).stdout
    return [p for p in out.decode().split("\0") if p]


def is_text(data: bytes) -> bool:
    if b"\0" in data[:8192]:
        return False
    try:
        data.decode("utf-8")
        return True
    except UnicodeDecodeError:
        return False


def allowed_binary(path: str) -> bool:
    return any(fnmatch.fnmatch(path, p) for p in BINARY_OK)


def scan(path: str, data: bytes) -> list[str]:
    hits = []
    if not is_text(data):
        if not allowed_binary(path):
            hits.append(f"{path}: binary file not allowed")
        return hits
    if path in SKIP_TEXT:
        return hits
    for i, line in enumerate(data.decode("utf-8").splitlines(), 1):
        for m in IP_RX.findall(line):
            if not IP_OK.match(m):
                hits.append(f"{path}:{i}: private IP address {m}")
        for m in MAIL_RX.findall(line):
            if not MAIL_OK.search(m) and not re.search(r"\.(svelte|js|css|py|json|png|svg)$", m):
                hits.append(f"{path}:{i}: e-mail address {m}")
        for m in HOME_RX.findall(line):
            if m.lower() not in HOME_OK and not m.startswith(("<", "$", "{")):
                hits.append(f"{path}:{i}: absolute home path of user {m!r}")
    return hits


def main(argv: list[str]) -> int:
    files = argv or tracked()
    hits = []
    for f in files:
        if not os.path.isfile(f) or os.path.islink(f):
            continue
        with open(f, "rb") as fh:
            hits += scan(f, fh.read())
    for h in hits:
        print(h)
    print(f"check_patterns: {len(files)} files, {len(hits)} findings")
    return 1 if hits else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
