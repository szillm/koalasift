#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""A fresh instance as a third party would run it: one `docker run` exactly as in the README,
all-in-one container, PUID/PGID, a plain picture folder, no Nextcloud anywhere.

Driven by tests/thirdparty_fresh.sh, which creates the synthetic library
(tests/fixtures/generate.py --layout folder), starts the container and runs this file:

  KS_URL=http://<ip>:<port> KS_APP=<container> KS_LIB=<host path of /photos> \
  KS_PUID=1000 KS_PGID=1000 python3 tests/e2e_thirdparty.py

Checks: first-run setup, wizard data (suggested source), adding the source, listing, scan,
broken images with replacements, duplicates, review basket, cleanup folder
(_KoalaSift-Cleanup at the top of the source, owned by PUID:PGID), undo, and that no
Nextcloud terms (occ, www-data, 33:0, <user>/files) show up in any API answer.
Runs on the docker host: the library is checked directly on the host file system.
"""
import datetime as dt
import hashlib
import json
import os
import re
import subprocess
import sys

os.environ.setdefault("KS_TEST_PREFIX", "")
sys.path.insert(0, os.path.dirname(__file__))
import e2e_test as E  # noqa: E402

check, req = E.check, E.req
LIB = os.path.abspath(os.environ.get("KS_LIB", "data/thirdparty/photos"))
PUID = int(os.environ.get("KS_PUID", "1000"))
PGID = int(os.environ.get("KS_PGID", "1000"))
TODAY = f"{dt.date.today():%Y-%m-%d}"
CDIR = "_KoalaSift-Cleanup"
NC_TERMS = re.compile(r"nextcloud|\bocc\b|www-data|33:0|/files/|files:scan", re.I)


def host(rel):
    return os.path.join(LIB, rel)


def owner(rel):
    try:
        st = os.stat(host(rel))
        return st.st_uid, st.st_gid
    except FileNotFoundError:
        return None


def sha(rel):
    try:
        return hashlib.sha256(open(host(rel), "rb").read()).hexdigest()
    except FileNotFoundError:
        return ""


def wait_kind(kind, timeout=1800):
    import time
    t0 = time.time()
    while time.time() - t0 < timeout:
        j = req("GET", f"/api/jobs/current?kind={kind}")["job"]
        if j and j["kind"] == kind and j["status"] in ("done", "cancelled", "error", "interrupted"):
            return j
        time.sleep(1)
    raise AssertionError("timeout " + kind)


def no_nextcloud(label, obj, allow=()):
    """No Nextcloud term in the visible values of an API answer (keys and flags are fine)."""
    hits = []

    def walk(o, key=""):
        if isinstance(o, dict):
            for k, v in o.items():
                walk(v, k)
        elif isinstance(o, list):
            for v in o:
                walk(v, key)
        elif isinstance(o, str) and key not in allow and NC_TERMS.search(o):
            hits.append(f"{key}={o[:80]}")
    walk(obj)
    check(f"no Nextcloud terms: {label}", not hits, str(hits[:5]))


def rel(p):
    """Stored path ':photos/a/b.jpg' -> 'a/b.jpg' (host path below LIB)."""
    return p.split("/", 1)[1] if p.startswith(":") else p


def main():
    code, _, out = E.raw_post("/api/setup", {"username": E.USER, "password": E.PASS, "password2": E.PASS}, use_jar=True)
    check("setup on a fresh instance", code == 200, f"{code} {out}")

    me = req("GET", "/api/me")
    check("no Nextcloud in a fresh instance", me["nextcloud"] is False and me["layout"] == "folder", str(me)[:300])
    check("fresh instance has no source yet (the wizard asks for one)", me["libraries"] == [], str(me["libraries"]))
    check("wizard not done yet", me["wizard_done"] is False)
    check("wizard suggests the mounted picture folder /photos", me["suggested_source"] == "/photos", str(me["suggested_source"]))
    check("cleanup folder name is language neutral", me["cleanup_dirname"] == CDIR, me["cleanup_dirname"])
    check("no default language without KS_DEFAULT_LANGUAGE (browser language, else English)",
          req("GET", "/api/health").get("default_language") == "" and me["lang"] == "en", me.get("lang"))
    no_nextcloud("/api/me", me, allow=("layout",))
    no_nextcloud("/api/prefs", req("GET", "/api/prefs"))

    # ---- processes and ownership: one container, both services, as PUID:PGID
    ids = E.sh(E.APP, "stat -c %u:%g /data/state/auth.json")
    check("data files belong to PUID:PGID", ids == f"{PUID}:{PGID}", ids)
    probe = ("import glob,json\n"
             "out={}\n"
             "for p in glob.glob('/proc/[0-9]*'):\n"
             "    try:\n"
             "        c=open(p+'/cmdline','rb').read().split(b'\\0')\n"
             "        if len(c)>2 and c[0]==b'python' and c[1]==b'-m' and c[2].startswith(b'koalasift.'):\n"
             "            st=open(p+'/status').read().splitlines()\n"
             "            u=[l.split()[1] for l in st if l.startswith('Uid:')][0]\n"
             "            out[c[2].decode()]=u\n"
             "    except OSError: pass\n"
             "print(json.dumps(out))")
    procs = json.loads(subprocess.run(["docker", "exec", E.APP, "python", "-c", probe],
                                      capture_output=True, text=True).stdout.strip() or "{}")
    check("web app and worker run in the same container",
          any("serve" in k for k in procs) and any("worker" in k for k in procs), str(procs))
    check("all processes run as PUID, not root", procs and all(u == str(PUID) for u in procs.values()), str(procs))

    # ---- the wizard's steps through the API: browse, add source, dry run, done
    br = req("GET", "/api/fs/browse?path=/photos")
    check("folder browser opens /photos", any(i["name"] == "Fotos" for i in br.get("dirs", [])), str(br)[:300])
    src = req("POST", "/api/sources", {"name": "Photos", "path": "/photos", "kind": "folder", "role": "original"})
    check("source added as a plain folder", src["kind"] == "folder" and src["prefix"] == ":photos", str(src))
    check("source reports its cleanup folder", src["cleanup_dirname"] == CDIR, src.get("cleanup_dirname"))
    check("id file written into the source and owned by PUID:PGID", owner(".koalasift-id") == (PUID, PGID),
          str(owner(".koalasift-id")))
    no_nextcloud("/api/sources", req("GET", "/api/sources"))
    check("dry run is on by default", req("GET", "/api/prefs")["dry_run"] is True)
    req("PUT", "/api/prefs", {"wizard_done": True})
    check("wizard marked as done", req("GET", "/api/me")["wizard_done"] is True)
    P = src["prefix"]

    # ---- list and scan
    req("POST", "/api/jobs/list")
    j = wait_kind("list")
    check("listing done", j["status"] == "done", j.get("message"))
    names = sorted(x["name"] for x in req("GET", f"/api/tree?path={P}")["items"])
    check("tree shows the top folders of the picture folder", {"Fotos", "Sicherung"} <= set(names), str(names))
    req("POST", "/api/folders/rule", {"path": f"{P}/Sicherung", "role": "backup"})
    est = req("GET", "/api/scan/estimate")
    check("estimate counts the synthetic images", est["to_scan"] >= 400, str(est))
    req("POST", "/api/scan/start")
    j = wait_kind("scan")
    check("scan done without errors", j["status"] == "done" and not j["errors"], f"{j['done']}/{j['total']} err={j['errors']}")
    no_nextcloud("/api/stats", req("GET", "/api/stats"))

    # ---- broken images and replacements
    brk = req("GET", "/api/broken?kind=all")["items"]
    kaputt = [i for i in brk if i["path"].startswith(f"{P}/Fotos/Kaputt/")]
    check("broken variants detected", len(kaputt) == 6, str([i["name"] for i in kaputt]))
    with_copy = [i for i in kaputt if i["best"] and i["best"]["path"].startswith(f"{P}/Sicherung/Handy Kopie/")]
    check("healthy copies found in the backup folder", len(with_copy) >= 5,
          str([(i["name"], i["best"] and i["best"]["path"]) for i in kaputt]))
    heil = [i["path"] for i in brk if i["path"].startswith(f"{P}/Regression/Heil/")]
    check("no false alarms on the healthy look-alikes", not heil, str(heil))

    # ---- duplicates
    d = req("GET", "/api/dupes?mode=exact&limit=500")
    check("exact duplicates found (Handy vs Handy Kopie)", d["total"] >= 30, str(d["total"]))
    ds = req("GET", "/api/dupes?mode=similar&threshold=6&limit=500")
    check("similar images found (Event vs OneDrive Event)", ds["total"] >= 30, str(ds["total"]))

    # ---- review basket: mark, list, unmark
    g0 = d["groups"][0]
    victim = next(i for i in g0["items"] if i["id"] != g0["keep"])
    req("POST", "/api/bins/put", {"ids": [victim["id"]], "bin": "remove"})
    bl = req("GET", "/api/bins")
    check("review basket holds the image in 'remove'", any(i["id"] == victim["id"] for i in bl["remove"]), str(bl)[:200])
    no_nextcloud("/api/bins", bl)
    req("POST", "/api/bins/put", {"ids": [victim["id"]], "bin": None})
    check("review basket: taken out again", not any(i["id"] == victim["id"] for i in req("GET", "/api/bins")["remove"]))

    # ---- dry run, then a real move into <source>/_KoalaSift-Cleanup
    clean = f"{CDIR}/{TODAY}"
    r = req("POST", "/api/actions/remove", {"ids": [victim["id"]]})
    check("dry run plans the move into the cleanup folder of the source",
          r["dry_run"] and r["plan"][0]["dst"] == f"{P}/{clean}/{rel(victim['path'])}", r["plan"][0]["dst"])
    check("dry run changed nothing on disk", not os.path.exists(host(CDIR)))
    req("PUT", "/api/prefs", {"dry_run": False, "first_write_ack": True})
    v_sha = sha(rel(victim["path"]))
    r = req("POST", "/api/actions/remove", {"ids": [victim["id"]], "reason": "@manual"})
    dst = r["done"][0]["dst"]
    check("moved into <source>/_KoalaSift-Cleanup/<date>/<rel>",
          rel(dst) == f"{clean}/{rel(victim['path'])}" and sha(rel(dst)) == v_sha
          and not os.path.exists(host(rel(victim["path"]))), dst)
    check("cleanup folder belongs to PUID:PGID", owner(CDIR) == (PUID, PGID) and owner(clean) == (PUID, PGID),
          f"{owner(CDIR)} {owner(clean)}")
    check("moved file belongs to PUID:PGID", owner(rel(dst)) == (PUID, PGID), str(owner(rel(dst))))
    occ = req("GET", "/api/occ")
    check("no occ commands without Nextcloud", occ["paths"] == [] and occ["commands"] == [], str(occ)[:200])
    items = req("GET", "/api/cleanup/items")["items"]
    it = next((i for i in items if i["path"] == dst), None)
    check("cleanup page lists the moved image with its origin", it and it["orig"] == victim["path"], str(items)[:300])
    no_nextcloud("/api/cleanup/items", {"items": items})
    req("POST", f"/api/batches/{r['batch_id']}/undo")
    check("undo moves it back", sha(rel(victim["path"])) == v_sha and not os.path.exists(host(rel(dst))))

    # ---- replace + undo
    trunc = next(i for i in with_copy if i["integrity"] == "truncated")
    cand = trunc["best"]
    b_sha, c_sha = sha(rel(trunc["path"])), sha(rel(cand["path"]))
    r = req("POST", "/api/actions/replace", {"broken_id": trunc["id"], "candidate_id": cand["id"]})
    kept = next((i for g in req("GET", "/api/cleanup/replaced")["groups"] for i in g["items"]
                 if i["path"] == trunc["path"]), None)
    moved = kept["where"] if kept else ""
    check("replace: healthy content at the original path", sha(rel(trunc["path"])) == c_sha)
    check("replace: file belongs to PUID:PGID", owner(rel(trunc["path"])) == (PUID, PGID), str(owner(rel(trunc["path"]))))
    check("replace: broken file kept on the source in .koalasift/replaced", moved.startswith(".koalasift/replaced/")
          and sha(moved) == b_sha and owner(moved) == (PUID, PGID), moved)
    acts = req("GET", "/api/actions?limit=5")["items"]
    rep = next(a for a in acts if a["kind"] == "replace")
    req("POST", f"/api/actions/{rep['id']}/undo")
    check("undo replace restores the broken original", sha(rel(trunc["path"])) == b_sha and not os.path.exists(host(moved))
          and not [f for _, _, fs in os.walk(host(".koalasift")) for f in fs])
    no_nextcloud("/api/actions", req("GET", "/api/actions?limit=50"))

    # ---- nothing outside the picture folder and the data folder was touched
    stray = [p for p in os.listdir(LIB) if p not in ("Fotos", "Sicherung", "Bilder", "Regression", "Unsicher Test",
                                                    "WhatsApp Test", "Reisen", "Travels", "Personenvideos", "People videos",
                                                    "Videodubletten", "Video duplicates", CDIR, ".koalasift-id", ".koalasift")]
    ids = subprocess.run(["stat", "-c", "%u:%g", os.path.join(os.path.dirname(LIB), "koalasift-data")],
                         capture_output=True, text=True).stdout.strip()
    check("data folder created by Docker belongs to PUID:PGID", ids == f"{PUID}:{PGID}", ids)
    check("no unexpected entries at the top of the picture folder", not stray, str(stray))

    req("PUT", "/api/prefs", {"dry_run": True})
    failed = [n for n, ok, _ in E.results if not ok]
    print(f"\n{len(E.results) - len(failed)}/{len(E.results)} passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
