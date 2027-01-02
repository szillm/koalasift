#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Several sources ("Bibliotheken"): the Nextcloud test copy plus a general test folder on a
simulated drive. Cross-source duplicates and replacement, owners, occ only for Nextcloud,
source offline / online again under another path, read-only source, paths outside the
allowed areas refused, source filter. Against the TEST instance, never against real data.

The test instance needs compose.drives.yaml with KS_MEDIA_HOST_PATH=./data/testmedia and
KS_ALLOWED_ROOTS=/library,/mnt,/media (see data/logs/fullrun.sh).

  KS_URL=http://<ip>:8766 KS_PASS=<pw> python3 tests/e2e_sources.py [--keep | --cleanup]
  --keep: leave the second source in place (for the UI test), --cleanup: only remove it.
"""
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.parse

sys.path.insert(0, os.path.dirname(__file__))
import e2e_test as E  # noqa: E402

check, req = E.check, E.req
HERE = os.path.dirname(os.path.abspath(__file__))
MEDIA = os.path.join(HERE, "..", "data", "testmedia")          # = /media in the container
OFF = os.path.join(HERE, "..", "data", "testmedia-off")         # outside every allowed area
NAME = "USB Test"


def root(cmd):
    p = subprocess.run(["docker", "exec", "--user", "0", E.APP, "sh", "-c", cmd], capture_output=True, text=True)
    return p.stdout.strip()


def q(s):
    return urllib.parse.quote(s, safe="")


def wait_kind(kind, timeout=1800):
    t0 = time.time()
    time.sleep(1)
    while time.time() - t0 < timeout:
        j = req("GET", f"/api/jobs/current?kind={kind}")["job"]
        if j and j["kind"] == kind and j["status"] in ("done", "cancelled", "error", "interrupted"):
            return j
        time.sleep(1)
    raise AssertionError("timeout " + kind)


def src():
    return next((s for s in req("GET", "/api/sources")["items"] if s["name"] == NAME), None)


def cdir(prefix):
    """Name of the cleanup folder of a source (legacy name if it already exists there)."""
    return next(x for x in req("GET", "/api/sources")["items"] if x["prefix"] == prefix)["cleanup_dirname"]


def settle():
    time.sleep(2.5)                     # online state is cached for 2 s


def wait_src(cond, timeout=40):
    """An unplugged source is looked for at most every 15 s: poll until cond(source) holds."""
    t0 = time.time()
    while True:
        so = src()
        if cond(so) or time.time() - t0 > timeout:
            return so
        time.sleep(2)


def cleanup():
    s = src()
    if s:
        req("DELETE", f"/api/sources/{s['id']}")
    root("rm -rf /media/usb1 /media/usb-renamed")
    for d in (os.path.join(OFF, "usb1"), os.path.join(MEDIA, "usb1"), os.path.join(MEDIA, "usb-renamed")):
        if os.path.isdir(d):
            shutil.rmtree(d, ignore_errors=True)


def main():
    code, _, _ = E.raw_post("/api/login", {"username": E.USER, "password": E.PASS}, use_jar=True)
    check("login", code == 200)
    if "--cleanup" in sys.argv:
        cleanup()
        check("second source removed again", src() is None)
        return finish()
    cleanup()
    req("PUT", "/api/prefs", {"dry_run": False, "first_write_ack": True})
    try:
        run()
    finally:
        req("PUT", "/api/prefs", {"dry_run": True})
        if "--keep" not in sys.argv:
            cleanup()
    finish()


def finish():
    failed = [r for r in E.results if not r[1]]
    print(f"\n{len(E.results) - len(failed)}/{len(E.results)} checks passed")
    sys.exit(1 if failed else 0)


def run():
    # ---- the earlier fixed library is the first source, index unchanged
    first = req("GET", "/api/sources")
    items = first["items"]
    check("migration: the Nextcloud test copy is the first source",
          len(items) == 1 and items[0]["prefix"] == E.U and items[0]["kind"] == "nextcloud" and items[0]["online"], str(items)[:300])
    check("migration: index and decisions kept (files still counted for the source)", items[0]["files"] > 100, str(items[0]["files"]))
    check("allowed areas from KS_ALLOWED_ROOTS", first["allowed_roots"] == ["/library", "/mnt", "/media"], str(first["allowed_roots"]))

    # ---- only allowed areas, no system folders, no overlap
    top = req("GET", "/api/fs/browse")
    check("browser: shows the allowed areas", [d["path"] for d in top["dirs"]] == ["/library", "/mnt", "/media"])
    for bad in ("/etc", "/data", "/app", "/", "/media/../etc", "/proc/self"):
        r = req("GET", f"/api/fs/browse?path={q(bad)}", expect=None)
        check(f"browser: {bad} refused", isinstance(r, dict) and "außerhalb" in str(r.get("detail", "")), str(r)[:120])
    r = req("POST", "/api/sources", {"name": "Systemordner", "kind": "folder", "path": "/etc"}, expect=403)
    check("source outside the allowed areas refused", "außerhalb" in r["detail"], r["detail"])
    root("ln -sfn /etc /media/escape")
    r = req("POST", "/api/sources", {"name": "Symlink", "kind": "folder", "path": "/media/escape"}, expect=403)
    check("symlink out of an allowed area refused", "außerhalb" in r["detail"], r["detail"])
    root("rm -f /media/escape")
    r = req("POST", "/api/sources", {"name": "Teil", "kind": "folder", "path": f"/library/{E.U}/Fotos"}, expect=400)
    check("source overlapping another one refused", "Überschneidet" in r["detail"], r["detail"])

    # ---- simulated drive: exact copies of three photos and a healthy copy of a broken image
    fotos = [f for f in E.files_in(f"{E.U}/Fotos/Handy") if f.get("integrity") == "ok"][:3]
    broken = [b for b in req("GET", "/api/broken?kind=with")["items"] if b["best"]]
    b = broken[0]
    cand = b["best"]
    uid, gid = os.getuid(), os.getgid()
    cmds = ["mkdir -p /media/usb1/DCIM /media/usb1/Sicherung"]
    cmds += [f'cp -p "/library/{f["path"]}" "/media/usb1/DCIM/"' for f in fotos]
    cmds += [f'cp -p "/library/{cand["path"]}" "/media/usb1/Sicherung/copy_{cand["name"]}"',
             f"chown -R {uid}:{gid} /media/usb1", "chmod -R u+rwX,go+rX /media/usb1"]
    root(" && ".join(cmds))
    check("test drive prepared", len(os.listdir(os.path.join(MEDIA, "usb1", "DCIM"))) == 3)

    browse = req("GET", "/api/fs/browse?path=/media")
    check("browser: sub folders of an allowed area", "usb1" in [d["name"] for d in browse["dirs"]], str(browse)[:200])
    s = req("POST", "/api/sources", {"name": NAME, "kind": "folder", "path": "/media/usb1", "role": "backup", "writable": True})
    check("second source added (general folder, role Sicherung)", s["prefix"].startswith(":") and s["online"] and s["role"] == "backup", str(s))
    idf = os.path.join(MEDIA, "usb1", ".koalasift-id")
    check("id file written for recognition", os.path.isfile(idf) and json.load(open(idf))["id"], idf)
    check("id file belongs to the drive's owner", os.stat(idf).st_uid == uid, str(os.stat(idf).st_uid))
    r = req("POST", "/api/sources", {"name": NAME.lower(), "kind": "folder", "path": "/media"}, expect=400)
    check("same name twice refused", "Namen" in r["detail"] or "Überschneidet" in r["detail"], r["detail"])
    P = s["prefix"]
    me = req("GET", "/api/me")
    check("/api/me lists both sources", [x["name"] for x in me["libraries"]] == [E.U.split("/")[0], NAME], str(me["libraries"]))

    # ---- read in (the user starts it; here the test does)
    req("POST", "/api/jobs/list")
    wait_kind("list")
    tree = req("GET", "/api/tree")["items"]
    check("folder tree: the new source as root with its name", any(t["path"] == P and t["source"] == NAME and t["online"] for t in tree),
          str([(t["path"], t["source"], t["online"]) for t in tree]))
    req("POST", "/api/scan/start")
    j = wait_kind("scan")
    check("scan of both sources done", j["status"] == "done", j.get("message"))
    usb = req("GET", f"/api/files?folder={q(P)}&recursive=true")["items"]
    check("files of the drive in the index", len(usb) == 4, str([u["path"] for u in usb]))
    check("folders of the new source get its default role", all(u.get("role") in (None, "backup") for u in usb), str({u.get("role") for u in usb}))

    # ---- duplicates and replacement across sources
    groups = req("GET", "/api/dupes?mode=exact&limit=500")["groups"]
    cross = [g for g in groups if any(i["path"].startswith(P + "/") for i in g["items"]) and any(i["path"].startswith(E.U + "/") for i in g["items"])]
    check("exact duplicates found across sources", len(cross) >= 3, str(len(cross)))
    fg = req("GET", f"/api/dupes?mode=exact&limit=500&src={q(P)}")
    check("filter by source: duplicate groups with a picture on the drive", fg["total"] >= 3
          and all(any(i["path"].startswith(P + "/") for i in g["items"]) for g in fg["groups"]), str(fg["total"]))
    rv = req("GET", f"/api/review?src={q(P)}")["items"]
    check("filter by source: click-through only pictures of the drive", rv and all(i["path"].startswith(P + "/") for i in rv), str(len(rv)))
    rv_all = req("GET", "/api/review")["items"]
    check("without filter: pictures of both sources", any(i["path"].startswith(P + "/") for i in rv_all) and any(i["path"].startswith(E.U) for i in rv_all))
    copy = next(u for u in usb if u["path"].startswith(P + "/Sicherung/"))
    cands = req("GET", f"/api/broken/{b['id']}/candidates")["candidates"]
    check("replacement search finds the copy on the other drive", any(c["id"] == copy["id"] for c in cands), str([c["path"] for c in cands])[:300])

    req("POST", "/api/occ/clear")
    before = E.stat(b["path"])
    r = req("POST", "/api/actions/replace", {"broken_id": b["id"], "candidate_id": copy["id"], "confirm_unsure": True})
    after = req("GET", f"/api/file/{b['id']}")
    check("replace across drives: content of the copy at the original place", after["sha256"] == copy["sha256"], str(r)[:200])
    check("replace across drives: the copy stays on the drive (copied, not moved)",
          os.path.isfile(os.path.join(MEDIA, "usb1", "Sicherung", f"copy_{cand['name']}")))
    kept = next((i for g in req("GET", "/api/cleanup/replaced")["groups"] for i in g["items"] if i["path"] == b["path"]), None)
    moved = f"{E.U}/{kept['where']}" if kept else ""
    check("replace across drives: broken original kept in .koalasift/replaced of its own source",
          moved.startswith(f"{E.U}/.koalasift/replaced/") and E.stat(moved) != "", moved)
    check("replace across drives: owner and mode of the Nextcloud file kept (33:0)",
          E.stat(b["path"]).split(":")[:2] == ["33", "0"] and E.stat(b["path"]).split(":")[2] == before.split(":")[2], E.stat(b["path"]))
    occ = req("GET", "/api/occ")
    check("occ command only for Nextcloud paths", occ["paths"] and all(p.startswith(E.U) for p in occ["paths"]), str(occ["paths"]))
    acts = req("GET", "/api/actions?limit=5")["items"]
    rep = next(a for a in acts if a["kind"] == "replace" and a["status"] == "done")
    req("POST", f"/api/actions/{rep['id']}/undo")
    check("undo of the cross-drive replacement", req("GET", f"/api/file/{b['id']}")["sha256"] == b["sha256"])

    # ---- remove on the drive: _Aufräumen on the same drive, owner of the neighbours, no occ
    req("POST", "/api/occ/clear")
    victim = next(u for u in usb if u["path"].startswith(P + "/DCIM/"))
    r = req("POST", "/api/actions/remove", {"ids": [victim["id"]], "reason": "e2e sources"})
    dst = os.path.join(MEDIA, "usb1", cdir(P), E.TODAY, "DCIM", victim["name"])
    check("remove on the drive: moved into _Aufräumen of the drive", os.path.isfile(dst), str(r)[:300])
    check("remove on the drive: new folders belong to the drive's owner", os.stat(os.path.dirname(dst)).st_uid == uid,
          str(os.stat(os.path.dirname(dst)).st_uid))
    check("remove on the drive: no occ command for a general folder", not req("GET", "/api/occ")["paths"])
    acts = req("GET", "/api/actions?limit=5")["items"]
    mv = next(a for a in acts if a["kind"] == "move" and a["status"] == "done")
    req("POST", f"/api/actions/{mv['id']}/undo")
    check("undo on the drive", os.path.isfile(os.path.join(MEDIA, "usb1", "DCIM", victim["name"])))

    # ---- read-only source
    req("PUT", f"/api/sources/{s['id']}", {"writable": False})
    r = req("POST", "/api/actions/remove", {"ids": [victim["id"]]})
    check("read-only source: removing refused with a reason", not r.get("plan") and "schreibgeschützt" in str(r.get("errors")), str(r)[:300])
    req("PUT", f"/api/sources/{s['id']}", {"writable": True})

    # ---- drive unplugged: offline, index kept, actions blocked, scans skip it
    os.makedirs(OFF, exist_ok=True)
    os.rename(os.path.join(MEDIA, "usb1"), os.path.join(OFF, "usb1"))
    settle()
    so = src()
    check("unplugged: source shown as offline", so and not so["online"], str(so))
    check("unplugged: index entries kept", so["files"] == 4, str(so["files"]))
    r = req("POST", "/api/actions/remove", {"ids": [victim["id"]]})
    check("unplugged: actions on the source blocked with a hint", not r.get("plan") and "offline" in str(r.get("errors")), str(r)[:300])
    r = req("POST", "/api/actions/replace", {"broken_id": b["id"], "candidate_id": copy["id"], "confirm_unsure": True}, expect=None)
    check("unplugged: replacement from the offline drive refused", "offline" in json.dumps(r, ensure_ascii=False), str(r)[:200])
    req("POST", "/api/jobs/list")
    j = wait_kind("list")
    check("unplugged: reading folders skips the source and says so", NAME in (j.get("message") or ""), j.get("message"))
    check("unplugged: folder tree keeps the source, marked offline",
          any(t["path"] == P and not t["online"] for t in req("GET", "/api/tree")["items"]))
    req("POST", "/api/scan/start")
    wait_kind("scan")
    still = req("GET", f"/api/files?folder={q(P)}&recursive=true")["items"]
    check("unplugged: a scan marks nothing as missing", len(still) == 4 and all(x["status"] == "present" for x in still), str([x["status"] for x in still]))

    # ---- plugged in again under another mount path: recognised by the id file
    os.rename(os.path.join(OFF, "usb1"), os.path.join(MEDIA, "usb-renamed"))
    so = wait_src(lambda x: x and x["online"])
    check("plugged in again under another path: online, new path found", so and so["online"] and so["root"] == "/media/usb-renamed", str(so))
    r = req("POST", "/api/actions/remove", {"ids": [victim["id"]]})
    check("plugged in again: actions possible again", r.get("plan") or r.get("done") or r.get("batch"), str(r)[:200])
    acts = req("GET", "/api/actions?limit=5")["items"]
    mv = next(a for a in acts if a["kind"] == "move" and a["status"] == "done")
    req("POST", f"/api/actions/{mv['id']}/undo")

    # ---- another drive under the old path is not taken for the source
    os.makedirs(os.path.join(MEDIA, "usb1"), exist_ok=True)
    req("PUT", f"/api/sources/{s['id']}", {"path": "/media/usb1"}, expect=None)
    so = wait_src(lambda x: x and x["online"])
    check("a different drive under the remembered path is not the source", so["root"] == "/media/usb-renamed" or not so["online"], str(so))
    shutil.rmtree(os.path.join(MEDIA, "usb1"), ignore_errors=True)


if __name__ == "__main__":
    main()
