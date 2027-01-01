#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Measure the junk detection on a labelled synthetic set (TEST instance only, never real data).

Draws memes, screenshots, photographed documents, failed shots and normal photos
(tests/fixtures/bench_draw.py) into a folder of the test library, scans, lets the worker compute
the embeddings and reads the suggestion list. Per class: recall (share found in the right
category) and, for the normal photos, false alarms (share suggested in any category).

    KS_URL=... KS_APP=... python3 tests/bench_junk.py [--n 24] [--keep] [--out data/logs/bench-junk.json]
    --learn: afterwards feed the decisions of the first half as examples, train and measure the
             second half again (0.16 learning detection; skipped when the instance has no learning API)
"""
import argparse
import json
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(__file__))
import e2e_test as E  # noqa: E402

req = E.req
GROUPS = {"meme": {"meme", "greeting"}, "shot": {"screenshot"}, "doc": {"document"}, "fail": {"failed", "poor"}}
CAT_OF = {"meme": "meme", "shot": "screenshot", "doc": "document", "fail": "failed"}
HERE = os.path.dirname(os.path.abspath(__file__))


def wait_kind(kind, timeout=1800):
    t0 = time.time()
    while time.time() - t0 < timeout:
        j = req("GET", f"/api/jobs/current?kind={kind}")["job"]
        if j and j["status"] not in ("queued", "running", "paused"):
            return j
        time.sleep(2)
    raise AssertionError(f"timeout {kind}")


def wait_idle(timeout=1800):
    t0 = time.time()
    while time.time() - t0 < timeout:
        j = req("GET", "/api/jobs/current")["job"]
        if not j or j["status"] not in ("queued", "running", "paused"):
            time.sleep(3)
            j2 = req("GET", "/api/jobs/current")["job"]
            if not j2 or j2["status"] not in ("queued", "running", "paused"):
                return
        time.sleep(2)
    raise AssertionError("timeout waiting for the worker")


def root(cmd):
    return subprocess.run(["docker", "exec", "--user", "0", E.APP, "sh", "-c", cmd], capture_output=True, text=True)


def folder():
    f = next(f for f in req("GET", "/api/review?unreviewed=0&limit=100000")["items"]
             if f["path"].startswith(E.U + "/Fotos/") and "KS16" not in f["path"])
    return f"{f['folder']}/KS16-Bench"


def draw(rel, n, seed):
    host = subprocess.run(["docker", "exec", E.APP, "printenv", "KS_LIBRARY_HOST_PATH"],
                          capture_output=True, text=True).stdout.strip()
    cache = os.environ.get("KS_FIXTURE_CACHE", os.path.join(HERE, "..", "data", "fixture-cache"))
    root(f"mkdir -p '/library/{rel}' && chown 33:0 '/library/{rel}'")
    p = subprocess.run(["docker", "run", "--rm", "--user", "33:0", "--entrypoint", "python",
                        "-v", f"{HERE}:/tests:ro", "-v", f"{host}:/lib", "-v", f"{os.path.abspath(cache)}:/cache:ro",
                        "koalasift:local", "/tests/fixtures/bench_draw.py", f"/lib/{rel}", "--cache", "/cache",
                        "--n", str(n), "--seed", str(seed)], capture_output=True, text=True)
    if p.returncode:
        raise SystemExit(p.stderr[-800:])


def label_of(name):
    return name.split("_", 1)[0]


def measure(rel, names=None, scores=None):
    """Recall per class and false alarms on photos; names: restrict to these file names."""
    allf = {f["name"]: f for f in req("GET", "/api/review?unreviewed=0&limit=100000")["items"] if f["folder"] == rel}
    if names is not None:
        allf = {k: v for k, v in allf.items() if k in names}
    sug = {i["name"]: i for i in req("GET", f"/api/suggest?folder={rel}")["items"] if i["folder"] == rel}
    res = {}
    for lab in ("meme", "shot", "doc", "fail", "photo"):
        files = [n for n in allf if label_of(n) == lab]
        hit = [n for n in files if n in sug]
        if lab == "photo":
            res[lab] = {"n": len(files), "false_alarms": len(hit), "rate": round(len(hit) / max(1, len(files)), 3),
                        "as": sorted({sug[n]["category"] for n in hit})}
        else:
            right = [n for n in hit if sug[n]["category"] in GROUPS[lab]]
            res[lab] = {"n": len(files), "found": len(right), "recall": round(len(right) / max(1, len(files)), 3),
                        "other_category": len(hit) - len(right)}
    return res


def table(title, res):
    print(f"\n{title}")
    for lab, r in res.items():
        if lab == "photo":
            print(f"  {'photo':6} n={r['n']:3}  false alarms {r['false_alarms']:3}  ({r['rate'] * 100:.0f} %)  {r['as']}")
        else:
            print(f"  {lab:6} n={r['n']:3}  recall {r['found']:3}  ({r['recall'] * 100:.0f} %)  other category {r['other_category']}")


def learn(rel, res_before):
    """Feed the decisions of the first half, train, measure the second half."""
    st = req("GET", "/api/learn/status", expect=None)
    if not isinstance(st, dict) or "categories" not in st:
        print("learning API not present: skipped")
        return None
    allf = {f["name"]: f for f in req("GET", "/api/review?unreviewed=0&limit=100000")["items"] if f["folder"] == rel}
    names = sorted(allf)
    train = {n for n in names if int(n.rsplit("_", 1)[1].split(".")[0]) % 2 == 0}
    test = set(names) - train
    before = measure(rel, test)
    for n in sorted(train):
        lab = label_of(n)
        for lb, cat in CAT_OF.items():
            req("POST", "/api/learn/example", {"id": allf[n]["id"], "category": cat, "positive": lab == lb})
    req("POST", "/api/learn/train", {})
    wait_kind("learn")
    after = measure(rel, test)
    return {"test_before": before, "test_after": after, "train_n": len(train), "test_n": len(test)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=24)
    ap.add_argument("--seed", type=int, default=5000)
    ap.add_argument("--keep", action="store_true")
    ap.add_argument("--learn", action="store_true")
    ap.add_argument("--out", default=os.path.join(HERE, "..", "data", "logs", "bench-junk.json"))
    a = ap.parse_args()
    code, _, _ = E.raw_post("/api/login", {"username": E.USER, "password": E.PASS}, use_jar=True)
    assert code == 200, code
    rel = folder()
    root(f"rm -rf '/library/{rel}'")
    if not req("GET", "/api/suggest/status")["models"]:
        req("POST", "/api/suggest/models", {})
        wait_kind("clipmodels")
    t0 = time.time()
    draw(rel, a.n, a.seed)
    req("POST", "/api/scan/start", {})
    wait_kind("scan")
    wait_idle()
    if req("GET", "/api/suggest/status")["to_process"]:
        req("POST", "/api/suggest/start", {})
        wait_kind("classify")
    print(f"drawn, scanned, classified in {time.time() - t0:.0f} s")
    res = measure(rel)
    table("Baseline (current detection)", res)
    out = {"baseline": res, "n_per_class": a.n, "seed": a.seed}
    if a.learn:
        lr = learn(rel, res)
        if lr:
            table(f"Test half before learning (n={lr['test_n']})", lr["test_before"])
            table(f"Test half after learning from {lr['train_n']} decisions", lr["test_after"])
            out["learn"] = lr
    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    with open(a.out, "w", encoding="utf-8") as fh:
        json.dump(out, fh, indent=1)
    if not a.keep:
        root(f"rm -rf '/library/{rel}'")
        req("POST", "/api/scan/start", {})
        wait_kind("scan")
        wait_idle()
    print("BENCH-DONE")


if __name__ == "__main__":
    main()
