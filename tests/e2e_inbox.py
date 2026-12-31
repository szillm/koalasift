#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Inbox, scheduled scan and statistics on the TEST instance (synthetic data only). Run after
e2e_test (library scanned).

Inbox: a new installation lists everything not reviewed yet; "seen" empties it; a copy of a
synthetic picture under a new name appears after the next scan, marked "already in the library",
and in review mode with the inbox filter; reviewing it takes it out. Scheduled scan: switched on
by the setup of a new installation; with a time in the past the idle worker queues one scan
(params scheduled) and not a second one the same day; afterwards it is switched off again (the
test chain must not get a scan at night). Statistics: library, progress, installation, the daily
snapshot, "clear cache". The test file is removed again (scan: missing).

  KS_URL=http://<ip>:8766 KS_PASS=<pw> python3 tests/e2e_inbox.py
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(__file__))
import e2e_test as E  # noqa: E402

check, req, sh = E.check, E.req, E.sh
NEW = "INBOX_TEST_copy.jpg"


def scan():
    req("POST", "/api/scan/start", {})
    return E.wait_job()


def main():
    code, _, _ = E.raw_post("/api/login", {"username": E.USER, "password": E.PASS}, use_jar=True)
    check("login", code == 200)
    newrel = None
    try:
        newrel = run()
    finally:
        req("PUT", "/api/prefs", {"auto_scan": False})
        if newrel:
            sh(E.APP, f'rm -f "/library/{newrel}"')
            scan()
            check("test file removed again", not any(f["path"] == newrel for f in req("GET", "/api/review?unreviewed=0")["items"]))
    failed = [r for r in E.results if not r[1]]
    print(f"\n{len(E.results) - len(failed)}/{len(E.results)} checks passed")
    sys.exit(1 if failed else 0)


