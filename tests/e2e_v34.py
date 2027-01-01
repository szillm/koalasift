#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""V3 + V4 test: suggestions for worthless images and the click-through mode, against the
TEST instance after tests/e2e_test.py and tests/e2e_faces.py. Never against real data.

  KS_URL=http://<ip>:8766 KS_PASS=<pw> python3 tests/e2e_v34.py
"""
import os
import sys
import time
import urllib.parse

sys.path.insert(0, os.path.dirname(__file__))
import e2e_test as E  # noqa: E402

check, req, U = E.check, E.req, E.U
REG = f"{U}/Regression/Heil"


def wait_job(kind, timeout=3600):
    t0 = time.time()
    while time.time() - t0 < timeout:
        j = req("GET", f"/api/jobs/current?kind={kind}")["job"]
        if j and j["kind"] == kind and j["status"] not in ("queued", "running", "paused"):
            return j
        time.sleep(2)
    raise AssertionError("timeout")


def sugg(**kw):
    return req("GET", "/api/suggest?" + urllib.parse.urlencode(kw))


def main():
    code, _, out = E.raw_post("/api/login", {"username": E.USER, "password": E.PASS}, use_jar=True)
    check("login", code == 200, f"{code} {out}")
    if not E.files_in(REG):                                               # scanned in e2e_test, select again
        req("POST", "/api/folders/toggle", {"path": f"{U}/Regression"})
    check("regression folder selected", len(E.files_in(REG)) > 5)

    # ---- V3 without models: heuristics only, nothing automatic
    st = req("GET", "/api/suggest/status")
    check("V3: nothing classified by itself", st["done"] == 0 and st["to_process"] > 100, str(st))
    s0 = sugg()
    shots = [i for i in s0["items"] if i["category"] == "screenshot"]
    check("V3 heuristics: screenshots found by file name", any("Screenshot" in i["name"] for i in shots)
          and all(i["reasons"] for i in shots), str([(i["name"], i["reasons"]) for i in shots[:3]]))
    if not st["models"]:
        out = req("POST", "/api/suggest/start", expect=409)
        check("V3: start without models refused (409)", "Modelle" in out["detail"])
        req("POST", "/api/suggest/models")
        j = wait_job("clipmodels", 1800)
        check("V3: CLIP models downloaded by button", j["status"] == "done", f"{j['status']} {j.get('message')}")
    req("POST", "/api/suggest/start")
    j = wait_job("classify")
    check("V3: classification done", j["status"] == "done" and j["done"] == st["to_process"] and not j["errors"],
          f"{j['status']} {j['done']}/{j['total']} err={j['errors']} {j.get('message')}")
    st2 = req("GET", "/api/suggest/status")
    check("V3: all images of the selection classified", st2["to_process"] == 0 and st2["done"] >= st["to_process"], str(st2))

    s1 = sugg()
    by_path = {i["path"]: i for i in s1["items"]}
    print("  counts:", s1["counts"])
    reg = {c["path"]: c for c in __import__("json").load(open(os.environ.get("KS_REGRESSION", "data/synth/regression.json")))}
    junk = [p for p, c in reg.items() if c.get("kind") == "meme"]
    hit = [p for p in junk if p in by_path and by_path[p]["category"] in ("meme", "screenshot", "greeting")]
    check("V3: quote images, memes and text posts are suggested (former false 'broken' images)",
          len(hit) >= len(junk) - 1, f"{len(hit)}/{len(junk)}: " + str({p.rsplit('/', 1)[-1]: by_path.get(p, {}).get('category') for p in junk}))
    for p in hit[:3]:
        print("   ", p.rsplit("/", 1)[-1], by_path[p]["category"], by_path[p]["score"], by_path[p]["reasons"])
    boards = [p for p, c in reg.items() if c["note"] == "Whiteboard"]
    check("V3: whiteboards land in 'Notizen & Dokumente' (if suggested at all)",
          all(by_path[p]["category"] == "document" for p in boards if p in by_path),
          str({p.rsplit('/', 1)[-1]: by_path.get(p, {}).get('category') for p in boards}))
    bottle = [p for p, c in reg.items() if c["note"] == "Flasche"]
    check("V3: the bottle photo is not a meme/screenshot", bottle and
          all(by_path.get(p, {}).get("category") not in ("meme", "screenshot", "greeting") for p in bottle),
          str([by_path.get(p) and (by_path[p]["category"], by_path[p]["score"]) for p in bottle]))
    event = [f for f in E.files_in(f"{U}/Fotos/Event")]
    ev_sugg = [f for f in event if f["path"] in by_path and by_path[f["path"]]["category"] != "poor"]
    check("V3: event photos with people are rarely suggested (< 10 %)", len(ev_sugg) <= max(1, len(event) // 10),
          f"{len(ev_sugg)}/{len(event)} " + str([(by_path[f['path']]['category'], by_path[f['path']]['score']) for f in ev_sugg[:4]]))
    check("V3: every suggestion has a reason and a score", all(i["reasons"] and 0 < i["score"] <= 1 for i in s1["items"]))

    # person marks feed in
    persons = req("GET", "/api/persons")["items"]
    target = next((p for p in persons if p["mark"] == "keep"), persons[0])
    req("PUT", f"/api/persons/{target['id']}", {"mark": "keep"})
    shas_keep = {f["sha256"] for f in req("GET", f"/api/files?person={target['id']}")["items"]}
    s2 = sugg()
    check("V3: images with a 'keep' person are never suggested",
          not [i for i in s2["items"] if i["sha256"] in shas_keep], str(s2["counts"]))
    check("V3: protected count reported", s2["counts"]["protected"] >= 1 or not shas_keep, str(s2["counts"]))
    # keep flag
    victim = s2["items"][0]
    req("POST", "/api/actions/flag", {"ids": [victim["id"]], "flag": "keep"})
    check("V3: 'Behalten' removes it from the suggestions", all(i["id"] != victim["id"] for i in sugg()["items"]))
    # category + person filter
    m = sugg(cat="meme")
    check("V3: category filter", all(i["category"] == "meme" for i in m["items"]) and m["total"] == m["counts"]["meme"])
    other = next((p for p in persons if p["id"] != target["id"]), None)
    if other:
        so = req("GET", f"/api/suggest?person={other['id']}")
        shas_o = {f["sha256"] for f in req("GET", f"/api/files?person={other['id']}")["items"]}
        check("V3: person filter", all(i["sha256"] in shas_o for i in so["items"]))

    # ---- V4 click-through
    r_all = req("GET", "/api/review?" + urllib.parse.urlencode({"folder": f"{U}/Fotos", "unreviewed": 0}))
    r_un = req("GET", "/api/review?" + urllib.parse.urlencode({"folder": f"{U}/Fotos", "unreviewed": 1}))
    check("V4: folder filter (recursive)", r_all["total"] > 50 and all(i["path"].startswith(f"{U}/Fotos/") for i in r_all["items"]),
          str(r_all["total"]))
    first = r_un["items"][0]
    req("POST", "/api/actions/flag", {"ids": [first["id"]], "flag": "reviewed"})
    r_un2 = req("GET", "/api/review?" + urllib.parse.urlencode({"folder": f"{U}/Fotos", "unreviewed": 1}))
    check("V4: 'nicht gesichtet' drops a reviewed image", r_un2["total"] == r_un["total"] - 1
          and all(i["id"] != first["id"] for i in r_un2["items"]), f"{r_un2['total']} vs {r_un['total']}")
    r_cat = req("GET", "/api/review?" + urllib.parse.urlencode({"cat": "screenshot"}))
    check("V4: category filter = suggestions of the category", r_cat["total"] == sugg(cat="screenshot")["total"]
          and all(i["category"] == "screenshot" for i in r_cat["items"]))
    r_p = req("GET", "/api/review?" + urllib.parse.urlencode({"person": target["id"]}))
    check("V4: person filter", r_p["total"] == len(shas_keep) or all(i["sha256"] in shas_keep for i in r_p["items"]),
          f"{r_p['total']} vs {len(shas_keep)}")
    check("V4: combined filters (folder + person + not reviewed)", all(
        i["path"].startswith(f"{U}/Fotos/") and i["sha256"] in shas_keep and not i["reviewed"]
        for i in req("GET", "/api/review?" + urllib.parse.urlencode(
            {"folder": f"{U}/Fotos", "person": target["id"], "unreviewed": 1}))["items"]))
    req("POST", "/api/actions/flag", {"ids": [first["id"]], "flag": "reviewed", "on": False})
    check("no job running afterwards", req("GET", "/api/jobs/current")["job"]["status"] == "done")

    failed = [r for r in E.results if not r[1]]
    print(f"\n{len(E.results) - len(failed)}/{len(E.results)} checks passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
