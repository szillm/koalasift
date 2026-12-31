#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Media type filter "Alle / Fotos / Videos" end to end on the TEST instance (synthetic data only).
Run after `tests/e2e_video_dupes.py --keep` (video duplicates in the library).

Lists: ?media=image|video returns only that type, media_counts = number per type before the
filter (all = photos + videos), the same on duplicates, broken files, suggestions, review,
basket, cleanup view and selection library. Live photo pairs (picture + .MOV) are one photo
entry: the picture counts as a photo, its video is not a separate entry.
Actions follow the filter: duplicate rule preview only plans groups of the chosen type,
"replace all" (broken files) only touches the chosen type, finishing the basket with the ids
of the filtered type leaves the other type in the basket. Nothing is written (dry run on, the
basket entries and marks of the test are taken back).

  KS_URL=http://<ip>:8766 KS_PASS=<pw> python3 tests/e2e_media_filter.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
import e2e_test as E  # noqa: E402

check, req = E.check, E.req


def is_video(x):
    return (x.get("media") or "image") == "video"


def counts_ok(name, res, items_all):
    mc = res.get("media_counts") or {}
    v = sum(1 for x in items_all if is_video(x))
    check(f"{name}: media_counts = photos + videos ({mc})",
          mc.get("all") == len(items_all) and mc.get("video") == v and mc.get("image") == len(items_all) - v, str(mc))


def typed(name, path, key="items"):
    sep = "&" if "?" in path else "?"
    a = req("GET", path)
    i = req("GET", path + sep + "media=image")
    v = req("GET", path + sep + "media=video")
    counts_ok(name, a, a[key])
    check(f"{name}: ?media=image only photos", all(not is_video(x) for x in i[key]) and len(i[key]) == a["media_counts"]["image"],
          f"{len(i[key])} vs {a['media_counts']['image']}")
    check(f"{name}: ?media=video only videos", all(is_video(x) for x in v[key]) and len(v[key]) == a["media_counts"]["video"],
          f"{len(v[key])} vs {a['media_counts']['video']}")
    check(f"{name}: counts stay the same with a filter", i.get("media_counts") == a["media_counts"] == v.get("media_counts"))
    return a, i, v


def keys_of(path):
    return {g["key"] for g in req("GET", path)["groups"]}


