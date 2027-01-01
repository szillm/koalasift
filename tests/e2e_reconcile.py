#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Index upkeep on the TEST instance (synthetic pictures drawn here): files moved outside
KoalaSift, a folder that vanished, orphan entries, "Index zurücksetzen". Run late in the chain:
the reset empties the index of the test instance (the test scans again afterwards).

Checked:
  moved: a folder renamed outside KoalaSift -> the next scan moves the entries (same id, new
         path) instead of adding them twice; the basket decision and the album survive;
  vanished folder: its entries are no longer "present" after the scan (bug up to 0.14);
  orphans: a file deleted without a scan is found per source, "Bereinigen" marks it missing
         (nothing deleted), the statistics count it;
  reset: preview with counts; wrong word refused; a backup "pre-reset" is written; keeping
         decisions and albums but not persons: after the new scan the decision and the album
         are still there, persons are gone; journal and settings stay.

  KS_URL=http://<ip>:8766 KS_PASS=<pw> python3 tests/e2e_reconcile.py
"""
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(__file__))
import e2e_test as E  # noqa: E402

check, req = E.check, E.req
BASE = ""                        # set in main(): below a folder that is selected for scanning

DRAW = r'''
import sys, random
from PIL import Image, ImageDraw
out, n, seed = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
rnd = random.Random(seed)
for i in range(n):
    im = Image.new("RGB", (900, 600), tuple(rnd.randrange(256) for _ in range(3)))
    d = ImageDraw.Draw(im)
    for _ in range(40):
        x, y = rnd.randrange(900), rnd.randrange(600)
        d.ellipse((x, y, x + rnd.randrange(20, 200), y + rnd.randrange(20, 200)), fill=tuple(rnd.randrange(256) for _ in range(3)))
    im.save(f"{out}/umzug_{seed}_{i}.jpg", quality=90)
'''


def root(cmd):
    p = subprocess.run(["docker", "exec", "--user", "0", E.APP, "sh", "-c", cmd], capture_output=True, text=True)
    return p.stdout.strip()


def draw(folder, n, seed):
    root(f"mkdir -p '/library/{folder}' && chown -R 33:0 '/library/{BASE}'")
    p = subprocess.run(["docker", "exec", "--user", "33", E.APP, "python", "-c", DRAW, f"/library/{folder}", str(n), str(seed)],
                       capture_output=True, text=True)
    return p.returncode == 0


def scan():
    req("POST", "/api/scan/start", {})
    j = E.wait_job(1800)
    while True:                                    # the scan may queue the embeddings; wait for the worker to be idle
        cur = req("GET", "/api/jobs/current")["job"]
        if not cur or cur["status"] not in ("queued", "running", "paused"):
            break
        E.wait_job(1800)
    return req("GET", "/api/jobs/current?kind=scan")["job"] or j


def mine():
    return {f["path"]: f for f in req("GET", "/api/review?unreviewed=0&limit=100000")["items"] if f["path"].startswith(BASE + "/")}


def main():
    code, _, _ = E.raw_post("/api/login", {"username": E.USER, "password": E.PASS}, use_jar=True)
    check("login", code == 200)
    global BASE
    f = next(f for f in req("GET", "/api/review?unreviewed=0&limit=100000")["items"]
             if f["path"].startswith(E.U + "/Fotos/") and "KS15" not in f["path"])
    BASE = f"{f['folder']}/KS15-Umzug"
    root(f"rm -rf '/library/{BASE}'")
    try:
        run()
    finally:
        for a in req("GET", "/api/albums")["items"]:
            if a["name"].startswith("KS15 "):
                req("DELETE", f"/api/albums/{a['id']}")
        root(f"rm -rf '/library/{BASE}'")
        scan()
        check("test pictures removed again", not mine())
    failed = [r for r in E.results if not r[1]]
    print(f"\n{len(E.results) - len(failed)}/{len(E.results)} checks passed")
    sys.exit(1 if failed else 0)


def run():
    check("synthetic pictures drawn", draw(f"{BASE}/Alt", 3, 1) and draw(f"{BASE}/Weg", 2, 2) and draw(f"{BASE}/Rest", 2, 3))
    j = scan()
    before = mine()
    check("scan: seven test pictures", j["status"] == "done" and len(before) == 7, str(sorted(before)))
    old = sorted(p for p in before if "/Alt/" in p)
    f0 = before[old[0]]
    req("POST", "/api/bins/put", {"ids": [f0["id"]], "bin": "keep", "source": "review"})
    alb = req("POST", "/api/albums", {"name": "KS15 Umzug", "ids": [before[p]["id"] for p in old]})

    # ---- moved outside KoalaSift + a folder that vanished
    root(f"mv '/library/{BASE}/Alt' '/library/{BASE}/Neu' && rm -rf '/library/{BASE}/Weg'")
    j = scan()
    after = mine()
    new = sorted(p for p in after if "/Neu/" in p)
    check("moved: scan reports moved and vanished files", "verschobene" in (j.get("message") or "") or "moved" in (j.get("message") or ""),
          j.get("message"))
    check("moved: entries moved, not added twice", len(new) == 3 and not any("/Alt/" in p for p in after), str(sorted(after)))
    check("moved: same entry (id) with the new path", after.get(new[0], {}).get("id") == f0["id"], f"{f0['id']} -> {after.get(new[0], {}).get('id')}")
    keep = [x["path"] for x in req("GET", "/api/bins")["keep"]]
    check("moved: basket decision follows the file", new[0] in keep and old[0] not in keep, str([k for k in keep if BASE in k]))
    d = req("GET", f"/api/albums/{alb['id']}")
    check("moved: album still complete", len(d.get("items", [])) == 3, str(len(d.get("items", []))))
    check("vanished folder: its entries are no longer listed", not any("/Weg/" in p for p in after))
    st = subprocess.run(["docker", "exec", E.APP, "python", "-c",
                         "import sqlite3,sys;from koalasift.config import settings;"
                         "c=sqlite3.connect(str(settings.index_dir / 'index.db'));"
                         "print(c.execute(\"SELECT COUNT(*) FROM files WHERE path LIKE ? AND status='present'\", (sys.argv[1] + '/%',)).fetchone()[0])",
                         f"{BASE}/Weg"], capture_output=True, text=True).stdout.strip()
    check("vanished folder: not 'present' in the index", st == "0", st)

    # ---- orphans: deleted without a scan
    rest = sorted(p for p in after if "/Rest/" in p)
    root(f"rm -f '/library/{rest[0]}'")
    o = req("GET", "/api/orphans")
    check("orphans: found and counted per source", o["n"] == 1 and sum(o["per_source"].values()) == 1 and o["complete"], str(o))
    r = req("POST", "/api/orphans/clean")
    o2 = req("GET", "/api/orphans")
    check("orphans: 'Bereinigen' marks them missing, nothing else", r["marked"] == 1 and o2["n"] == 0 and o2["counts"]["missing"] >= 1
          and root(f"ls '/library/{BASE}/Rest' | wc -l") == "1", f"{r} {o2}")
    check("orphans: no longer listed", rest[0] not in mine())

    # ---- reset
    pv = req("GET", "/api/index/reset")
    check("reset preview: counts and the confirm word", pv["files"] > 0 and pv["albums"] >= 1 and pv["word"]
          and set(pv["keep"]) == {"decisions", "albums", "persons"}, str(pv))
    req("POST", "/api/index/reset", {"keep": ["decisions", "albums"], "confirm": "nein"}, expect=400)
    check("reset: wrong word refused", req("GET", "/api/index/reset")["files"] == pv["files"])
    persons_before = len(req("GET", "/api/persons").get("items", []))
    journal_before = pv["journal"]
    prefs_before = req("GET", "/api/prefs")
    r = req("POST", "/api/index/reset", {"keep": ["decisions", "albums"], "confirm": pv["word"]})
    check("reset: backup written first", r["backup"] and r["backup"].endswith("-pre-reset.tar.gz")
          and r["backup"] in [i["name"] for i in req("GET", "/api/selfbackup")["items"]], str(r))
    p2 = req("GET", "/api/index/reset")
    check("reset: index empty, albums and decisions kept, journal kept", p2["files"] == 0 and p2["albums"] == pv["albums"]
          and p2["decisions"] == pv["decisions"] and p2["journal"] == journal_before and p2["persons"] == 0, str(p2))
    check("reset: no scan started by itself", not req("GET", "/api/jobs/current")["job"]
          or req("GET", "/api/jobs/current")["job"]["kind"] != "scan" or req("GET", "/api/jobs/current")["job"]["status"] != "queued")
    prefs_after = req("GET", "/api/prefs")
    check("reset: settings unchanged", {k: prefs_after.get(k) for k in ("dry_run", "language", "auto_scan")}
          == {k: prefs_before.get(k) for k in ("dry_run", "language", "auto_scan")})
    j = scan()
    again = mine()
    check("reset: new scan finds the pictures again", j["status"] == "done" and len(again) == 4, str(sorted(again)))
    keep = [x["path"] for x in req("GET", "/api/bins")["keep"]]
    check("reset: decision kept (by path)", new[0] in keep)
    d = req("GET", f"/api/albums/{alb['id']}")
    check("reset: album kept (by content)", len(d.get("items", [])) == 3, str(len(d.get("items", []))))
    check("reset: persons not kept as chosen", len(req("GET", "/api/persons").get("items", [])) == 0, f"before {persons_before}")
    req("POST", "/api/bins/put", {"ids": [again[new[0]]["id"]], "bin": None, "source": "review"})


if __name__ == "__main__":
    main()
