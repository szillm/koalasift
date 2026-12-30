#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Regression test for 0.10.1: large broken files must not break the overview or the list of
broken pictures (the replacement search used to read a whole broken video into memory).

A synthetic source on the simulated drive area (/media of the test instance) gets
- a broken "video" of 300 MB whose bytes are all non-zero (not decodable, so it is broken),
  plus a same-named copy in another folder (would be a replacement candidate),
- a broken picture of 300 MB as a sparse file (a real JPEG start, then a hole, one byte at the end).
Checks: scan works, /api/stats and /api/broken answer 200 quickly, candidates for the broken
files answer, the app container stays well below its memory limit. Against the TEST instance only.

  KS_URL=http://<ip>:8766 KS_PASS=<pw> python3 tests/e2e_bigfile.py
"""
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(__file__))
import e2e_test as E  # noqa: E402
from e2e_sources import q, root, wait_kind  # noqa: E402

check, req = E.check, E.req
NAME, DIR = "Grosse Dateien", "bigfiles"
SIZE = 300 * 1024 * 1024


def src():
    return next((s for s in req("GET", "/api/sources")["items"] if s["name"] == NAME), None)


def cleanup():
    s = src()
    if s:
        req("DELETE", f"/api/sources/{s['id']}")
    root(f"rm -rf /media/{DIR}")


def app_mem_mib():
    p = subprocess.run(["docker", "stats", "--no-stream", "--format", "{{.MemUsage}}", E.APP], capture_output=True, text=True)
    v = (p.stdout.split("/")[0] or "").strip()
    try:
        if v.endswith("GiB"):
            return float(v[:-3]) * 1024
        if v.endswith("MiB"):
            return float(v[:-3])
        if v.endswith("KiB"):
            return float(v[:-3]) / 1024
    except ValueError:
        pass
    return -1.0


def get(path):
    """GET with the logged-in session; returns (status, json) also for error answers."""
    r = urllib.request.Request(E.URL + path, headers={"X-KoalaSift": "1"})
    try:
        with E.opener.open(r, timeout=120) as resp:
            return resp.status, json.loads(resp.read() or b"null")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read() or b"null")
        except ValueError:
            return e.code, None


def main():
    code, _, _ = E.raw_post("/api/login", {"username": E.USER, "password": E.PASS}, use_jar=True)
    check("login", code == 200)
    cleanup()
    try:
        run()
    finally:
        cleanup()
    failed = [r for r in E.results if not r[1]]
    print(f"\n{len(E.results) - len(failed)}/{len(E.results)} checks passed")
    sys.exit(1 if failed else 0)


def run():
    jpg = next(f for f in E.files_in(f"{E.U}/Fotos/Handy") if f.get("integrity") == "ok")
    uid, gid = os.getuid(), os.getgid()
    root(" && ".join([
        f"mkdir -p /media/{DIR}/A /media/{DIR}/B /media/{DIR}/C",
        # broken video: all bytes non-zero, nothing decodable
        f"head -c {SIZE} /dev/zero | tr '\\000' '\\001' > /media/{DIR}/A/VID_20200101_120000.mp4",
        f"cp /media/{DIR}/A/VID_20200101_120000.mp4 /media/{DIR}/B/VID_20200101_120000.mp4",
        f"printf '\\002' | dd of=/media/{DIR}/B/VID_20200101_120000.mp4 bs=1 seek=1000 conv=notrunc 2>/dev/null",
        # broken picture: JPEG start of a real photo, then a hole (sparse), one byte at the end
        f'head -c 65536 "/library/{jpg["path"]}" > /media/{DIR}/C/{jpg["name"]}',
        f"truncate -s {SIZE} /media/{DIR}/C/{jpg['name']}",
        f"printf '\\001' | dd of=/media/{DIR}/C/{jpg['name']} bs=1 seek={SIZE - 1} conv=notrunc 2>/dev/null",
        f"chown -R {uid}:{gid} /media/{DIR}",
    ]))
    s = req("POST", "/api/sources", {"name": NAME, "kind": "folder", "path": f"/media/{DIR}", "role": "backup", "writable": False})
    check("source with large files added", s and s["online"], str(s)[:200])
    req("POST", "/api/jobs/list")
    wait_kind("list")
    req("POST", "/api/scan/start")
    j = wait_kind("scan")
    check("scan with 300 MB broken files done", j["status"] == "done", j.get("message"))
    files = req("GET", f"/api/files?folder={q(s['prefix'])}&recursive=true")["items"]
    check("large files in the index", len(files) == 3, str([(f["name"], f.get("integrity")) for f in files]))
    check("large files detected as broken", all(f.get("integrity") not in (None, "ok") for f in files),
          str([(f["name"], f.get("integrity")) for f in files]))

    mem0 = app_mem_mib()
    for path in ("/api/stats", "/api/broken?kind=all", "/api/broken?kind=with", "/api/broken?kind=without"):
        t0 = time.time()
        code, body = get(path)
        dt = time.time() - t0
        check(f"{path}: answers despite the large broken files", code == 200, f"{code} {str(body)[:200]}")
        check(f"{path}: within 30 s", dt < 30, f"{dt:.1f} s")
    for f in files:
        t0 = time.time()
        code, body = get(f"/api/broken/{f['id']}/candidates")
        check(f"candidates for {f['name']} answer", code in (200, 404), f"{code} {str(body)[:200]}")
    mem1 = app_mem_mib()
    check("app memory stays below 700 MiB", 0 < mem1 < 700, f"before {mem0:.0f} MiB, after {mem1:.0f} MiB")
    code, body = get("/api/health")
    check("app still healthy afterwards", code == 200, str(body)[:100])


if __name__ == "__main__":
    main()
