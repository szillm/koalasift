#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Third-party variant WITH a Nextcloud source: the same README `docker run`, but the picture
folder is a (synthetic) Nextcloud data folder (<user>/files/...). Driven by
tests/thirdparty_fresh.sh.

Checks: the folder browser recognises the Nextcloud layout and its users, the source is
added as type Nextcloud, Nextcloud hints appear only now (occ box with its "why"), moves
keep the owner of the Nextcloud data folder and are queued for `occ files:scan`.
"""
import datetime as dt
import os
import sys

os.environ.setdefault("KS_TEST_PREFIX", "")
sys.path.insert(0, os.path.dirname(__file__))
import e2e_test as E  # noqa: E402
from e2e_thirdparty import rel, wait_kind, CDIR  # noqa: E402
import e2e_thirdparty as T  # noqa: E402

check, req = E.check, E.req
TODAY = f"{dt.date.today():%Y-%m-%d}"
LIB = T.LIB
ROOT_OWNER = (os.stat(LIB).st_uid, os.stat(LIB).st_gid)
FILES = os.path.join(LIB, "testuser", "files")


def hp(p):
    """Stored path ':cloud/a/b.jpg' -> host path below <user>/files."""
    return os.path.join(FILES, rel(p))


def owner(p):
    st = os.stat(hp(p))
    return st.st_uid, st.st_gid


def main():
    code, _, out = E.raw_post("/api/setup", {"username": E.USER, "password": E.PASS, "password2": E.PASS}, use_jar=True)
    check("setup", code == 200, f"{code} {out}")
    me = req("GET", "/api/me")
    check("no Nextcloud before a Nextcloud source exists", me["nextcloud"] is False)

    br = req("GET", "/api/fs/browse?path=/photos")
    check("folder browser recognises the Nextcloud data folder", br.get("is_nextcloud") is True, str(br)[:300])
    check("folder browser lists its users", "testuser" in (br.get("nc_users") or []), str(br.get("nc_users")))
    src = req("POST", "/api/sources", {"name": "Cloud", "path": "/photos", "kind": "nextcloud",
                                       "nc_user": "testuser", "role": "original"})
    check("source added as type Nextcloud", src["kind"] == "nextcloud" and src["nc_user"] == "testuser", str(src))
    check("no id file written into a Nextcloud data folder", not os.path.exists(os.path.join(LIB, ".koalasift-id")))
    me = req("GET", "/api/me")
    check("Nextcloud mode only now", me["nextcloud"] is True, str(me)[:200])
    P = src["prefix"]

    req("POST", "/api/jobs/list")
    check("listing done", wait_kind("list")["status"] == "done")
    req("POST", "/api/folders/rule", {"path": f"{P}/Fotos/Handy", "mode": "include"})
    req("POST", "/api/folders/rule", {"path": f"{P}/Sicherung/Handy Kopie", "mode": "include"})
    req("POST", "/api/scan/start")
    j = wait_kind("scan")
    check("scan done", j["status"] == "done" and not j["errors"], f"{j['done']}/{j['total']}")

    d = req("GET", "/api/dupes?mode=exact&limit=50")
    check("exact duplicates found", d["total"] >= 30, str(d["total"]))
    g0 = d["groups"][0]
    victim = next(i for i in g0["items"] if i["id"] != g0["keep"])
    req("PUT", "/api/prefs", {"dry_run": False, "first_write_ack": True})
    r = req("POST", "/api/actions/remove", {"ids": [victim["id"]], "reason": "@manual"})
    dst = r["done"][0]["dst"]
    check("moved into the cleanup folder inside the user's files",
          rel(dst).startswith(f"{CDIR}/{TODAY}/") and os.path.isfile(hp(dst)), dst)
    check("moved file keeps the owner of the Nextcloud data folder", owner(dst) == ROOT_OWNER,
          f"{owner(dst)} vs {ROOT_OWNER}")
    occ = req("GET", "/api/occ")
    check("occ rescan queued for the Nextcloud paths", occ["paths"] and occ["commands"], str(occ)[:300])
    req("POST", f"/api/batches/{r['batch_id']}/undo")
    check("undo moves it back", os.path.exists(hp(victim["path"])))
    req("PUT", "/api/prefs", {"dry_run": True})

    failed = [n for n, ok, _ in E.results if not ok]
    print(f"\n{len(E.results) - len(failed)}/{len(E.results)} passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
