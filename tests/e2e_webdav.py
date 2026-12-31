#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""WebDAV as source and export target on the TEST instance, against the local test server
(tests/webdav_server.py, started here) with copies of the synthetic test pictures.

Connection test (wrong password refused), source with encrypted login (the password is never
in an answer or in the log), default mode "Bewahren & Sortieren", folder tree and amount of data
before the first scan, scan of the mirror, an interrupted download is continued, a file removed
on the server disappears from the index (nothing deleted on the server), no move in the archive
mode, MOVE into the cleanup folder in the mode "Aufräumen" with journal and undo, album export
into a WebDAV folder (upload verified, unchanged on the next run). Everything is removed again.

  KS_URL=http://<ip>:8766 KS_PASS=<pw> python3 tests/e2e_webdav.py
"""
import glob
import hashlib
import os
import secrets
import shutil
import subprocess
import sys
import time
import urllib.parse

sys.path.insert(0, os.path.dirname(__file__))
import e2e_test as E  # noqa: E402

check, req, sh = E.check, E.req, E.sh
HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "..", "data")
DROOT = os.path.join(DATA, "webdav-test")
PORT = int(os.environ.get("KS_DAV_PORT", "8798"))
HOST = os.environ.get("KS_MOCK_HOST") or urllib.parse.urlsplit(E.URL).hostname
URL = f"http://{HOST}:{PORT}/remote.php/dav/files/davtest/Fotos"
USER = "davtest"
PW = "dav-" + secrets.token_hex(8)


def sha_file(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def dav(method, path, **kw):
    import base64
    import urllib.request
    r = urllib.request.Request(f"http://{HOST}:{PORT}{path}", method=method,
                               headers={"Authorization": "Basic " + base64.b64encode(f"{USER}:{PW}".encode()).decode()}, **kw)
    with urllib.request.urlopen(r, timeout=20) as resp:
        return resp.read()


def scan():
    req("POST", "/api/scan/start", {})
    return E.wait_job()


def main():
    code, _, _ = E.raw_post("/api/login", {"username": E.USER, "password": E.PASS}, use_jar=True)
    check("login", code == 200)
    shutil.rmtree(DROOT, ignore_errors=True)
    base = os.path.join(DROOT, "remote.php/dav/files/davtest/Fotos")
    os.makedirs(os.path.join(base, "2023"))
    os.makedirs(os.path.join(base, "Videos"))
    os.makedirs(os.path.join(DROOT, "remote.php/dav/files/davtest/Export"))
    jpgs = sorted(p for p in glob.glob(os.path.join(DATA, "synth/root/**/*.jpg"), recursive=True)
                  if os.path.getsize(p) > 20000 and "WA" not in os.path.basename(p))[:6]
    vids = sorted(glob.glob(os.path.join(DATA, "synth/root/**/*.mp4"), recursive=True))[:1]
    for i, p in enumerate(jpgs):
        shutil.copy2(p, os.path.join(base, "2023", f"dav_{i:02d}.jpg"))
    for p in vids:
        shutil.copy2(p, os.path.join(base, "Videos", "dav_clip.mp4"))
    srv = subprocess.Popen([sys.executable, os.path.join(HERE, "webdav_server.py"), DROOT, str(PORT), USER, PW],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(1)
    old_export = req("GET", "/api/album-export")["config"]
    sid, aid = None, None
    try:
        sid, aid = run(base, jpgs, vids)
    finally:
        req("PUT", "/api/prefs", {"dry_run": True})
        if aid:
            req("DELETE", f"/api/albums/{aid}")
        if old_export.get("path") and old_export.get("target") != "webdav":
            req("PUT", "/api/album-export", {"target": "folder", "path": old_export["path"]}, expect=None)
        else:
            req("PUT", "/api/album-export", {"target": "folder"}, expect=None)
        if sid:
            req("DELETE", f"/api/sources/{sid}", expect=None)
            check("source removed: KoalaSift's mirror deleted, server files kept",
                  not sh(E.APP, "ls /data/webdav-cache 2>/dev/null | grep -i dav-test")
                  and os.path.isdir(os.path.join(base, "2023")))
        srv.terminate()
        shutil.rmtree(DROOT, ignore_errors=True)
    failed = [r for r in E.results if not r[1]]
    print(f"\n{len(E.results) - len(failed)}/{len(E.results)} checks passed")
    sys.exit(1 if failed else 0)


def run(base, jpgs, vids):
    check("synthetic test pictures copied to the WebDAV server", len(jpgs) == 6, str(len(jpgs)))
    r = req("POST", "/api/sources/webdav/test", {"url": URL, "user": USER, "password": "wrong"}, expect=400)
    check("connection test: wrong password refused", r is not None)
    req("POST", "/api/sources/webdav/test", {"url": "ftp://x/y", "user": USER, "password": PW}, expect=400)
    r = req("POST", "/api/sources/webdav/test", {"url": URL, "user": USER, "password": PW})
    check("connection test ok", r["ok"] and r["folders"] == 2, str(r))
    s = req("POST", "/api/sources", {"kind": "webdav", "name": "DAV Test", "url": URL, "user": USER, "password": PW})
    sid = s["id"]
    check("new WebDAV source: mode 'Bewahren & Sortieren'", s["mode"] == "preserve" and s["kind"] == "webdav", str(s.get("mode")))
    check("login stored, password never in the answer", s["has_password"] and s["user"] == USER and PW not in str(s))
    allsrc = req("GET", "/api/sources")
    check("password not in the source list", PW not in str(allsrc))
    check("amount of data before the first scan", s["webdav"].get("files") == len(jpgs) + len(vids) and s["webdav"]["bytes"] > 0, str(s["webdav"]))
    li = req("POST", f"/api/sources/{sid}/webdav/list")
    check("list again: files, bytes, cache limit", li["files"] == len(jpgs) + len(vids) and li["cache_gb"] > 0, str(li))
    prefix = s["prefix"]
    # interrupted download: the next scan continues it
    dav("POST", "/__ctl/break?bytes=3000")
    j = scan()
    check("scan with WebDAV source done", j["status"] == "done", str(j.get("message")))
    files = [f for f in req("GET", "/api/review?unreviewed=0&limit=100000")["items"] if f["path"].startswith(prefix + "/")]
    check("interrupted download is missing after the first scan", len(files) == len(jpgs) + len(vids) - 1, str(len(files)))
    j = scan()
    files = [f for f in req("GET", "/api/review?unreviewed=0&limit=100000")["items"] if f["path"].startswith(prefix + "/")]
    check("next scan: download continued, all files in the index", len(files) == len(jpgs) + len(vids), str(len(files)))
    by = {f["name"]: f for f in files}
    check("mirror = server bytes (hash)", by.get("dav_00.jpg", {}).get("sha256") == sha_file(jpgs[0]))
    check("video from WebDAV analysed", "dav_clip.mp4" in by or not vids)
    logs = subprocess.run(["docker", "logs", E.APP], capture_output=True, text=True)
    wlogs = subprocess.run(["docker", "logs", E.APP.replace("-app-", "-worker-")], capture_output=True, text=True)
    check("password never in the logs", PW not in logs.stdout + logs.stderr + wlogs.stdout + wlogs.stderr)
    # removed on the server -> missing in the index, nothing deleted there by KoalaSift
    os.unlink(os.path.join(base, "2023", "dav_05.jpg"))
    scan()
    names = {f["name"] for f in req("GET", "/api/review?unreviewed=0&limit=100000")["items"] if f["path"].startswith(prefix + "/")}
    check("file removed on the server: gone from the index", "dav_05.jpg" not in names and "dav_04.jpg" in names)
    # archive mode: no move
    req("PUT", "/api/prefs", {"dry_run": False, "first_write_ack": True})
    f1 = by["dav_01.jpg"]
    r = req("POST", "/api/actions/remove", {"ids": [f1["id"]]})
    check("'Bewahren & Sortieren': nothing moved on the server", not r["done"] and os.path.exists(os.path.join(base, "2023", "dav_01.jpg")), str(r)[:200])
    req("POST", "/api/bins/put", {"ids": [f1["id"]], "bin": None})
    # cleanup mode: MOVE on the server, journal, undo
    req("PUT", f"/api/sources/{sid}", {"mode": "cleanup"})
    r = req("POST", "/api/actions/remove", {"ids": [f1["id"]]})
    moved = glob.glob(os.path.join(base, "_KoalaSift-Cleanup", "**", "dav_01.jpg"), recursive=True)
    check("'Aufräumen': MOVE into the cleanup folder on the server", r["done"] and moved
          and not os.path.exists(os.path.join(base, "2023", "dav_01.jpg")), str(r)[:300])
    acts = req("GET", "/api/actions?limit=20")["items"]
    a = next((x for x in acts if x["kind"] == "move" and x["src"].endswith("dav_01.jpg")), None)
    check("journal entry for the move", a is not None)
    if a:
        req("POST", f"/api/actions/{a['id']}/undo", {})
        check("undo: back in place on the server", os.path.exists(os.path.join(base, "2023", "dav_01.jpg")) and not
              glob.glob(os.path.join(base, "_KoalaSift-Cleanup", "**", "dav_01.jpg"), recursive=True))
    req("PUT", f"/api/sources/{sid}", {"mode": "preserve"})
    req("PUT", "/api/prefs", {"dry_run": True})
    # album export into a WebDAV folder
    exp_url = URL.rsplit("/", 1)[0] + "/Export"
    req("PUT", "/api/album-export", {"target": "webdav", "webdav_url": exp_url, "webdav_user": USER, "webdav_password": "bad"}, expect=400)
    cfg = req("PUT", "/api/album-export", {"target": "webdav", "webdav_url": exp_url, "webdav_user": USER, "webdav_password": PW, "sub": ""})
    check("export target WebDAV saved (password not shown)", cfg["target"] == "webdav" and cfg["has_password"] and PW not in str(cfg))
    al = req("POST", "/api/albums", {"name": "DAV Export", "ids": [by["dav_02.jpg"]["id"], by["dav_03.jpg"]["id"]]})
    aid = al["id"]
    plan = req("POST", "/api/album-export/preview", {"albums": [aid]})
    check("export preview for WebDAV", plan["counts"]["new"] == 2 and plan["free"] is None, str(plan["counts"]))
    req("PUT", "/api/prefs", {"dry_run": False, "first_write_ack": True})
    r = req("POST", "/api/album-export/run", {"albums": [aid]})
    req("PUT", "/api/prefs", {"dry_run": True})
    ex = os.path.join(DROOT, "remote.php/dav/files/davtest/Export", plan["albums"][0]["folder"])
    got = sorted(os.listdir(ex)) if os.path.isdir(ex) else []
    check("export uploaded and verified", r["copied"] == 2 and not r["errors"] and got == ["dav_02.jpg", "dav_03.jpg"], str((r, got))[:300])
    check("uploaded bytes = original", got and sha_file(os.path.join(ex, "dav_02.jpg")) == sha_file(jpgs[2]))
    plan = req("POST", "/api/album-export/preview", {"albums": [aid]})
    check("next export: nothing new (server listing)", plan["counts"]["new"] == 0 and plan["counts"]["unchanged"] == 2, str(plan["counts"]))
    check("staging folder empty after the upload", not sh(E.APP, "find /data/webdav-out -type f 2>/dev/null | head -1"))
    return sid, aid


if __name__ == "__main__":
    main()
