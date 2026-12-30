#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Video support against the TEST instance (synthetic library from tests/fixtures/generate.py,
after tests/e2e_test.py scanned "Fotos" and "Sicherung"). Never against real data.

  KS_URL=http://<ip>:8766 KS_PASS=<pw> python3 tests/e2e_videos.py

Checks: metadata (duration, size with rotation, date) and poster frame, the live photo video
stays a companion, a truncated video is broken, exact and similar video duplicates with the
best copy, the video hints (suggestions, /api/videos filters), HTTP range requests for
playback, and remove -> cleanup folder -> undo / basket -> restore.
"""
import os
import sys
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(__file__))
import e2e_test as E  # noqa: E402

check, req, U = E.check, E.req, E.U


def get_raw(path, headers=None):
    r = urllib.request.Request(E.URL + path, headers=headers or {})
    try:
        with E.opener.open(r, timeout=60) as resp:
            return resp.status, dict(resp.headers), resp.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read()


def by_name(items, name, folder=None):
    return next((i for i in items if i["name"] == name and (folder is None or i["folder"].endswith(folder))), None)


def main():
    code, _, out = E.raw_post("/api/login", {"username": E.USER, "password": E.PASS}, use_jar=True)
    check("login", code == 200, f"{code} {out}")
    for b in ("remove", "keep"):                      # clean basket
        bb = req("GET", "/api/bins")[b]
        if bb:
            req("POST", "/api/bins/put", {"ids": [f["id"] for f in bb], "bin": None})

    v = req("GET", "/api/videos?filter=all")
    items = v["items"]
    names = sorted(i["name"] for i in items)
    check("videos: all generated videos listed (8)", len(items) == 8 and v["counts"]["all"] == 8, str(names))
    check("videos: every item is a video", all(i["media"] == "video" for i in items))

    # ---- metadata + poster
    a = by_name(items, "VID_20220514_101530.mp4", "Fotos/Videos")
    check("metadata: duration, size, fps, codec", a and abs(a["duration"] - 6) < 0.3 and (a["width"], a["height"]) == (320, 240)
          and round(a["fps"]) == 10 and a["codec"] == "h264", str({k: a.get(k) for k in ("duration", "width", "height", "fps", "codec")} if a else None))
    # creation_time is UTC (phones write it so); KoalaSift shows it in the instance's time zone
    check("metadata: date from creation_time (UTC -> local time)", a and (a["taken_at"] or "").startswith("2022-05-14T")
          and a["taken_at"][13:19] == ":15:30", a and a["taken_at"])
    rot = by_name(items, "VID_20221002_110344.mp4")
    check("metadata: rotation applied to width/height", rot and (rot["width"], rot["height"]) == (240, 320),
          rot and f"{rot['width']}x{rot['height']}")
    code, hd, body = get_raw(f"/api/thumb/{a['sha256']}.webp")
    check("poster frame: thumbnail served", code == 200 and body[:4] == b"RIFF" and len(body) > 500, f"{code} {len(body)}")
    code, hd, body = get_raw(f"/api/preview/{a['id']}")
    check("poster frame: preview served", code == 200 and len(body) > 500, f"{code} {hd.get('content-type')}")
    check("integrity: normal clips are ok", all(i["integrity"] == "ok" for i in items if i["name"] != "VID_20221120_093000.mp4"),
          str([(i["name"], i["integrity"]) for i in items if i["integrity"] != "ok"]))

    # ---- live photo video stays a companion
    handy = E.files_in(f"{U}/Fotos/Handy")
    check("live photo: .MOV is not listed as a file of its own", not [f for f in handy if f["name"].lower().endswith(".mov")])
    check("live photo: .MOV is the companion of its picture", any((f.get("companion") or "").endswith(".MOV") for f in handy))
    check("live photo: .MOV is not a video", not [i for i in items if i["name"].lower().endswith(".mov")])

    # ---- broken video
    br = by_name(items, "VID_20221120_093000.mp4")
    check("broken video: detected as broken (certain)", br and br["integrity"] != "ok" and br["severity"] == "certain",
          br and f"{br['integrity']} {br['severity']} {br.get('integrity_detail')}")
    lists = [req("GET", f"/api/broken?kind={k}")["items"] for k in ("with", "unsure", "without")]
    check("broken video: listed on the broken page", any(x["id"] == br["id"] for lst in lists for x in lst))

    # ---- duplicates
    d = req("GET", "/api/dupes?mode=all&min_size=2&offset=0&limit=100000")
    b_orig = by_name(items, "VID_20220812_174205.mp4", "Fotos/Videos")
    b_copy = by_name(items, "VID_20220812_174205.mp4", "Sicherung/Videos")
    g = next((g for g in d["groups"] if b_orig["id"] in g["ids"]), None)
    check("dupes: byte copy grouped as exact", g and b_copy["id"] in g["ids"] and g["kind"] == "exact", g and g["kind"])
    check("dupes: exact group keeps the original folder", g and g["keep"] == b_orig["id"], g and str(g["keep_reasons"]))
    wa = by_name(items, "VID-20220514-WA0001.mp4")
    g = next((g for g in d["groups"] if a["id"] in g["ids"]), None)
    check("dupes: re-encoded WhatsApp copy grouped as similar", g and wa["id"] in g["ids"] and g["kind"] == "similar",
          g and f"{g['kind']} {g['ids']}")
    check("dupes: best copy = higher resolution original", g and g["keep"] == a["id"], g and str(g["keep_reasons"]))
    check("dupes: only videos in video groups", g and all(f["media"] == "video" for f in g["items"]))
    others = [x for x in items if x["id"] not in (a["id"], wa["id"], b_orig["id"], b_copy["id"])]
    check("dupes: different clips are not grouped", not any(sum(o["id"] in gg["ids"] for o in others) > 1 for gg in d["groups"]))
    check("dupes: WhatsApp copy dated from its name", (wa["taken_at"] or "").startswith("2022-05-14"), wa["taken_at"])

    # ---- hints and filters
    def ids(f):
        return {i["name"] for i in req("GET", f"/api/videos?filter={f}")["items"]}
    check("filter 'short': the 2 s clip", ids("short") == {"VID_20220903_120001.mp4"}, str(ids("short")))
    scr = ids("screen")
    check("filter 'screen': the screen recording", len(scr) == 1 and next(iter(scr)).startswith("Screen Recording"), str(scr))
    check("filter 'whatsapp': the forwarded clip", ids("whatsapp") == {"VID-20220514-WA0001.mp4"}, str(ids("whatsapp")))
    sim = ids("similar")
    nsim = len(req("GET", "/api/videos?filter=similar")["items"])
    check("filter 'similar': both duplicate pairs (4 videos)", {"VID_20220514_101530.mp4", "VID-20220514-WA0001.mp4", "VID_20220812_174205.mp4"} <= sim
          and nsim == 4, f"{sim} {nsim}")
    check("filter counts match the lists", all(v["counts"][f] == len(req("GET", f"/api/videos?filter={f}")["items"])
                                               for f in ("short", "screen", "whatsapp", "similar")), str(v["counts"]))
    req("GET", "/api/videos?filter=bogus", expect=400)
    check("filter: unknown filter refused", True)
    reasons = {}
    for cat in ("screenshot", "poor", "whatsapp", "meme"):
        for it in req("GET", f"/api/suggest?cat={cat}")["items"]:
            if it.get("media") == "video":
                reasons.setdefault(it["name"], []).extend(it.get("reasons") or [])
    flat = {k: " ".join(r if isinstance(r, str) else str(r) for r in v_) for k, v_ in reasons.items()}
    scr_name = next(iter(scr))
    check("suggestions: screen recording with its reason", "Bildschirmaufnahme" in flat.get(scr_name, ""), str(flat.get(scr_name)))
    check("suggestions: very short video with its reason", "sehr kurzes Video" in flat.get("VID_20220903_120001.mp4", ""),
          str(flat.get("VID_20220903_120001.mp4")))

    # ---- playback: HTTP range
    code, hd, body = get_raw(f"/api/original/{a['id']}")
    full = len(body)
    check("original: video served with video mime type", code == 200 and hd.get("content-type", "").startswith("video/mp4")
          and full == a["size"], f"{code} {hd.get('content-type')} {full}")
    code, hd, body = get_raw(f"/api/original/{a['id']}", {"Range": "bytes=100-1099"})
    check("original: range request -> 206 with Content-Range", code == 206 and len(body) == 1000
          and hd.get("content-range") == f"bytes 100-1099/{full}", f"{code} {hd.get('content-range')} {len(body)}")
    code, hd, body = get_raw(f"/api/original/{a['id']}", {"Range": f"bytes={full - 10}-"})
    check("original: open-ended range (seek to the end)", code == 206 and len(body) == 10, f"{code} {len(body)}")
    check("original: accept-ranges announced", get_raw(f"/api/original/{a['id']}")[1].get("accept-ranges") == "bytes")

    # ---- remove -> cleanup folder -> undo, basket -> apply -> restore
    short = by_name(items, "VID_20220903_120001.mp4")
    before = E.stat(short["path"])
    req("PUT", "/api/prefs", {"dry_run": False, "first_write_ack": True})
    try:
        r = req("POST", "/api/actions/remove", {"ids": [short["id"]], "reason": "e2e video"})
        dst = r["done"][0]["dst"] if r.get("done") else ""
        check("remove: video moved to the cleanup folder", dst.startswith(E.CLEAN) and E.stat(short["path"]) == ""
              and E.stat(dst) == before, f"{dst} {E.stat(dst)}")
        check("remove: video gone from the videos page", not by_name(req("GET", "/api/videos")["items"], short["name"]))
        ci = req("GET", "/api/cleanup/items")
        hit = next((x for x in ci["items"] if x.get("path") == dst or x.get("orig") == short["path"]), None)
        check("cleanup page: removed video listed", hit is not None, str(list(ci.keys())))
        code, _, body = get_raw(f"/api/cleanup/img?path={urllib.request.quote(dst)}&s=s")
        check("cleanup page: poster frame of the moved video", code == 200 and len(body) > 200, str(code))
        req("POST", f"/api/batches/{r['batch_id']}/undo")
        check("undo: video back in place", E.stat(short["path"]) == before and E.stat(dst) == "")
        check("undo: video back on the videos page", by_name(req("GET", "/api/videos")["items"], short["name"]) is not None)

        req("POST", "/api/bins/put", {"ids": [short["id"]], "bin": "remove", "source": "review"})
        bb = req("GET", "/api/bins")
        check("basket: video in 'Wird entfernt'", any(f["id"] == short["id"] and f["media"] == "video" for f in bb["remove"]))
        r = req("POST", "/api/bins/apply", {"ids": [short["id"]]})
        dst = r["done"][0]["dst"] if r.get("done") else ""
        check("basket apply: video moved", dst and E.stat(short["path"]) == "", dst)
        rr = req("POST", "/api/cleanup/restore", {"paths": [dst]})
        check("cleanup restore: video back in place", E.stat(short["path"]) == before and E.stat(dst) == "", str(rr)[:200])
        E.wait_job(120) if req("GET", "/api/jobs/current")["job"] else None
        check("restore: video back on the videos page", by_name(req("GET", "/api/videos")["items"], short["name"]) is not None)
    finally:
        req("PUT", "/api/prefs", {"dry_run": True})
        if E.stat(short["path"]) == "":
            print("WARNING: short video not restored", file=sys.stderr)

    failed = [x for x in E.results if not x[1]]
    print(f"\n{len(E.results) - len(failed)}/{len(E.results)} checks passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
