#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""V2 test: faces and persons, against the TEST instance after tests/e2e_test.py
(folders selected and scanned there). Never against real data.

  KS_URL=http://<ip>:8766 KS_PASS=<pw of e2e run> python3 tests/e2e_faces.py
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(__file__))
import e2e_test as E  # noqa: E402  (reuses req/check/wait_job/raw_post)

check, req = E.check, E.req


def wait_job(kind, timeout=3600):
    t0 = time.time()
    while time.time() - t0 < timeout:
        j = req("GET", f"/api/jobs/current?kind={kind}")["job"]
        if j and j["kind"] == kind and j["status"] not in ("queued", "running", "paused"):
            return j
        time.sleep(2)
    raise AssertionError("timeout")


def main():
    code, _, out = E.raw_post("/api/login", {"username": E.USER, "password": E.PASS}, use_jar=True)
    check("login", code == 200, f"{code} {out}")
    st = req("GET", "/api/faces/status")
    if not st["backends"]["insightface"]:
        check("new install: free OpenCV face model is the default", st["backend"] == "opencv", st["backend"])
    # this suite (and the suites after it) use InsightFace; tests/e2e_faces_cv.py covers OpenCV
    sw = req("POST", "/api/faces/backend", {"backend": "insightface"})
    check("face model chosen: InsightFace (no faces yet, nothing removed)", sw["backend"] == "insightface" and sw["faces"] == 0, str(sw))
    st = req("GET", "/api/faces/status")
    check("nothing ran by itself: no faces before the button", st["faces"] == 0 and st["persons"] == 0, str(st))
    check("estimate: images of the selection to process", st["to_process"] > 100 and st["seconds"] > 0, str(st))
    if not st["models"]:
        out = req("POST", "/api/faces/start", expect=409)
        check("start without models refused (409)", "Modelle" in out["detail"])
        req("POST", "/api/faces/models")
        j = wait_job("models", 1800)
        check("models downloaded by button", j["status"] == "done", f"{j['status']} {j.get('message')}")
        st = req("GET", "/api/faces/status")
        check("models present", st["models"])
    E.sh(E.APP, "true")
    req("POST", "/api/faces/start")
    time.sleep(3)
    req("POST", "/api/jobs/control", {"action": "pause"})
    time.sleep(4)
    j = req("GET", "/api/jobs/current")["job"]
    check("face run can be paused", j["status"] in ("paused", "done"), j["status"])
    if j["status"] == "paused":
        d = j["done"]
        time.sleep(3)
        check("paused face run makes no progress", req("GET", "/api/jobs/current")["job"]["done"] == d)
        req("POST", "/api/jobs/control", {"action": "resume"})
    j = wait_job("faces")
    check("face run done", j["status"] == "done", f"{j['status']} {j.get('message')}")
    check("face run processed the estimated images", j["total"] == st["to_process"] and j["done"] == j["total"],
          f"{j['done']}/{j['total']} vs {st['to_process']}")
    st2 = req("GET", "/api/faces/status")
    check("faces found", st2["faces"] > 20, str(st2["faces"]))
    check("persons created", st2["persons"] >= 2, str(st2["persons"]))
    check("nothing left to process", st2["to_process"] == 0)
    req("POST", "/api/faces/start")
    j = wait_job("faces")
    check("second run processes nothing new", j["total"] == 0 and st2["faces"] == req("GET", "/api/faces/status")["faces"])

    persons = req("GET", "/api/persons")["items"]
    check("persons listed with cover face and image count", all(p["cover_face"] and p["images"] >= 1 for p in persons),
          str(persons[:2]))
    a, b = persons[0], persons[1]
    req("PUT", f"/api/persons/{a['id']}", {"name": "Testperson A", "mark": "keep"})
    pa = req("GET", f"/api/persons/{a['id']}")
    check("name and mark saved", pa["name"] == "Testperson A" and pa["mark"] == "keep")
    check("filter 'named' shows it", any(p["id"] == a["id"] for p in req("GET", "/api/persons?show=named")["items"]))
    check("filter 'keep' shows it", [p["id"] for p in req("GET", "/api/persons?show=keep")["items"]] == [a["id"]])
    req("PUT", f"/api/persons/{a['id']}", {"mark": "bogus"}, expect=400)
    check("invalid mark refused", True)

    # person filter in all views
    fa = req("GET", f"/api/files?person={a['id']}")["items"]
    check("folder view filtered by person = person's images", len(fa) == pa["images"], f"{len(fa)} vs {pa['images']}")
    ff = req("GET", f"/api/file/{fa[0]['id']}/faces")
    check("file faces carry the person name", any(f["name"] == "Testperson A" for f in ff["items"]), str(ff)[:200])
    raw = E.opener.open(E.urllib.request.Request(E.URL + f"/api/face/{ff['items'][0]['id']}.webp")).read()
    check("face thumbnail served (webp)", raw[:4] == b"RIFF" and b"WEBP" in raw[:16])
    d_all = req("GET", "/api/dupes?mode=all&limit=1000")
    d_p = req("GET", f"/api/dupes?mode=all&limit=1000&person={a['id']}")
    shas = {f["sha256"] for f in fa}
    check("duplicates filtered by person", d_p["total"] <= d_all["total"] and all(
        any(i["sha256"] in shas for i in g["items"]) for g in d_p["groups"]), f"{d_p['total']}/{d_all['total']}")
    b_all = req("GET", "/api/broken?kind=all")
    b_p = req("GET", f"/api/broken?kind=all&person={a['id']}")
    check("broken list filtered by person", all(i["sha256"] in shas for i in b_p["items"]) and len(b_p["items"]) <= len(b_all["items"]))

    # merge
    pb = req("GET", f"/api/persons/{b['id']}")
    req("POST", "/api/persons/merge", {"target": a["id"], "sources": [b["id"]]})
    pm = req("GET", f"/api/persons/{a['id']}")
    check("merge: faces add up", pm["faces"] == pa["faces"] + pb["faces"], f"{pm['faces']} vs {pa['faces']}+{pb['faces']}")
    check("merge: name and mark kept", pm["name"] == "Testperson A" and pm["mark"] == "keep")
    check("merge: source person gone", req("GET", f"/api/persons/{b['id']}", expect=404) is not None)

    # not this person: faces leave and are not assigned back automatically
    faces = req("GET", f"/api/persons/{a['id']}/faces")["items"]
    rm = [f["face"] for f in faces[-2:]]
    req("POST", f"/api/persons/{a['id']}/faces/remove", {"faces": rm})
    pr = req("GET", f"/api/persons/{a['id']}")
    check("'not this person' removes the faces", pr["faces"] == pm["faces"] - 2, f"{pr['faces']} vs {pm['faces']}")
    E.sh(E.APP, "python -c \"import sqlite3; c=sqlite3.connect('/data/index/index.db'); "
                "c.execute('DELETE FROM face_scan WHERE sha IN (SELECT sha FROM face_scan LIMIT 5)'); c.commit()\"")
    req("POST", "/api/faces/start")
    wait_job("faces")
    pr2 = req("GET", f"/api/persons/{a['id']}")
    check("re-run keeps names, merges and removals", pr2["name"] == "Testperson A" and pr2["faces"] >= pr["faces"]
          and not ({f["face"] for f in req("GET", f"/api/persons/{a['id']}/faces")["items"]} & set(rm)),
          f"{pr2['faces']} vs {pr['faces']}")
    check("decisions live in state.db", E.sh(E.APP, "python -c \"import sqlite3; c=sqlite3.connect('/data/state/state.db'); "
          "print(c.execute('SELECT COUNT(*) FROM persons WHERE name IS NOT NULL').fetchone()[0])\"") == "1")
    check("no job running afterwards", req("GET", "/api/jobs/current")["job"]["status"] == "done")

    failed = [r for r in E.results if not r[1]]
    print(f"\n{len(E.results) - len(failed)}/{len(E.results)} checks passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