def run():
    p = req("GET", "/api/prefs")
    check("new installation: scheduled scan on, 03:30", p["auto_scan"] is True and p["auto_scan_time"] == "03:30", str((p["auto_scan"], p["auto_scan_time"])))
    check("inbox baseline set on the first start", (p.get("inbox_since") or 0) > 0)
    inb = req("GET", "/api/inbox?limit=5")
    rev = req("GET", "/api/review?limit=0")
    unrev = rev["total"] - rev["reviewed"]
    check("new installation: inbox lists the pictures not reviewed yet", inb["total"] > 0, f"{inb['total']} vs unreviewed {unrev}")
    check("inbox count for the navigation", req("GET", "/api/inbox/count")["n"] == inb["total"])
    check("inbox: media counts", set(inb["media_counts"]) >= {"all", "image", "video"}, str(inb["media_counts"]))
    req("POST", "/api/inbox/seen", {})
    check("'seen' empties the inbox", req("GET", "/api/inbox")["total"] == 0)

    # ---- a new file: a copy of a scanned picture under a new name
    src = next(f for f in req("GET", "/api/review?unreviewed=0&limit=400")["items"]
               if f.get("media", "image") == "image" and f["path"].lower().endswith(".jpg") and f.get("integrity") == "ok")
    folder = src["path"].rsplit("/", 1)[0]
    newrel = f"{folder}/{NEW}"
    sh(E.APP, f'cp -p "/library/{src["path"]}" "/library/{newrel}" && chown --reference="/library/{src["path"]}" "/library/{newrel}"'
              f' && touch "/library/{newrel}"')
    j = scan()
    check("scan done", j["status"] == "done", str(j.get("message")))
    inb = req("GET", "/api/inbox")
    item = next((i for i in inb["items"] if i["path"] == newrel), None)
    check("new file appears in the inbox", item is not None and inb["total"] == 1, str([i["path"] for i in inb["items"]][:3]))
    check("check against the library: same content already there", item and (item.get("inbox_dupe") or {}).get("kind") == "copy"
          and inb["copies"] == 1, str(item and item.get("inbox_dupe")))
    r = req("GET", "/api/review?inbox=1")
    check("review mode with the inbox filter", [i["path"] for i in r["items"]] == [newrel], str([i["path"] for i in r["items"]]))
    req("POST", "/api/bins/put", {"ids": [item["id"]], "bin": "keep", "source": "review"})
    check("a reviewed picture leaves the inbox", req("GET", "/api/inbox")["total"] == 0)
    req("POST", "/api/bins/put", {"ids": [item["id"]], "bin": None})

    # ---- scheduled scan: switching on after the time does not start it today ...
    lt = time.localtime(time.time() - 120)
    req("PUT", "/api/prefs", {"auto_scan": True, "auto_scan_time": time.strftime("%H:%M", lt)})
    check("switched on after today's time: first run at the next scheduled time, not right away",
          req("GET", "/api/prefs")["auto_scan_last"] == time.strftime("%Y-%m-%d"))
    req("PUT", "/api/prefs", {"auto_scan_time": "99:99"}, expect=400)
    # ... a time one minute ahead does (once)
    if time.localtime().tm_sec > 45:
        time.sleep(62 - time.localtime().tm_sec)
    ahead = time.localtime(time.time() + 60)
    if ahead.tm_mday != time.localtime().tm_mday:          # just before midnight: not testable now
        time.sleep(130)
        ahead = time.localtime(time.time() + 60)
    req("PUT", "/api/prefs", {"auto_scan_time": time.strftime("%H:%M", ahead)})
    t0 = time.time()
    job = None
    while time.time() - t0 < 160:
        cur = req("GET", "/api/jobs/current")["job"]
        if cur and cur["kind"] == "scan" and (cur.get("params") or "").find("scheduled") >= 0:
            job = cur
            break
        time.sleep(2)
    check("scheduled scan queued by the idle worker", job is not None, str(job))
    E.wait_job()
    last = req("GET", "/api/prefs")["auto_scan_last"]
    check("scheduled run noted for today", last == time.strftime("%Y-%m-%d"), last)
    lj = req("GET", "/api/inbox")["last_scan"]
    check("inbox shows the last scan as scheduled", lj and lj["scheduled"] is True, str(lj))
    time.sleep(40)
    cur = req("GET", "/api/jobs/current")["job"]
    check("not a second time the same day", not cur or cur["id"] == (job or {}).get("id") or cur["status"] != "queued", str(cur))
    req("PUT", "/api/prefs", {"auto_scan": False})

    # ---- statistics
    s = req("GET", "/api/statistics?fresh=1")
    L = s["library"]["total"]
    check("statistics: library numbers", L["files"] > 0 and L["images"] + L["videos"] == L["files"] and L["bytes"] > 0, str(L)[:200])
    check("statistics: per source", sum(x["images"] + x["videos"] for x in s["library"]["sources"]) == L["files"])
    check("statistics: duplicates and similar pairs", L["exact_dupes"] >= 1 and L["similar_pairs"] >= 0)
    check("statistics: progress", {"moved", "moved_bytes", "replaced", "history"} <= set(s["progress"]))
    check("statistics: today's snapshot in the history", any(h["day"] == time.strftime("%Y-%m-%d") for h in s["progress"]["history"]))
    ins = s["install"]
    check("statistics: installation sizes", ins["index_db"] > 0 and ins["state_db"] > 0 and ins["thumbs"] > 0, str(ins)[:200])
    check("statistics: app container numbers (cgroup)", "app" in ins["containers"] and ins["containers"]["app"]["memory"] > 0, str(ins["containers"])[:200])
    check("statistics: worker container numbers (heartbeat)", "worker" in ins["containers"], str(list(ins["containers"])))
    r = req("POST", "/api/statistics/clear-cache", {})
    check("clear cache", isinstance(r.get("freed"), int))
    check("clear cache keeps thumbnails and databases", req("GET", "/api/statistics?fresh=1")["install"]["thumbs"] == ins["thumbs"])
    return newrel


if __name__ == "__main__":
    main()
