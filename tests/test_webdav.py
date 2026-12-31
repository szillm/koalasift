#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""WebDAV client against the local test server (both in this process' machine, synthetic files):
URL checks, listing, folder walk, resumed download, upload with verification (never overwrite),
MOVE without overwriting, wrong password, the password never in repr or errors.

  python3 tests/test_webdav.py
"""
import os
import subprocess
import sys
import tempfile
import time

os.environ.setdefault("KS_SECRET_KEY", "test-secret-" + "x" * 20)
os.environ.setdefault("KS_DATA_DIR", tempfile.mkdtemp(prefix="ks-test-"))
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "backend"))

from koalasift import webdav as W  # noqa: E402
from koalasift.i18n import render  # noqa: E402

results = []


def check(name, cond, detail=""):
    results.append((name, bool(cond)))
    print(("PASS " if cond else "FAIL ") + name + (f"  ({detail})" if detail and not cond else ""), flush=True)


root = tempfile.mkdtemp(prefix="ks-dav-")
os.makedirs(os.path.join(root, "dav/Fotos/2023 Sommer"))
os.makedirs(os.path.join(root, "dav/Fotos/leer"))
blob = os.urandom(300_000)
with open(os.path.join(root, "dav/Fotos/2023 Sommer/bild ä 1.jpg"), "wb") as f:
    f.write(blob)
with open(os.path.join(root, "dav/Fotos/top.jpg"), "wb") as f:
    f.write(b"x" * 1234)
PW = "pw-geheim-42"
port = 18799
srv = subprocess.Popen([sys.executable, os.path.join(HERE, "webdav_server.py"), root, str(port), "u", PW])
time.sleep(0.8)
try:
    for bad in ("ftp://h/x", "http://user:pw@h/x", "nohost", ""):
        try:
            W.check_url(bad)
            check(f"bad URL refused: {bad!r}", False)
        except W.DavError:
            check(f"bad URL refused: {bad!r}", True)
    c = W.Client(f"http://127.0.0.1:{port}/dav/Fotos", "u", PW)
    check("password not in repr", PW not in repr(c))
    check("connection test", c.test()["ok"])
    top = c.propfind("", 1)
    check("listing depth 1", {e["rel"] for e in top} == {"", "2023 Sommer", "leer", "top.jpg"}, str([e["rel"] for e in top]))
    allw = c.walk("")
    f1 = next((e for e in allw if e["rel"] == "2023 Sommer/bild ä 1.jpg"), None)
    check("walk with special characters and spaces", f1 is not None and f1["size"] == len(blob) and f1["mtime"] > 0)
    dst = os.path.join(tempfile.mkdtemp(), "m", "b.jpg")
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    with open(dst + ".part", "wb") as f:
        f.write(blob[:100_000])
    c.download("2023 Sommer/bild ä 1.jpg", dst, len(blob))
    check("download resumed from .part (Range)", open(dst, "rb").read() == blob and not os.path.exists(dst + ".part"))
    up = os.path.join(tempfile.mkdtemp(), "u.jpg")
    with open(up, "wb") as f:
        f.write(os.urandom(50_000))
    c.upload(up, "Export/Album 1/u.jpg")
    check("upload into new folders, verified", open(os.path.join(root, "dav/Fotos/Export/Album 1/u.jpg"), "rb").read() == open(up, "rb").read())
    try:
        c.upload(up, "Export/Album 1/u.jpg")
        check("upload never overwrites", False)
    except FileExistsError:
        check("upload never overwrites", True)
    c.move("top.jpg", "_KoalaSift-Cleanup/2026/top.jpg")
    check("MOVE into a new folder", os.path.exists(os.path.join(root, "dav/Fotos/_KoalaSift-Cleanup/2026/top.jpg")))
    with open(os.path.join(root, "dav/Fotos/top.jpg"), "wb") as f:
        f.write(b"other")
    try:
        c.move("top.jpg", "_KoalaSift-Cleanup/2026/top.jpg")
        check("MOVE never overwrites", False)
    except W.DavError:
        check("MOVE never overwrites", open(os.path.join(root, "dav/Fotos/_KoalaSift-Cleanup/2026/top.jpg"), "rb").read() == b"x" * 1234)
    try:
        W.Client(f"http://127.0.0.1:{port}/dav/Fotos", "u", "wrong").test()
        check("wrong password refused", False)
    except W.DavError as e:
        check("wrong password refused, password not in the message", "401" in render(str(e)) and "wrong" not in render(str(e)))
    try:
        W.Client("http://127.0.0.1:1/x", "u", PW, timeout=3).test()
        check("unreachable server: clear error", False)
    except W.DavError as e:
        check("unreachable server: clear error", PW not in render(str(e)))
    check("missing path: exists() is False", not c.exists("nope.jpg") and c.exists("top.jpg"))
finally:
    srv.terminate()

failed = [r for r in results if not r[1]]
print(f"\n{len(results) - failed.__len__()}/{len(results)} checks passed")
sys.exit(1 if failed else 0)
