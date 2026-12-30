#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Migration of the old cleanup folder name `_Aufräumen` to `_KoalaSift-Cleanup`
(python -m koalasift.cleanup_migrate), against the TEST instance on the synthetic library.

  python3 tests/e2e_migrate.py old     # run while the instance has KS_CLEANUP_DIRNAME=_Aufräumen:
                                       # moves one image into testuser/files/_Aufräumen
  (remove KS_CLEANUP_DIRNAME from the env file, recreate the containers)
  python3 tests/e2e_migrate.py new     # dry run, --apply, then checks folder, stored paths,
                                       # cleanup page, restore and the queued occ scan
"""
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(__file__))
import e2e_test as E  # noqa: E402

check, req, U = E.check, E.req, E.U
OLD, NEW = "_Aufräumen", "_KoalaSift-Cleanup"
STATE = "data/logs/e2e_migrate.json"


def login():
    code, _, out = E.raw_post("/api/login", {"username": E.USER, "password": E.PASS}, use_jar=True)
    check("login", code == 200, f"{code} {out}")


def migrate(*args):
    p = subprocess.run(["docker", "exec", E.APP, "python", "-m", "koalasift.cleanup_migrate", *args],
                       capture_output=True, text=True)
    return p.returncode, p.stdout + p.stderr


def old():
    login()
    check("instance uses the old name", req("GET", "/api/me")["cleanup_dirname"] == OLD)
    victim = E.files_in(f"{U}/Fotos/Handy")[0]
    req("PUT", "/api/prefs", {"dry_run": False, "first_write_ack": True})
    r = req("POST", "/api/actions/remove", {"ids": [victim["id"]], "reason": "e2e migrate"})
    req("PUT", "/api/prefs", {"dry_run": True})
    dst = r["done"][0]["dst"]
    check("moved into _Aufräumen", dst.startswith(f"{U}/{OLD}/") and E.stat(dst) != "", dst)
    json.dump({"orig": victim["path"], "dst": dst, "sha": victim["sha256"]}, open(STATE, "w"))


def new():
    st = json.load(open(STATE))
    login()
    code, out = migrate()
    check("dry run lists the rename and changes nothing", code == 0 and f"/{OLD} -> " in out and "Dry run" in out
          and E.stat(st["dst"]) != "", out[-300:])
    code, out = migrate("--apply")
    check("apply renames the folder", code == 0 and "renamed:" in out, out[-300:])
    import time
    time.sleep(31)                                    # the web app caches the folder name for 30 s
    moved = st["dst"].replace(f"{U}/{OLD}/", f"{U}/{NEW}/", 1)
    check("file now below _KoalaSift-Cleanup, old folder gone",
          E.stat(moved) != "" and E.stat(f"{U}/{OLD}") == "", moved)
    check("instance now uses the new name", req("GET", "/api/me")["cleanup_dirname"] == NEW)
    items = req("GET", "/api/cleanup/items")["items"]
    it = next((i for i in items if i["path"] == moved), None)
    check("cleanup page lists the file under the new path with its origin", it and it["orig"] == st["orig"],
          str([i["path"] for i in items])[:300])
    occ = req("GET", "/api/occ")
    check("occ scan queued for the renamed folder", any(p.endswith(f"/files/{NEW}") for p in occ["paths"]), str(occ["paths"]))
    req("PUT", "/api/prefs", {"dry_run": False, "first_write_ack": True})
    r = req("POST", "/api/cleanup/restore", {"paths": [moved]})
    req("PUT", "/api/prefs", {"dry_run": True})
    check("restore puts the file back to its original place", E.stat(st["orig"]) != "" and E.stat(moved) == "", str(r)[:300])
    code, out = migrate()
    check("second run: nothing to do", code == 0 and "Nothing to do" in out, out[-200:])
    req("POST", "/api/occ/clear")


if __name__ == "__main__":
    {"old": old, "new": new}[sys.argv[1]]()
    failed = [n for n, ok, _ in E.results if not ok]
    print(f"\n{len(E.results) - len(failed)}/{len(E.results)} checks passed")
    sys.exit(1 if failed else 0)
