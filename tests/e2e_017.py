#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""0.17 on the TEST instance (synthetic data only): what is analysed. Run after e2e_016 (CLIP,
faces, text check and video frames ran). Checked:
  register: 13 analyses with explanation data, progress (x of y), last run;
  dependencies: switching CLIP off takes junk/OCR/sensitive/video along, switching sensitive on
        brings OCR and CLIP; job starts of a switched-off analysis are refused (409);
  keep: switched off, the results stay (nothing recomputed when switched on again);
  catch-up: only this analysis, only what is missing (exact duplicates: instant);
  delete: needs a confirmation and a switched-off analysis; after a catch-up the same groups;
  per source: a differing value is marked and kept;
  scan dialog: plan with time/memory, a scan with its own choice leaves the settings alone
        (or saves them), skipped parts keep their last run;
  migration: a copy of this index (0.16 style: switches not set yet) keeps every analysis that
        ran and has nothing to recompute.
Everything switched back at the end.

  KS_URL=http://<ip>:8766 KS_PASS=<pw> python3 tests/e2e_017.py
"""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(__file__))
import e2e_test as E  # noqa: E402

check, req = E.check, E.req


def wait_kind(kind, after_id=0, timeout=1200):
    t0 = time.time()
    while time.time() - t0 < timeout:
        j = req("GET", f"/api/jobs/current?kind={kind}")["job"]
        if j and j["id"] > after_id and j["status"] in ("done", "cancelled", "error", "interrupted"):
            return j
        time.sleep(1)
    raise AssertionError(f"timeout waiting for job {kind}")


def idle(timeout=1200):
    t0 = time.time()
    while time.time() - t0 < timeout:
        j = req("GET", "/api/jobs/current")["job"]
        if not j or j["status"] not in ("queued", "running", "paused"):
            return
        time.sleep(1)
    raise AssertionError("jobs did not finish")


def last_id():
    j = req("GET", "/api/jobs/current")["job"]
    return j["id"] if j else 0


def parts():
    return {p["id"]: p for p in req("GET", "/api/analysis")["parts"]}


def put(pid, on, **kw):
    return req("PUT", "/api/analysis", {"id": pid, "on": on, **kw})


def status(method, path, body=None):
    """HTTP status and detail text of a POST, without failing the run."""
    code, _, out = E.raw_post(path, body or {}, use_jar=True)
    return code, (out.get("detail", "") if isinstance(out, dict) else str(out))


def sql(q):
    """One number from the test instance's index (read only)."""
    py = ("import sqlite3,sys;c=sqlite3.connect('file:/data/index/index.db?mode=ro',uri=True);"
          f"print(c.execute({q!r}).fetchone()[0])")
    return E.sh(E.APP, f'python -c "{py}"')


def main():
    code, _, _ = E.raw_post("/api/login", {"username": E.USER, "password": E.PASS}, use_jar=True)
    check("login", code == 200)
    before = {k: v["on"] for k, v in parts().items()}
    try:
        run()
    finally:
        idle()
        for pid, on in before.items():       # back to how it was
            if pid != "base" and parts()[pid]["on"] != on:
                put(pid, on)
    failed = [r for r in E.results if not r[1]]
    print(f"\n{len(E.results) - len(failed)}/{len(E.results)} checks passed")
    sys.exit(1 if failed else 0)


