#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Models and caches: storage display, "Modell löschen", nothing written outside data/.
Against the TEST instance after tests/e2e_v34.py (models present). Never against real data.

  KS_URL=http://<ip>:8766 KS_PASS=<pw> python3 tests/e2e_models.py
"""
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(__file__))
import e2e_test as E  # noqa: E402

check, req = E.check, E.req
WORKER = E.WORKER
ALLOWED_DIFF = {"/data", "/library", "/usr", "/usr/sbin", "/usr/sbin/docker-init"}


def wait(kind, timeout=1800):
    t0 = time.time()
    while time.time() - t0 < timeout:
        j = req("GET", f"/api/jobs/current?kind={kind}")["job"]
        if j and j["kind"] == kind and j["status"] not in ("queued", "running", "paused"):
            return j
        time.sleep(2)
    raise AssertionError("timeout " + kind)


def main():
    code, _, out = E.raw_post("/api/login", {"username": E.USER, "password": E.PASS}, use_jar=True)
    check("login", code == 200, f"{code} {out}")
    m = {x["key"]: x for x in req("GET", "/api/models")["items"]}
    print("  models:", {k: (v["present"], v["bytes"] // 1_000_000, v["path"]) for k, v in m.items()})
    check("models: faces listed with size and path", m["faces"]["present"] and m["faces"]["bytes"] > 100e6
          and m["faces"]["path"] == "data/models/buffalo_l")
    check("models: CLIP listed with size and path", m["clip"]["present"] and m["clip"]["bytes"] > 50e6
          and m["clip"]["path"] == "data/models/clip")
    check("models: cache listed", m["cache"]["path"] == "data/cache")

    # caches redirected below data/ (the app reports its environment; the worker by its traces)
    env = req("GET", "/api/models")["cache_env"]
    check("caches: HOME/XDG/HF/InsightFace/torch/pip/TMPDIR of the app below /data",
          all(v and v.startswith("/data/") for v in env.values()) and env["HOME"] == "/data/cache/home", str(env))
    wtmp = E.sh(E.APP, "test -d /data/cache/tmp/worker && echo yes")
    wroot = E.sh(WORKER, "ls -A /tmp")
    check("caches: worker temp folder in data/cache/tmp/worker, its /tmp stays empty", wtmp == "yes" and wroot == "",
          f"{wtmp!r} /tmp={wroot!r}")
    diff = set()
    for c in (E.APP, WORKER):
        diff |= {line.split(" ", 1)[1] for line in subprocess.run(["docker", "diff", c], capture_output=True, text=True).stdout.splitlines()}
    check("containers: nothing written outside the bind mounts", diff <= ALLOWED_DIFF, str(sorted(diff - ALLOWED_DIFF)[:8]))
    vols = subprocess.run(["docker", "inspect", "-f", "{{range .Mounts}}{{.Type}} {{end}}", E.APP, WORKER], capture_output=True, text=True).stdout.split()
    # (the test instance adds a tmpfs as a second file system for tests/e2e_storage.py)
    check("containers: only bind mounts, no (anonymous) volumes", vols and set(vols) <= {"bind", "tmpfs"} and "bind" in vols, str(vols))

    # delete and reload the CLIP model
    r = req("DELETE", "/api/models/clip")
    m2 = {x["key"]: x for x in req("GET", "/api/models")["items"]}
    check("delete: CLIP model removed, space freed", r["freed"] >= m["clip"]["bytes"] * 0.99 and not m2["clip"]["present"]
          and m2["clip"]["bytes"] == 0 and E.sh(E.APP, "ls /data/models/clip 2>/dev/null") == "", f"{r} {m2['clip']}")
    out = req("POST", "/api/suggest/start", expect=409)
    check("delete: classification refused without model", "Modelle" in out["detail"])
    s = req("GET", "/api/suggest")
    check("delete: earlier results stay (suggestions still listed)", s["classified"] > 100, str(s["classified"]))
    req("DELETE", "/api/models/bogus", expect=404)
    check("delete: unknown key refused", True)
    req("POST", "/api/suggest/models")
    j = wait("clipmodels")
    m3 = {x["key"]: x for x in req("GET", "/api/models")["items"]}
    check("reload: model downloaded again by button", j["status"] == "done" and m3["clip"]["present"], f"{j['status']} {j.get('message')}")
    check("caches: worker /tmp still empty after a job", E.sh(WORKER, "ls -A /tmp") == "")
    host_data = os.environ.get("KS_TEST_DATA", "data/test-instance")
    if os.path.isdir(host_data):
        bad = subprocess.run(["find", f"{host_data}/cache", f"{host_data}/models", "-type", "d", "!", "-perm", "-0007"],
                             capture_output=True, text=True).stdout.split("\n")
        bad = [b for b in bad if b]
        check("deletable: every folder below data/cache and data/models is open for the host user (no sudo)",
              not bad, str(bad[:5]))
    r = req("DELETE", "/api/models/cache")
    check("cache: can be cleared", r["ok"])

    failed = [x for x in E.results if not x[1]]
    print(f"\n{len(E.results) - len(failed)}/{len(E.results)} checks passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
