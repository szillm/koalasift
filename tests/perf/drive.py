# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Load test: set up a fresh instance, list and scan the (synthetic) library and record how
long every job takes, plus the memory of app and worker while it runs (docker stats).

  KS_URL=http://<ip>:<port> KS_USER=tester KS_PASS=<pw> KS_PROJECT=koalasift-load \\
    python3 tests/perf/drive.py <label> [--min-free-mb 900]

Writes <label>-jobs.json next to the given --out folder (default: current folder). Stops the
worker (docker stop) when the free memory of the host drops below --min-free-mb.
"""
import http.cookiejar
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request

URL = os.environ.get("KS_URL", "http://127.0.0.1:8765").rstrip("/")
USER, PASS = os.environ["KS_USER"], os.environ["KS_PASS"]
PROJECT = os.environ.get("KS_PROJECT", "koalasift-load")
jar = http.cookiejar.CookieJar()
opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))


def req(method, path, body=None):
    data = json.dumps(body).encode() if body is not None else (b"{}" if method != "GET" else None)
    r = urllib.request.Request(URL + path, data=data, method=method,
                               headers={"Content-Type": "application/json", "X-KoalaSift": "1"})
    try:
        with opener.open(r, timeout=600) as resp:
            return json.loads(resp.read() or b"null")
    except urllib.error.HTTPError as e:
        return {"_status": e.code, "_body": e.read()[:300].decode("utf-8", "replace")}


def free_mb() -> int:
    with open("/proc/meminfo") as f:
        for line in f:
            if line.startswith("MemAvailable:"):
                return int(line.split()[1]) // 1024
    return 0


def mem() -> dict:
    out = subprocess.run(["docker", "stats", "--no-stream", "--format", "{{.Name}} {{.MemUsage}}"],
                         capture_output=True, text=True).stdout
    res = {}
    for line in out.splitlines():
        name, use = line.split(" ", 1)
        if name.startswith(PROJECT + "-"):
            v = use.split("/")[0].strip()
            n = float(v[:-3]) * (1024 if v.endswith("GiB") else 1 if v.endswith("MiB") else 1 / 1024)
            res[name.split("-")[-2]] = round(n)
    return res


def main():
    label = sys.argv[1]
    min_free = int(sys.argv[sys.argv.index("--min-free-mb") + 1]) if "--min-free-mb" in sys.argv else 900
    out_dir = sys.argv[sys.argv.index("--out") + 1] if "--out" in sys.argv else "."
    if req("GET", "/api/setup").get("needed"):
        print("setup:", req("POST", "/api/setup", {"username": USER, "password": PASS, "password2": PASS}))
    else:
        print("login:", req("POST", "/api/login", {"username": USER, "password": PASS}))
    # KS_SOURCES="Name=/library/x,Name2=/library/y" (default: the whole library as one source)
    if not (req("GET", "/api/sources") or {}).get("items"):
        for spec in (os.environ.get("KS_SOURCES") or "Lasttest=/library").split(","):
            name, path = spec.split("=", 1)
            print("source:", req("POST", "/api/sources", {"name": name, "kind": "folder", "path": path,
                                                         "role": "original", "writable": False, "mode": "cleanup"}))
    peak = {"app": 0, "worker": 0}
    jobs = []

    def watch(kind_hint):
        last, idle_since = None, None
        while True:
            j = (req("GET", "/api/jobs/current") or {}).get("job")
            m = mem()
            for k, v in m.items():
                peak[k] = max(peak.get(k, 0), v)
            fm = free_mb()
            if fm < min_free:
                print(f"free memory low ({fm} MB): stopping the worker")
                subprocess.run(["docker", "stop", f"{PROJECT}-worker-1"])
                return False
            active = j and j["status"] in ("queued", "running", "paused")
            if not active:
                idle_since = idle_since or time.time()
                if time.time() - idle_since > 20:
                    return True
                time.sleep(2)
                continue
            idle_since = None
            key = (j["id"], j.get("phase"))
            if key != last:
                if last:
                    print("", flush=True)
                jobs.append({"id": j["id"], "kind": j["kind"], "phase": j.get("phase"), "start": time.time()})
                last = key
            jobs[-1].update(done=j.get("done"), total=j.get("total"), end=time.time(), mem=m)
            print(f"\r{kind_hint} job {j['id']} {j['kind']} {str(j.get('phase'))[:30]:30s} {j.get('done')}/{j.get('total')}"
                  f"  mem {m}  free {fm} MB   ", end="", flush=True)
            time.sleep(5)

    t0 = time.time()
    req("POST", "/api/jobs/list")
    watch("list")
    t1 = time.time()
    print(f"\nlisting: {t1 - t0:.0f} s")
    req("POST", "/api/scan/start")
    ok = watch("scan")
    t2 = time.time()
    st = req("GET", "/api/stats")
    hist = None
    res = {"label": label, "list_s": round(t1 - t0), "scan_total_s": round(t2 - t1), "completed": ok, "peak_mem_mib": peak,
           "jobs": jobs, "history": hist, "stats": st}
    n = (st or {}).get("indexed_total") or 0
    if n:
        res["scan_s_per_1000"] = round((t2 - t1) / n * 1000, 1)
    print(f"\nscan (all jobs): {t2 - t1:.0f} s for {n} files; peak memory {peak}")
    with open(os.path.join(out_dir, f"{label}-jobs.json"), "w") as f:
        json.dump(res, f, indent=1)


if __name__ == "__main__":
    main()
