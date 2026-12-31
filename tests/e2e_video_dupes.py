#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Content-identical videos: copies with other files and dates are found as one group.

Uses the fixture folder "Videodubletten" (tests/fixtures/generate.py video_dupes): a camera clip,
a smaller re-encoded WhatsApp forward (one day later), a re-saved copy with black bars (three
days later), a copy stored sideways with a rotation tag, a byte copy, and a different clip of
the same length (must stay out). Checks grouping, "identical" vs "same content", the keep
suggestion (highest resolution / bit rate, then oldest date), the metadata the comparison
shows, removing one copy and undo, the review basket. Against the TEST instance only.

  KS_URL=http://<ip>:8766 KS_PASS=<pw> python3 tests/e2e_video_dupes.py [--keep | --cleanup]
  --keep: leave the folder selected (for tests/ui/ui_video_dupes.py), --cleanup: only deselect it.
"""
import os
import sys
import urllib.parse

sys.path.insert(0, os.path.dirname(__file__))
import e2e_test as E  # noqa: E402

check, req = E.check, E.req
VD = f"{E.U}/Videodubletten"


def q(s):
    return urllib.parse.quote(s, safe="")


def deselect():
    req("POST", "/api/folders/rule", {"path": VD, "mode": None})


def main():
    code, _, _ = E.raw_post("/api/login", {"username": E.USER, "password": E.PASS}, use_jar=True)
    check("login", code == 200)
    if "--cleanup" in sys.argv:
        deselect()
        check("folder deselected again", not req("GET", f"/api/files?folder={q(VD)}&recursive=true")["items"])
    else:
        req("PUT", "/api/prefs", {"dry_run": False, "first_write_ack": True})
        try:
            run()
        finally:
            req("PUT", "/api/prefs", {"dry_run": True})
            if "--keep" not in sys.argv:
                deselect()
    failed = [r for r in E.results if not r[1]]
    print(f"\n{len(E.results) - len(failed)}/{len(E.results)} checks passed")
    sys.exit(1 if failed else 0)


def run():
    req("POST", "/api/folders/rule", {"path": VD, "mode": "include"})
    req("POST", "/api/jobs/list")
    E.wait_job()
    req("POST", "/api/scan/start")
    j = E.wait_job(1800)
    check("scan of the video duplicates done", j["status"] == "done", j.get("message"))
    if req("GET", "/api/jobs/current")["job"]["status"] not in ("done", "cancelled", "error", "interrupted"):
        E.wait_job(900)
    vids = req("GET", f"/api/files?folder={q(VD)}&recursive=true")["items"]
    check("six fixture videos indexed", len(vids) == 6 and all(v.get("media") == "video" for v in vids), str(len(vids)))
    by = {v["path"].split("Videodubletten/", 1)[1]: v for v in vids}
    base = by.get("VID_20240218_101500.mp4")
    neg = by.get("VID_20240218_103500.mp4")
    wa = by.get("VID-20240219-WA0003.mp4")
    box = by.get("VID-20240221-WA0007.mp4")
    rot = by.get("VID_20240220_090000.mp4")
    cp = by.get("Kopie/VID_20240218_101500.mp4")
    check("fixtures present", all((base, neg, wa, box, rot, cp)), str(sorted(by)))
    if not all((base, neg, wa, box, rot, cp)):
        return
    check("rotated copy shown upright (width > height)", (rot.get("width") or 0) > (rot.get("height") or 0),
          f"{rot.get('width')}x{rot.get('height')}")

    groups = req("GET", f"/api/dupes?mode=all&folder={q(VD)}&limit=50")["groups"]
    g = next((g for g in groups if base["id"] in g["ids"]), None)
    check("one group with the camera clip", g is not None, str([x["ids"] for x in groups]))
    if not g:
        return
    ids = set(g["ids"])
    check("re-encoded WhatsApp forward (other date, smaller) found", wa["id"] in ids)
    check("re-saved copy with black bars found", box["id"] in ids)
    check("copy stored sideways with rotation tag found", rot["id"] in ids)
    check("byte copy found", cp["id"] in ids)
    check("different clip of the same length not in the group", neg["id"] not in ids)
    check("not in any group: the different clip", all(neg["id"] not in x["ids"] for x in groups))
    check("group classified as same content (other files), media video", g["kind"] == "similar" and g.get("media") == "video",
          f"{g['kind']} {g.get('media')}")
    check("keep suggestion: highest resolution / bit rate, oldest date -> the camera clip",
          g["keep"] in (base["id"], cp["id"]), f"keep {g['keep']} base {base['id']} copy {cp['id']}")
    items = {f["id"]: f for f in g["items"]}
    b = items[base["id"]]
    check("comparison data: duration, resolution, codec, size, date, folder",
          b.get("duration") and b.get("width") == 320 and b.get("codec") == "h264" and b.get("size")
          and (b.get("taken_at") or "").startswith("2024-02-18") and b.get("folder", "").endswith("Videodubletten"), str(b)[:300])
    check("WhatsApp copy dated by its name (one day later)", (items[wa["id"]].get("taken_at") or "").startswith("2024-02-19"),
          items[wa["id"]].get("taken_at"))

    ex = req("GET", f"/api/dupes?mode=exact&folder={q(VD)}&limit=50")["groups"]
    ge = next((x for x in ex if base["id"] in x["ids"]), None)
    check("identical (same checksum): camera clip and byte copy only", ge and set(ge["ids"]) == {base["id"], cp["id"]}
          and ge["kind"] == "exact", str(ge and ge["ids"]))
    # strictest threshold: the copies whose frame fingerprints are equal (rotation and borders are
    # normalised away) stay together, the different clip stays out
    g0 = [x for x in req("GET", f"/api/dupes?mode=all&threshold=0&folder={q(VD)}&limit=50")["groups"] if base["id"] in x["ids"]]
    check("threshold 0: identical and fingerprint-equal copies only", g0 and {base["id"], cp["id"], rot["id"], box["id"]} <= set(g0[0]["ids"])
          and neg["id"] not in g0[0]["ids"], str(g0 and g0[0]["ids"]))

    # ---- remove one copy as duplicate, undo
    r = req("POST", "/api/dupes/apply", {"groups": [{"key": g["key"], "ids": g["ids"], "remove": [wa["id"]]}]})
    check("removing the WhatsApp copy moves it to the cleanup folder", len(r["done"]) == 1 and r["done"][0]["src"] == wa["path"],
          str(r)[:300])
    check("moved file gone from its folder", E.stat(wa["path"]) == "")
    req("POST", f"/api/batches/{r['batch_id']}/undo")
    check("undo: WhatsApp copy back in place", E.stat(wa["path"]) != "")

    # ---- decisions into the review basket
    req("POST", "/api/bins/put", {"ids": [box["id"]], "bin": "remove", "source": "dupes"})
    req("POST", "/api/bins/put", {"ids": [base["id"]], "bin": "keep", "source": "dupes"})
    bins = req("GET", "/api/bins")
    check("review basket holds the video decisions", any(x["id"] == box["id"] for x in bins["remove"])
          and any(x["id"] == base["id"] for x in bins["keep"]))
    req("POST", "/api/bins/put", {"ids": [box["id"], base["id"]], "bin": None})
    check("stats still answer", req("GET", "/api/stats").get("images") is not None)


if __name__ == "__main__":
    main()
