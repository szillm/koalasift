#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""0.17 storage: "Quelle entfernen" with data deletion, and the cleanup folder in a central place.

* purge: a source with pictures of its own is scanned, marked, then removed with "delete all data":
  no index row, decision, action, journal line, thumbnail or analysis result of it remains in the
  data folder; the files on the source are unchanged. Works for an unplugged drive too.
* central cleanup folder on ANOTHER drive (a tmpfs inside the test container, see
  tests/compose.test-ro.yaml): validation, dry run, copy + checksum, undo, moving the contents
  back, automatic emptying, and "delete the files KoalaSift put on the server" when purging.

Against the TEST instance only (synthetic copies of the test pictures below /media).
  KS_URL=http://<ip>:8766 KS_PASS=<pw> python3 tests/e2e_storage.py
"""
import datetime as dt
import hashlib
import json
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(__file__))
import e2e_test as E  # noqa: E402
from e2e_sources import MEDIA, q, root, wait_kind  # noqa: E402

check, req = E.check, E.req
TODAY = f"{dt.date.today():%Y-%m-%d}"
TMPFS = "/media/ks-tmpfs"          # another file system (tmpfs) inside the test container


def db(query, *args):
    """One value from index.db with state.db attached (read only, in the app container)."""
    py = ("import sqlite3,json,sys\n"
          "c=sqlite3.connect('file:/data/index/index.db?mode=ro',uri=True)\n"
          "c.execute(\"ATTACH 'file:/data/state/state.db?mode=ro' AS st\")\n"
          f"print(json.dumps(c.execute({query!r}, {list(args)!r}).fetchone()[0]))\n")
    p = subprocess.run(["docker", "exec", "-i", E.APP, "python", "-"], input=py, capture_output=True, text=True)
    try:
        return json.loads(p.stdout.strip())
    except ValueError:
        raise AssertionError(p.stderr[-300:])


def db_write(query, *args):
    py = ("import sqlite3\n"
          "c=sqlite3.connect('/data/index/index.db')\n"
          "c.execute(\"ATTACH '/data/state/state.db' AS st\")\n"
          f"c.execute({query!r}, {list(args)!r}); c.commit()\n")
    subprocess.run(["docker", "exec", "-i", "--user", "0", E.APP, "python", "-"], input=py, capture_output=True, text=True)


def host_tree(d):
    out = {}
    for dp, _, fn in os.walk(d):
        for f in fn:
            if f == ".koalasift-id":          # written when the source is added (drive id)
                continue
            p = os.path.join(dp, f)
            with open(p, "rb") as fh:
                out[os.path.relpath(p, d)] = hashlib.sha256(fh.read()).hexdigest()
    return out


def make_drive(name, n):
    """/media/<name> with n pictures of its own content (test photos + one extra byte)."""
    fotos = [f for f in E.files_in(f"{E.U}/Fotos/Handy") if f.get("integrity") == "ok"][:n]
    uid, gid = os.getuid(), os.getgid()
    cmds = [f"rm -rf /media/{name}", f"mkdir -p /media/{name}/DCIM"]
    for i, f in enumerate(fotos):
        cmds.append(f'cp -p "/library/{f["path"]}" "/media/{name}/DCIM/own_{i}.jpg" && printf "{name}-{i}" >> "/media/{name}/DCIM/own_{i}.jpg"')
    cmds += [f"chown -R {uid}:{gid} /media/{name}", f"chmod -R u+rwX,go+rX /media/{name}"]
    root(" && ".join(cmds))


def add_and_scan(name, label):
    s = req("POST", "/api/sources", {"name": label, "kind": "folder", "path": f"/media/{name}", "role": "original",
                                     "writable": True, "mode": "cleanup"})
    req("POST", "/api/jobs/list")
    wait_kind("list")
    req("POST", "/api/scan/start")
    wait_kind("scan")
    idle()
    items = req("GET", f"/api/files?folder={q(s['prefix'])}&recursive=true")["items"]
    return s, items


def idle(timeout=900):
    t0 = time.time()
    while time.time() - t0 < timeout:
        j = req("GET", "/api/jobs/current")["job"]
        if not j or j["status"] not in ("queued", "running", "paused"):
            return
        time.sleep(1)


def in_source(prefix):
    """SQL condition 'column belongs to this source' for the checks."""
    return f"(%s = '{prefix}' OR substr(%s, 1, {len(prefix) + 1}) = '{prefix}/')"


def purge_checks(s, items, label):
    pre = s["prefix"]
    shas = [f["sha256"] for f in items if f.get("sha256")]
    w = in_source(pre)
    rows = {
        "files": db(f"SELECT COUNT(*) FROM files WHERE {w % ('path', 'path')}"),
        "scope": db(f"SELECT COUNT(*) FROM scope WHERE {w % ('folder', 'folder')}"),
        "folder_stats": db(f"SELECT COUNT(*) FROM folder_stats WHERE {w % ('path', 'path')}"),
        "flags": db(f"SELECT COUNT(*) FROM st.file_flags WHERE {w % ('path', 'path')}"),
        "folders": db(f"SELECT COUNT(*) FROM st.folders WHERE {w % ('path', 'path')}"),
        "actions": db(f"SELECT COUNT(*) FROM st.actions WHERE {w % ('src', 'src')} OR {w % ('dst', 'dst')}"),
        "source": db("SELECT COUNT(*) FROM st.sources WHERE prefix=?", pre),
    }
    marks = ",".join("?" * len(shas))
    for t in ("ai_scan", "file_tags", "face_scan", "video_scan", "sensitive_scan", "st.album_items"):
        rows[t] = db(f"SELECT COUNT(*) FROM {t} WHERE sha IN ({marks})", *shas) if shas else 0
    check(f"{label}: no rows of the source left in index or state", all(v == 0 for v in rows.values()), rows)
    thumbs = root(" ; ".join(f"test -e /data/thumbs/{x[:2]}/{x}.webp && echo {x}" for x in shas)) if shas else ""
    check(f"{label}: thumbnails of its own contents deleted", not thumbs.strip(), thumbs[:200])
    jr = root(f"grep -l -F '\"{pre}/' /data/state/journal/*.jsonl 2>/dev/null")
    check(f"{label}: no journal line of the source left", not jr.strip(), jr)


def run_purge():
    make_drive("purge1", 3)
    before = host_tree(os.path.join(MEDIA, "purge1"))
    s, items = add_and_scan("purge1", "Fremde Platte")
    check("purge: source scanned, own pictures indexed", len(items) == 3, len(items))
    req("POST", "/api/actions/flag", {"ids": [items[0]["id"]], "flag": "keep", "on": True})
    r = req("POST", "/api/actions/remove", {"ids": [items[1]["id"]], "reason": "@manual", "source": "manual"})
    check("purge: a decision and an action exist for the source", r.get("batch_id") and db(
        "SELECT COUNT(*) FROM st.file_flags WHERE flag='keep' AND path=?", items[0]["path"]) == 1)
    req("POST", f"/api/batches/{r['batch_id']}/undo")
    plan = req("GET", f"/api/sources/{s['id']}/purge-plan")
    check("purge plan: counts before the confirmation", plan["files"] == 3 and plan["contents_only_here"] == 3
          and plan["actions"] >= 2 and plan["cache_files"] >= 3 and plan["backups"] >= 0, plan)
    r = req("DELETE", f"/api/sources/{s['id']}?purge=true", expect=400)
    check("purge: refused without confirmation", "detail" in r)
    r = req("DELETE", f"/api/sources/{s['id']}?purge=true&confirm=true")
    check("purge: done with summary", r["purged"] and r["files"] == 3 and r["contents"] == 3, r)
    purge_checks(s, items, "purge")
    check("purge: files on the source untouched", host_tree(os.path.join(MEDIA, "purge1")) == before)
    check("purge: source gone from the list", all(x["prefix"] != s["prefix"] for x in req("GET", "/api/sources")["items"]))

    # unplugged drive: works from the index alone
    make_drive("purge2", 1)
    s2, items2 = add_and_scan("purge2", "Abgezogen")
    root("rm -rf /media/purge2")             # the drive is gone (synthetic test copy)
    time.sleep(3)
    plan = req("GET", f"/api/sources/{s2['id']}/purge-plan")
    check("offline purge: plan works, drive marked offline", plan["files"] == 1 and plan["online"] is False, plan)
    req("DELETE", f"/api/sources/{s2['id']}?purge=true&confirm=true")
    purge_checks(s2, items2, "offline purge")
    root("rm -rf /media/purge1")


def run_central():
    make_drive("cdrive", 3)
    s, items = add_and_scan("cdrive", "Zentral Test")
    slug = s["prefix"].lstrip(":")
    root(f"mkdir -p {TMPFS}/trash && chown {os.getuid()}:{os.getgid()} {TMPFS}/trash")
    dev_src, dev_t = root(f"stat -c %d /media/cdrive"), root(f"stat -c %d {TMPFS}/trash")
    check("setup: central folder on another file system (tmpfs)", dev_src and dev_t and dev_src != dev_t, f"{dev_src} {dev_t}")
    for bad, why in (("/media/cdrive/DCIM", "inside a source"), ("/data", "data folder"), ("/etc", "outside the allowed areas"),
                     ("/media", "contains a source")):
        r = req("POST", "/api/cleanup/location", {"source": s["id"], "dir": bad}, expect=None)
        check(f"central cleanup folder refused: {why}", isinstance(r, dict) and r.get("detail"), str(r)[:200])
    r = req("POST", "/api/cleanup/location", {"source": s["id"], "dir": f"{TMPFS}/trash", "preview": True})
    check("location preview: nothing there yet, other drive noticed", r["preview"] and r["plan"][0]["files"] == 0
          and r["plan"][0]["same_drive"] is False, r)
    r = req("POST", "/api/cleanup/location", {"source": s["id"], "dir": f"{TMPFS}/trash"})
    check("location set for the source", r["changed"], r)
    loc = next(x for x in req("GET", "/api/cleanup/places")["sources"] if x["id"] == s["id"])
    check("source marked as differing, other drive", loc["cleanup_own"] and loc["cleanup_dir"] == f"{TMPFS}/trash"
          and loc["cleanup_same_drive"] is False, loc)
    v = items[0]
    sha0 = root(f'sha256sum "/media/cdrive/DCIM/{v["name"]}" | cut -d" " -f1')
    req("PUT", "/api/prefs", {"dry_run": True})
    r = req("POST", "/api/actions/remove", {"ids": [v["id"]], "reason": "@manual", "source": "manual"})
    check("dry run: nothing moved", root(f'test -e "/media/cdrive/DCIM/{v["name"]}" && echo y') == "y"
          and not root(f"find {TMPFS}/trash -type f"), str(r)[:200])
    req("PUT", "/api/prefs", {"dry_run": False})
    r = req("POST", "/api/actions/remove", {"ids": [v["id"]], "reason": "@manual", "source": "manual"})
    target = f"{TMPFS}/trash/{slug}/{TODAY}/DCIM/{v['name']}"
    check("remove: picture copied to the central folder on the other drive, checksum equal, original gone",
          root(f'sha256sum "{target}" | cut -d" " -f1') == sha0 and not root(f'test -e "/media/cdrive/DCIM/{v["name"]}" && echo y'),
          root(f"find {TMPFS}/trash -type f"))
    dirs = req("GET", "/api/cleanup")["items"]
    check("cleanup view lists the central folder of the source", any(d["library"] == "Zentral Test" and d["files"] == 1 for d in dirs), str(dirs)[:300])
    req("POST", f"/api/batches/{r['batch_id']}/undo")
    check("undo: back on the source from the other drive, unchanged",
          root(f'sha256sum "/media/cdrive/DCIM/{v["name"]}" | cut -d" " -f1') == sha0 and not root(f'test -e "{target}" && echo y'))
    # contents move back with the location
    r = req("POST", "/api/actions/remove", {"ids": [v["id"]], "reason": "@manual", "source": "manual"})
    bid = r["batch_id"]
    r = req("POST", "/api/cleanup/location", {"source": s["id"], "dir": None, "move": True})
    back = f"/media/cdrive/_KoalaSift-Cleanup/{TODAY}/DCIM/{v['name']}"
    check("location back to the default with 'move': file on the source again", r["changed"] and r["moved"] == 1
          and root(f'sha256sum "{back}" | cut -d" " -f1') == sha0, r)
    req("POST", f"/api/batches/{bid}/undo")
    check("undo after the location change still works", root(f'sha256sum "/media/cdrive/DCIM/{v["name"]}" | cut -d" " -f1') == sha0)
    # automatic emptying (journaled files only, never in the dry run)
    req("POST", "/api/cleanup/location", {"source": s["id"], "dir": f"{TMPFS}/trash"})
    r = req("POST", "/api/actions/remove", {"ids": [items[1]["id"]], "reason": "@manual", "source": "manual"})
    db_write("UPDATE st.actions SET ts=? WHERE batch_id=?", time.time() - 3 * 86400, r["batch_id"])
    root(f"mkdir -p {TMPFS}/trash/{slug}/{TODAY} && echo x > {TMPFS}/trash/{slug}/{TODAY}/foreign.txt")
    req("PUT", "/api/prefs", {"cleanup_keep_days": 2, "dry_run": True})
    e = req("POST", "/api/cleanup/expire")
    check("auto-empty: nothing while the dry run is on", e["cleanup"] == 0)
    req("PUT", "/api/prefs", {"dry_run": False})
    e = req("POST", "/api/cleanup/expire")
    gone = f"{TMPFS}/trash/{slug}/{TODAY}/DCIM/{items[1]['name']}"
    check("auto-empty after 2 days: the journaled picture deleted, a foreign file stays", e["cleanup"] == 1
          and not root(f'test -e "{gone}" && echo y') and root(f"test -e {TMPFS}/trash/{slug}/{TODAY}/foreign.txt && echo y") == "y", e)
    req("PUT", "/api/prefs", {"cleanup_keep_days": 0})
    # purge with the files KoalaSift put on the server
    req("POST", "/api/actions/remove", {"ids": [items[2]["id"]], "reason": "@manual", "source": "manual"})
    plan = req("GET", f"/api/sources/{s['id']}/purge-plan")
    check("purge plan: files in the central folder offered", plan["central_files"] == 1, plan)
    r = req("DELETE", f"/api/sources/{s['id']}?purge=true&confirm=true&central=true")
    check("purge with central files: KoalaSift's copy on the server deleted, foreign file kept", r["central_files"] == 1
          and not root(f'find {TMPFS}/trash -name "{items[2]["name"]}"')
          and root(f"test -e {TMPFS}/trash/{slug}/{TODAY}/foreign.txt && echo y") == "y", r)
    check("purge: the picture still on the source untouched", root("ls /media/cdrive/DCIM | wc -l") == "1"
          and root(f'sha256sum "/media/cdrive/DCIM/{v["name"]}" | cut -d" " -f1') == sha0)
    root(f"rm -rf /media/cdrive {TMPFS}/trash")


def main():
    code, _, _ = E.raw_post("/api/login", {"username": E.USER, "password": E.PASS}, use_jar=True)
    check("login", code == 200)
    req("PUT", "/api/prefs", {"dry_run": False, "first_write_ack": True})
    for x in req("GET", "/api/sources")["items"]:          # leftovers of an interrupted run
        if x["name"] in ("Fremde Platte", "Abgezogen", "Zentral Test"):
            req("DELETE", f"/api/sources/{x['id']}?purge=true&confirm=true")
    root(f"rm -rf /media/purge1 /media/purge2 /media/cdrive {TMPFS}/trash")
    try:
        idle()
        run_purge()
        run_central()
    finally:
        req("PUT", "/api/prefs", {"dry_run": True, "cleanup_keep_days": 0})
    failed = [r for r in E.results if not r[1]]
    print(f"\n{len(E.results) - len(failed)}/{len(E.results)} checks passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
