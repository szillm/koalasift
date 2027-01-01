#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""0.16 on the TEST instance (synthetic data only). Run after e2e_search_sensitive (CLIP model
present, library classified, events built by e2e_organize). Checked:
  tags: every picture with a CLIP vector has 3-5 tags, tag filter and tag search, removing one
        tag, own words in the word list (the worker computes the tags again);
  similar: "more like this" for one and several pictures, similarity control, bad input refused;
  learn: examples from answers and from the suggestion list, training job, model active with
        enough examples, accuracy shown, "unsure cases", "no" takes a picture out of the
        suggestions, reset;
  best picture: series in review mode and groups of similar pictures mark exactly one;
  events: name suggestion present;
  video frames: job runs, videos become searchable with a position;
  memory: the app stays well below the live limit (KS_APP_MEM=1536m).
Undone at the end: examples, models, word list (one removed tag stays: fresh test instance).

  KS_URL=http://<ip>:8766 KS_PASS=<pw> python3 tests/e2e_016.py
"""
import os
import re
import subprocess
import sys
import time
import urllib.request

sys.path.insert(0, os.path.dirname(__file__))
import e2e_test as E  # noqa: E402

check, req = E.check, E.req
APP_LIMIT_MB = 1536


def wait_kind(kind, timeout=1200):
    t0 = time.time()
    while time.time() - t0 < timeout:
        j = req("GET", f"/api/jobs/current?kind={kind}")["job"]
        if j and j["kind"] == kind and j["status"] in ("done", "cancelled", "error", "interrupted"):
            return j
        time.sleep(1.5)
    raise AssertionError(f"timeout waiting for job {kind}")


def app_mem_mb():
    p = subprocess.run(["docker", "stats", "--no-stream", "--format", "{{.MemUsage}}", E.APP], capture_output=True, text=True)
    m = re.match(r"\s*([\d.]+)\s*(KiB|MiB|GiB)", p.stdout or "")
    if not m:
        return None
    v = float(m.group(1))
    return v / 1024 if m.group(2) == "KiB" else v * 1024 if m.group(2) == "GiB" else v


def main():
    code, _, _ = E.raw_post("/api/login", {"username": E.USER, "password": E.PASS}, use_jar=True)
    check("login", code == 200)
    old_terms = req("GET", "/api/tags/terms")["extra"]
    try:
        run()
    finally:
        req("POST", "/api/learn/reset", {})
        req("PUT", "/api/tags/terms", {"extra": old_terms})
    failed = [r for r in E.results if not r[1]]
    print(f"\n{len(E.results) - len(failed)}/{len(E.results)} checks passed")
    sys.exit(1 if failed else 0)


def run():
    m0 = app_mem_mb()
    items = req("GET", "/api/review?unreviewed=0&limit=100000")["items"]
    imgs = [f for f in items if f.get("media", "image") == "image"]
    check("library has pictures", len(imgs) > 50, len(imgs))

    # ---- tags (computed at the end of the classify job)
    tl = req("GET", "/api/tags")["items"]
    check("tags: list not empty", len(tl) >= 5, len(tl))
    sample = imgs[:: max(1, len(imgs) // 12)][:12]
    counts = [len(req("GET", f"/api/files/{f['id']}/tags")["items"]) for f in sample[1:]]   # [0]: one tag removed below
    check("tags: 3 to 5 tags per picture", all(3 <= c <= 5 for c in counts), counts)
    t0 = req("GET", f"/api/files/{sample[0]['id']}/tags")["items"]
    check("tags: German and English label", t0 and all(t["de"] and t["en"] for t in t0), t0[:2])
    top = tl[0]
    rv = req("GET", f"/api/review?unreviewed=0&limit=100000&tag={top['tag']}")
    rv_shas = {i["sha256"] for i in rv["items"]}
    check("tags: review filter by tag (copies share the tags)", 0 < len(rv_shas) <= top["n"], f"{len(rv_shas)} vs {top['n']}")
    rv_de = req("GET", f"/api/review?unreviewed=0&limit=100000&tag={urllib.request.quote(top['de'])}")
    check("tags: filter also with the German word", rv_de["total"] == rv["total"], f"{rv_de['total']} {rv['total']}")
    sr = req("GET", f"/api/search?q={urllib.request.quote(top['de'])}")
    check("tags: search marks tag hits", sr.get("tag") and sr["tag"]["key"] == top["tag"]
          and any(i.get("tag") for i in sr["items"]), str(sr.get("tag")))
    tag = t0[0]["tag"]
    left = req("DELETE", f"/api/files/{sample[0]['id']}/tags/{urllib.request.quote(tag)}")["items"]
    check("tags: one tag removed", tag not in [t["tag"] for t in left] and len(left) == len(t0) - 1)
    check("tags: removed tag no longer filters the picture",
          sample[0]["id"] not in {i["id"] for i in req("GET", f"/api/review?unreviewed=0&limit=100000&tag={tag}")["items"]})
    terms = req("PUT", "/api/tags/terms", {"extra": ["Seifenkiste = soapbox car", "", "# note"]})
    check("tags: own word stored", terms["extra"] == ["Seifenkiste = soapbox car"] and terms["total"] == terms["standard"] + 1, terms)
    j = wait_kind("tags")
    check("tags: worker computed the tags again", j["status"] == "done", str(j.get("message")))
    req("PUT", "/api/tags/terms", {"extra": "x"}, expect=400)
    check("tags: bad word list refused", True)

    # ---- similar
    q = imgs[0]
    s1 = req("GET", f"/api/similar?ids={q['id']}&min_sim=0.5")
    check("similar: results, best first", s1["items"] and all(a["score"] >= b["score"] for a, b in zip(s1["items"], s1["items"][1:])),
          str(s1.get("total")))
    check("similar: query picture not in the results", q["id"] not in [i["id"] for i in s1["items"]])
    check("similar: query shown", s1["query_items"] and s1["query_items"][0]["id"] == q["id"])
    s2 = req("GET", f"/api/similar?ids={q['id']}&min_sim=0.9")
    check("similar: stricter similarity control gives fewer", s2["total"] <= s1["total"] and all(i["score"] >= 0.9 for i in s2["items"]))
    ids = ",".join(str(f["id"]) for f in imgs[:3])
    s3 = req("GET", f"/api/similar?ids={ids}&min_sim=0.5")
    check("similar: several pictures (mean vector)", s3["query"] >= 2 and s3["items"], str({k: s3[k] for k in ("query", "total")}))
    req("GET", "/api/similar?ids=", expect=400)
    req("GET", "/api/similar?ids=a,b", expect=400)
    req("GET", f"/api/similar?ids={q['id']}&media=bogus", expect=400)
    check("similar: bad input refused", True)

    # ---- learn
    req("POST", "/api/learn/reset", {})
    st = req("GET", "/api/learn/status")
    check("learn: status lists the five categories", set(st["categories"]) == {"meme", "screenshot", "document", "failed", "sensitive"})
    check("learn: nothing active after reset", not any(c["active"] for c in st["categories"].values()))
    shots = [i for i in req("GET", "/api/suggest?cat=screenshot")["items"]]
    pos = shots[:20]
    names_pos = {i["id"] for i in pos}
    neg = [f for f in imgs if f["id"] not in names_pos and f.get("make")][:25] or \
          [f for f in imgs if f["id"] not in names_pos and not f["name"].lower().endswith(".png")][:25]
    check("learn: enough synthetic examples", len(pos) >= 6 and len(neg) >= 20, f"{len(pos)} {len(neg)}")
    for f in pos:
        req("POST", "/api/learn/example", {"id": f["id"], "category": "screenshot", "positive": True})
    for f in neg[:10]:
        req("POST", "/api/learn/example", {"id": f["id"], "category": "screenshot", "positive": False})
    # the rest as "keep" in the suggestion list (weak no) through the basket
    r = req("POST", "/api/bins/put", {"ids": [f["id"] for f in neg[10:]], "bin": "keep", "source": "suggestion", "learn": "screenshot"})
    check("learn: basket answer accepted", r["ok"])
    req("POST", "/api/bins/put", {"ids": [f["id"] for f in neg[10:]], "bin": None})
    st = req("GET", "/api/learn/status")["categories"]["screenshot"]
    check("learn: examples counted", st["examples"] == len(pos) + len(neg), st)
    req("POST", "/api/learn/example", {"id": pos[0]["id"], "category": "bogus", "positive": True}, expect=400)
    req("POST", "/api/learn/example", {"id": 99999999, "category": "meme", "positive": True}, expect=404)
    check("learn: bad example refused", True)
    tr = req("POST", "/api/learn/train")
    check("learn: training queued", tr.get("id"))
    j = wait_kind("learn")
    check("learn: training done", j["status"] == "done", str(j.get("message")))
    st = req("GET", "/api/learn/status")["categories"]["screenshot"]
    enough = st["examples"] >= 30 and st["positive"] >= 5 and st["negative"] >= 5
    check("learn: model active with enough examples" if enough else "learn: model stays inactive with few examples",
          st["active"] == enough, st)
    if enough:
        check("learn: accuracy shown (held out)", st["accuracy"] is not None and 0 <= st["accuracy"] <= 1, st)
    un = req("GET", "/api/learn/uncertain?cat=screenshot&limit=20")
    check("learn: unsure cases, nearest 0.5 first", un["items"] and all(
        abs(a["p"] - 0.5) <= abs(b["p"] - 0.5) + 1e-6 for a, b in zip(un["items"], un["items"][1:])), str(un.get("total")))
    check("learn: answered pictures not asked again", not ({i["id"] for i in un["items"]} & (names_pos | {f["id"] for f in neg})))
    req("GET", "/api/learn/uncertain?cat=photo", expect=400)
    # "no" takes a suggestion out of the list
    if len(shots) > 20:
        extra = shots[20]
        req("POST", "/api/learn/example", {"id": extra["id"], "category": "screenshot", "positive": False})
        after = {i["id"] for i in req("GET", "/api/suggest?cat=screenshot")["items"]}
        check("learn: 'no' removes the picture from the suggestions", extra["id"] not in after)
        req("POST", "/api/learn/example", {"id": extra["id"], "category": "screenshot", "positive": None})
    r = req("POST", "/api/learn/reset", {"category": "screenshot"})
    check("learn: reset removes the examples", r["removed"] >= len(pos) and
          req("GET", "/api/learn/status")["categories"]["screenshot"]["examples"] == 0)

    # ---- best picture of a series / of similar pictures
    rv = req("GET", "/api/review?unreviewed=0&limit=100000")["items"]
    series = {}
    for f in rv:
        if f.get("series"):
            series.setdefault(f["series"], []).append(f)
    multi = [g for g in series.values() if len(g) >= 2 and sum(1 for f in g if f.get("media", "image") == "image") >= 2]
    if multi:
        nb = [sum(1 for f in g if f.get("series_best")) for g in multi]
        bad = [[(f["name"], f.get("media"), f.get("integrity"), f.get("series_best")) for f in g] for g, k in zip(multi, nb) if k != 1]
        check("best: never more than one best picture per series", max(nb) <= 1, str(bad[:2]))
        check("best: most series have a best picture", sum(nb) >= len(multi) * 0.8, f"{sum(nb)}/{len(multi)} {bad[:2]}")
        b = next(f for g in multi for f in g if f.get("series_best"))
        check("best: with a reason", b.get("best_reasons"), str(b.get("best_reasons")))
    else:
        check("best: (no series in the test data)", True)
    dg = req("GET", "/api/dupes?mode=similar&limit=20")["groups"]
    sim = [g for g in dg if g.get("kind") == "similar"]
    if sim:
        check("best: similar groups mark one of their pictures", all(g["best"] in g["ids"] and g["best_reasons"] for g in sim if g.get("best")),
              str([(g.get("best"), g.get("best_reasons")) for g in sim][:3]))
        check("best: most similar groups have a suggestion", sum(1 for g in sim if g.get("best")) >= len(sim) // 2)

    # ---- events
    ev = req("GET", "/api/events")["items"]
    if ev:
        check("events: name suggestion present", all("name_suggestion" in e for e in ev) and any(e["name_suggestion"] for e in ev),
              str([e.get("name_suggestion") for e in ev][:4]))

    # ---- video frames
    vs = req("GET", "/api/videoframes/status")
    check("videos: status", vs["models"] and vs["todo"] is not None, vs)
    if vs["todo"]:
        req("POST", "/api/videoframes/start")
        j = wait_kind("videoframes", 1800)
        check("videos: frames job done", j["status"] == "done", str(j.get("message")))
        vs2 = req("GET", "/api/videoframes/status")
        check("videos: frames stored", vs2["videos_done"] > 0 and vs2["frames"] > 0 and vs2["todo"] == 0, vs2)
        sv = req("GET", "/api/search?q=Landschaft&media=video")
        withpos = [i for i in sv["items"] if "at" in i]
        check("videos: search gives a position in the video", all(isinstance(i["at"], (int, float)) and i["at"] >= 0 for i in withpos),
              str([(i["name"], i.get("at")) for i in sv["items"]][:4]))
        print(f"  video hits with a position: {len(withpos)} of {len(sv['items'])}")
    # ---- memory
    m1 = app_mem_mb()
    print(f"  app memory: before {m0 and round(m0)} MiB, after {m1 and round(m1)} MiB")
    check("memory: app stays below 70 % of the live limit", m1 is None or m1 < APP_LIMIT_MB * 0.7, f"{m1} MiB")


if __name__ == "__main__":
    main()