def run():
    idle()
    # ---- register
    p = parts()
    check("register: 13 analyses", len(p) == 13, list(p))
    check("register: base always on", p["base"]["always"] and p["base"]["on"])
    check("register: sensitive needs OCR and CLIP", set(p["sensitive"]["deps"]) == {"ocr", "clip"}, p["sensitive"]["deps"])
    check("register: model, size, time and memory shown", p["clip"]["model"] == "clip" and p["clip"]["mb"] > 0
          and p["clip"]["sec"] > 0 and p["faces"]["mem"] > 0)
    check("register: video not in 'recommended'", p["video"]["recommended"] is False and p["faces"]["recommended"] is True)
    check("progress: base all scanned", p["base"]["progress"]["done"] == p["base"]["progress"]["total"] > 50, p["base"]["progress"])
    check("progress: CLIP vectors for the pictures", p["clip"]["progress"]["done"] > 50, p["clip"]["progress"])
    faces_ran = int(sql("SELECT COUNT(*) FROM face_scan") or 0) > 0       # the quick chain has no face run
    if faces_ran:
        check("progress: faces searched", p["faces"]["progress"]["done"] > 0, p["faces"]["progress"])
    check("last run: base and CLIP known", p["base"]["last_run"] and p["clip"]["last_run"])
    me = req("GET", "/api/me")
    check("me: switches for the interface", me.get("analysis", {}).get("faces") is True and len(me["analysis"]) == 13)

    # ---- dependencies and refused job starts
    emb = sql("SELECT COUNT(*) FROM ai_scan")
    emb_at = sql("SELECT MAX(at) FROM ai_scan")
    r = put("clip", False)
    check("CLIP off takes junk, OCR, sensitive, video along", set(r["changed"]) == {"junk", "ocr", "sensitive", "video"}, r["changed"])
    check("me: CLIP and junk off", req("GET", "/api/me")["analysis"]["clip"] is False and req("GET", "/api/me")["analysis"]["junk"] is False)
    for path in ("/api/suggest/start", "/api/search/embed", "/api/videoframes/start"):
        c, detail = status("POST", path)
        check(f"start refused while off: {path}", c == 409 and ("ausgeschaltet" in detail or "switched off" in detail), f"{c} {detail}")
    c, detail = status("POST", "/api/analysis/catchup", {"id": "junk"})
    check("catch-up of a switched-off analysis refused", c == 409, f"{c} {detail}")
    sr = req("GET", "/api/search?q=Hund")
    check("content search hidden while CLIP is off", sr["total"] == 0 and sr.get("off") is True, str(sr.get("total")))
    check("results kept while off (vectors, tags)", sql("SELECT COUNT(*) FROM ai_scan") == emb and req("GET", "/api/tags")["items"])
    r = put("sensitive", True)
    check("sensitive on brings OCR and CLIP", set(r["changed"]) == {"ocr", "clip"}, r["changed"])
    for pid in ("junk", "video"):
        put(pid, True)
    check("all back on", all(v["on"] for v in parts().values()))

    # ---- catch-up: nothing recomputed, exact duplicates instant
    idle()
    n0 = last_id()
    r = req("POST", "/api/analysis/catchup", {"id": "clip"})
    j = wait_kind("analysis", n0)
    check("catch-up CLIP: job done", j["status"] == "done", str(j.get("message")))
    check("catch-up CLIP: nothing recomputed (kept vectors)", sql("SELECT COUNT(*) FROM ai_scan") == emb
          and sql("SELECT MAX(at) FROM ai_scan") == emb_at, f"{emb} {emb_at}")
    r = req("POST", "/api/analysis/catchup", {"id": "exact"})
    check("catch-up exact duplicates: instant (part of the base pass)", r.get("instant") is True, r)

    # ---- delete results (similar pictures), then catch up: the same groups again
    groups = req("GET", "/api/dupes?mode=similar&limit=1000")["total"]
    pairs = int(sql("SELECT COUNT(*) FROM sim_pairs"))
    check("similar pairs present", pairs > 0 and groups > 0, f"{pairs} {groups}")
    c, _ = status("POST", "/api/analysis/delete", {"id": "similar", "confirm": True})
    check("delete refused while the analysis is on", c == 409, c)
    put("similar", False)
    c, _ = status("POST", "/api/analysis/delete", {"id": "similar"})
    check("delete refused without confirmation", c == 400, c)
    c, _ = status("POST", "/api/analysis/delete", {"id": "exact", "confirm": True})
    check("delete refused for an analysis without own results", c == 400, c)
    check("switched off, kept: pairs still there", int(sql("SELECT COUNT(*) FROM sim_pairs")) == pairs)
    r = req("POST", "/api/analysis/delete", {"id": "similar", "confirm": True})
    check("delete similar: pairs removed", r["deleted"] == pairs and int(sql("SELECT COUNT(*) FROM sim_pairs")) == 0, r)
    check("delete similar: progress 0", parts()["similar"]["progress"]["done"] == 0)
    put("similar", True)
    idle()
    n0 = last_id()
    req("POST", "/api/analysis/catchup", {"id": "similar"})
    j = wait_kind("analysis", n0)
    check("catch-up similar: job done", j["status"] == "done", str(j.get("message")))
    g2 = req("GET", "/api/dupes?mode=similar&limit=1000")["total"]
    check("catch-up similar: same groups as before", g2 == groups, f"{g2} vs {groups}")
    pr = parts()["similar"]["progress"]
    check("catch-up similar: all compared again", pr["done"] == pr["total"], pr)
    check("catch-up similar: last run updated", parts()["similar"]["last_run"] >= j["started_at"] - 1)

    # ---- per source
    srcs = req("GET", "/api/analysis")["sources"]
    check("sources listed", len(srcs) >= 1, len(srcs))
    sid = srcs[0]["id"]
    r = put("faces", False, source=sid)
    s0 = next(s for s in r["sources"] if s["id"] == sid)
    check("per source: faces off marked as differing", s0["differs"] == ["faces"], s0)
    check("per source: global switch unchanged", next(x for x in r["parts"] if x["id"] == "faces")["on"] is True)
    if len(srcs) == 1:
        check("per source: only source off -> faces start refused", status("POST", "/api/faces/start")[0] == 409)
    r = req("PUT", "/api/analysis", {"id": "faces", "source": sid, "reset": True})
    check("per source: reset follows the default", next(s for s in r["sources"] if s["id"] == sid)["differs"] == [])

    # ---- scan dialog: plan, own choice for one scan
    pl = req("GET", "/api/analysis/plan")
    check("plan: memory and parts", pl["mem_mb"] > 0 and len(pl["parts"]) == 13)
    pl2 = req("GET", "/api/analysis/plan?parts=clip:0")
    row = {x["id"]: x for x in pl2["parts"]}
    check("plan: CLIP off in the dialog takes junk along", not row["clip"]["on"] and not row["junk"]["on"] and row["faces"]["on"])
    last_sim = parts()["similar"]["last_run"]
    idle()                                   # a job left by an earlier suite must not block the scan
    n0 = last_id()
    req("POST", "/api/scan/start", {"parts": {"similar": False}})
    j = wait_kind("scan", n0)
    idle()
    check("scan with own choice: done", j["status"] == "done", str(j.get("message")))
    p = parts()
    check("scan with own choice: the setting stays on", p["similar"]["on"] is True)
    check("scan with own choice: skipped part keeps its last run, base updated",
          p["similar"]["last_run"] == last_sim and p["base"]["last_run"] >= j["started_at"] - 1, f"{p['similar']['last_run']} {last_sim}")
    idle()
    n0 = last_id()
    req("POST", "/api/scan/start", {"parts": {"video": False}, "save": True})
    wait_kind("scan", n0)
    idle()
    check("scan with 'save as default': video off in the settings", parts()["video"]["on"] is False)
    put("video", True)

    # ---- migration of an existing index (0.16 style): copy of this instance's data
    cmd = ("set -e; rm -rf /tmp/ksmig; mkdir -p /tmp/ksmig/index /tmp/ksmig/state; "
           "cp /data/index/index.db* /tmp/ksmig/index/; cp /data/state/state.db* /tmp/ksmig/state/; "   # with -wal: rows not yet checkpointed
           "KS_DATA_DIR=/tmp/ksmig python -c \"import json;from koalasift import analysis,classify,db,faces,videoframes;"
           "c=db.get_con();db.set_prefs({'analysis_migrated':False,'analysis_on':{}},c);on=analysis.migrate(c);"
           "print(json.dumps({'on':on,'clip_todo':len(classify.todo(c)),'video_todo':len(videoframes.todo(c))}))\"; "
           "rm -rf /tmp/ksmig")
    out = E.sh(E.APP, cmd)
    try:
        res = json.loads(out.strip().splitlines()[-1])
    except Exception:
        res = {}
    on = res.get("on") or {}
    video_ran = int(sql("SELECT COUNT(*) FROM video_scan") or 0) > 0     # the quick chain has no video run
    ran = ["exact", "similar", "broken", "failed", "dates", "clip", "junk", "ocr", "sensitive"] + (["faces"] if faces_ran else []) \
        + (["video"] if video_ran else [])
    check("migration: every analysis that ran stays on", all(on.get(i) for i in ran), out[-300:])
    if not faces_ran:
        check("migration: faces never ran -> stays off", on.get("faces") is False, out[-300:])
    check("migration: nothing to recompute (no CLIP work left)", res.get("clip_todo") == 0, out[-200:])


if __name__ == "__main__":
    main()