def main():
    code, _, _ = E.raw_post("/api/login", {"username": E.USER, "password": E.PASS}, use_jar=True)
    check("login", code == 200)
    req("PUT", "/api/prefs", {"dry_run": True})

    # ---- lists
    a, i, v = typed("review", "/api/review?limit=100000")
    check("review: synthetic library has photos and videos", a["media_counts"]["image"] > 0 and a["media_counts"]["video"] > 0,
          str(a["media_counts"]))
    typed("broken files", "/api/broken")
    typed("suggestions", "/api/suggest")
    typed("cleanup view", "/api/cleanup/items")

    # live photo: the picture with the .MOV companion is one photo entry
    live = [x for x in a["items"] if x.get("companion")]
    check("live photo pair present in the synthetic library", bool(live))
    if live:
        lp = live[0]
        ids_i = {x["id"] for x in i["items"]}
        ids_v = {x["id"] for x in v["items"]}
        check("live photo counts as a photo (in ?media=image, not in ?media=video)", lp["id"] in ids_i and lp["id"] not in ids_v)
        stem = lp["path"].rsplit(".", 1)[0]
        check("live photo video is not a separate video entry",
              not any(x["path"].rsplit(".", 1)[0] == stem for x in v["items"]), stem)

    # ---- duplicates: groups typed by their content (a group with a video is a video group)
    d = req("GET", "/api/dupes?mode=all&limit=100000")
    di = req("GET", "/api/dupes?mode=all&limit=100000&media=image")
    dv = req("GET", "/api/dupes?mode=all&limit=100000&media=video")
    mc = d.get("media_counts") or {}
    check("dupes: media_counts in groups (all = photos + videos)", mc.get("all") == mc.get("image", 0) + mc.get("video", 0)
          and mc.get("all") == d["total"], f"{mc} total={d['total']}")
    check("dupes: video duplicates present", mc.get("video", 0) > 0, str(mc))
    check("dupes: ?media=video only video groups", dv["groups"] and all(g.get("media") == "video" for g in dv["groups"])
          and dv["total"] == mc.get("video"))
    check("dupes: ?media=image no video groups", all(g.get("media") != "video" for g in di["groups"]) and di["total"] == mc.get("image"))
    ka, ki, kv = ({g["key"] for g in x["groups"]} for x in (d, di, dv))
    check("dupes: photo and video groups together are all groups", ki | kv == ka and not ki & kv)

    # rule "keep folder A, remove from folder B" on a group with copies in two folders: planned with
    # the filter of its type, never with the other type
    two = [g for g in d["groups"] if len({x["folder"] for x in g["items"]}) > 1]
    g0 = next((g for g in two if g.get("media") == "video"), None) or (two[0] if two else None)
    check("a duplicate group with copies in two folders", g0 is not None, str(len(two)))
    if g0:
        gf = sorted({x["folder"] for x in g0["items"]})
        body = {"mode": "all", "keep_folder": gf[0], "remove_folder": gf[1]}
        own = g0.get("media") or "image"
        other = "image" if own == "video" else "video"
        pa = req("POST", "/api/dupes/rule/preview", body)
        po = req("POST", f"/api/dupes/rule/preview?media={own}", body)
        px = req("POST", f"/api/dupes/rule/preview?media={other}", body)
        ko, kx = {g["key"] for g in po["groups"]}, {g["key"] for g in px["groups"]}
        check(f"rule preview ?media={own} plans the {own} group", g0["key"] in ko, str(len(ko)))
        check(f"rule preview ?media={other} never plans it", g0["key"] not in kx)
        check("rule preview: only groups of the chosen type", ko <= (kv if own == "video" else ki) and kx <= (ki if own == "video" else kv))
        check("rule preview: both types together = the unfiltered plan", {g["key"] for g in pa["groups"]} == ko | kx)
        check(f"rule preview ?media={own} removes only {own}s", all((x.get("media") or "image") == own for x in po["remove"]))

    # ---- broken files: "replace all" only for the chosen type (dry run, nothing written)
    b = req("GET", "/api/broken")
    cand = [x for x in b["items"] if not x["accepted"] and x["severity"] == "certain" and x.get("best")
            and not x["best"]["rejected"]]
    ri = req("POST", "/api/actions/replace_bulk?media=image", {"dry_run": True})
    rv = req("POST", "/api/actions/replace_bulk?media=video", {"dry_run": True})
    ra = req("POST", "/api/actions/replace_bulk", {"dry_run": True})
    check("replace all: dry run", ri["dry_run"] and rv["dry_run"] and ra["dry_run"])
    check("replace all ?media=image + ?media=video = all", len(ri["plan"]) + len(rv["plan"]) == len(ra["plan"]),
          f"{len(ri['plan'])}+{len(rv['plan'])} vs {len(ra['plan'])}")
    check("replace all ?media=video plans only video replacements",
          len(rv["plan"]) == sum(1 for x in cand if is_video(x)), f"{len(rv['plan'])}")

    # ---- basket: list per type, finishing with the ids of the filtered type
    fresh = req("GET", "/api/review?unreviewed=1&limit=100000")["items"]
    img = next((x for x in fresh if not is_video(x) and not x.get("companion")), None)
    vid = next((x for x in fresh if is_video(x)), None)
    check("unreviewed photo and video for the basket test", img is not None and vid is not None)
    if img and vid:
        ids = [img["id"], vid["id"]]
        try:
            req("POST", "/api/bins/put", {"ids": ids, "bin": "keep"})
            bv = req("GET", "/api/bins?media=video")
            ba = req("GET", "/api/bins")
            check("basket ?media=video: only videos in both columns",
                  all(is_video(x) for x in bv["keep"] + bv["remove"]) and vid["id"] in {x["id"] for x in bv["keep"]})
            check("basket: media_counts over both columns", ba["media_counts"]["all"] == len(ba["keep"]) + len(ba["remove"])
                  and ba["media_counts"] == bv["media_counts"])
            n = req("POST", "/api/bins/finish", {"ids": [x["id"] for x in bv["keep"]]})["count"]
            after = {x["id"] for x in req("GET", "/api/bins")["keep"]}
            check("finish with the video filter: the video left the basket, the photo stays",
                  vid["id"] not in after and img["id"] in after and n == len(bv["keep"]), f"n={n}")
            kept = {x["id"] for x in req("GET", "/api/kept")["items"]}
            check("finished video is marked as kept, the photo not", vid["id"] in kept and img["id"] not in kept)
        finally:
            req("POST", "/api/bins/put", {"ids": ids, "bin": None})
            req("POST", "/api/reviewed/reset", {"scope": {"kind": "selection", "ids": ids}, "include_keep": True})
        kept = {x["id"] for x in req("GET", "/api/kept")["items"]}
        check("basket test taken back (no marks, not in the basket)", vid["id"] not in kept and not
              ({x["id"] for x in req("GET", "/api/bins")["keep"]} & set(ids)))

    # ---- selection library (if built): list per type
    sel = req("GET", "/api/library/selection?limit=1000", expect=None)
    if isinstance(sel, dict) and "items" in sel and sel.get("total"):
        typed("selection library", "/api/library/selection?limit=1000")
    else:
        print("  (selection library not set up here: covered by ui_media_filter / e2e_library)")

    failed = [r for r in E.results if not r[1]]
    print(f"\n{len(E.results) - len(failed)}/{len(E.results)} checks passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
