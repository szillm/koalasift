#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Face model switch (InsightFace -> OpenCV YuNet + SFace) and faces on videos, against the TEST
instance after tests/e2e_faces.py (InsightFace faces and a named person exist there).
Never against real data.

Measures how well the persons match the synthetic ground truth (data/synth/manifest.json:
which fixture person is in which picture) for both models, checks that names and marks
survive the switch and follow their faces by position, and that faces are found on videos
(poster frame, and a later frame when the poster frame shows nobody). Selects the fixture
folder "Personenvideos" and deselects it again at the end. Leaves the OpenCV model active.

  KS_URL=http://<ip>:8766 KS_PASS=<pw of e2e run> python3 tests/e2e_faces_cv.py
"""
import json
import os
import sys
import urllib.parse
from collections import Counter

sys.path.insert(0, os.path.dirname(__file__))
import e2e_test as E  # noqa: E402

check, req, U = E.check, E.req, E.U
VIDS = f"{U}/Personenvideos"
MANIFEST = os.environ.get("KS_MANIFEST", os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                                       "data", "synth", "manifest.json"))


def truth() -> dict[str, set[str]]:
    """path -> fixture persons in the picture (copies have the same faces as their original)."""
    try:
        man = json.load(open(MANIFEST))
    except OSError:
        return {}
    out = {}
    for rel, info in man.get("files", {}).items():
        ps = {f["person"] for f in info.get("faces") or [] if f.get("person")} | set(info.get("persons") or [])
        if ps:
            out[rel] = ps
    return out


def quality(label: str, gt: dict[str, set[str]]) -> dict:
    """Purity of the KoalaSift persons against the ground truth: for every person the share of
    its pictures that show its majority fixture person; and how many fixture persons were found."""
    persons = req("GET", "/api/persons")["items"]
    good = total = 0
    found = set()
    for p in persons:
        files = req("GET", f"/api/files?person={p['id']}")["items"]
        c = Counter()
        n = 0
        for f in files:
            ps = gt.get(f["path"])
            if ps is None:
                continue
            n += 1
            for x in ps:
                c[x] += 1
        if not n:
            continue
        top, cnt = c.most_common(1)[0]
        found.add(top)
        good += cnt
        total += n
    q = {"persons": len(persons), "purity": round(good / total, 3) if total else 0, "pictures": total,
         "fixture_persons_found": len(found)}
    print(f"   quality {label}: {q}", flush=True)
    return q


def main():
    code, _, out = E.raw_post("/api/login", {"username": E.USER, "password": E.PASS}, use_jar=True)
    check("login", code == 200, f"{code} {out}")
    gt = truth()
    check("ground truth available (manifest)", len(gt) > 50, MANIFEST)
    st = req("GET", "/api/faces/status")
    check("starting point: InsightFace with faces", st["backend"] == "insightface" and st["faces"] > 20, str(st)[:200])

    # setting cannot be changed through the general preferences (it needs the switch logic)
    req("PUT", "/api/prefs", {"face_backend": "opencv"})
    check("face model not changed by PUT /api/prefs", req("GET", "/api/faces/status")["backend"] == "insightface")
    req("POST", "/api/faces/backend", {"backend": "bogus"}, expect=400)
    check("unknown face model refused (400)", True)

    q_if = quality("InsightFace", gt)
    named = [p for p in req("GET", "/api/persons")["items"] if p["name"]]
    check("a named person exists (from e2e_faces)", bool(named))
    pa = named[0]
    files_a = {f["sha256"] for f in req("GET", f"/api/files?person={pa['id']}")["items"]}

    # ---- switch
    sw = req("POST", "/api/faces/backend", {"backend": "opencv"})
    check("switch to OpenCV removes the old faces", sw["backend"] == "opencv" and sw["faces"] == st["faces"], str(sw))
    st2 = req("GET", "/api/faces/status")
    check("after the switch: no faces, all images to do again", st2["faces"] == 0 and st2["to_process"] >= st["done"]
          and st2["backend"] == "opencv", str(st2)[:200])
    p2 = req("GET", f"/api/persons/{pa['id']}")
    check("person keeps name and mark after the switch", p2["name"] == pa["name"] and p2["mark"] == pa["mark"], str(p2)[:200])
    if not st2["models"]:
        out = req("POST", "/api/faces/start", expect=409)
        check("start without the OpenCV models refused (409)", "detail" in out)
        req("POST", "/api/faces/models")
        j = E.wait_job(900)
        check("OpenCV models downloaded (sha256 checked)", j["kind"] == "models" and j["status"] == "done",
              f"{j['status']} {j.get('message')}")
    m = {x["key"]: x for x in req("GET", "/api/models")["items"]}
    check("models: OpenCV face model listed with size and licence", m["faces_cv"]["present"] and 30e6 < m["faces_cv"]["bytes"] < 50e6
          and m["faces_cv"]["path"] == "data/models/opencv_face" and "Apache" in m["faces_cv"]["licence"], str(m.get("faces_cv")))
    check("models: InsightFace stays listed (not deleted by the switch)", m["faces"]["present"])

    # ---- detect again with OpenCV
    req("POST", "/api/faces/start")
    j = E.wait_job(3600)
    check("OpenCV face run done", j["kind"] == "faces" and j["status"] == "done", f"{j['status']} {j.get('message')}")
    st3 = req("GET", "/api/faces/status")
    check("OpenCV finds faces", st3["faces"] >= st["faces"] * 0.6, f"{st3['faces']} vs InsightFace {st['faces']}")
    check("nothing left to process", st3["to_process"] == 0, str(st3["to_process"]))
    p3 = req("GET", f"/api/persons/{pa['id']}")
    files_a3 = {f["sha256"] for f in req("GET", f"/api/files?person={pa['id']}")["items"]}
    kept = len(files_a & files_a3) / max(1, len(files_a))
    check("named person follows its faces to the new model (>= 70 % of its pictures)", kept >= 0.7 and p3["name"] == pa["name"],
          f"{kept:.2f} ({len(files_a & files_a3)}/{len(files_a)}), now {len(files_a3)}")
    q_cv = quality("OpenCV", gt)
    # absolute purity is below 1 on purpose: e2e_faces merges two persons; compare with InsightFace
    check("OpenCV persons as pure as with InsightFace (at most 3 points lower)", q_cv["purity"] >= q_if["purity"] - 0.03,
          f"OpenCV {q_cv} vs InsightFace {q_if}")
    check("OpenCV finds most fixture persons", q_cv["fixture_persons_found"] >= max(1, q_if["fixture_persons_found"] - 1),
          f"{q_cv['fixture_persons_found']} vs InsightFace {q_if['fixture_persons_found']}")
    raw = E.opener.open(E.urllib.request.Request(E.URL + f"/api/face/{req('GET', f'/api/persons/{pa['id']}/faces')['items'][0]['face']}.webp")).read()
    check("face thumbnails of the new model served", raw[:4] == b"RIFF")

    # ---- faces on videos
    req("POST", "/api/folders/rule", {"path": VIDS, "mode": "include"})
    req("POST", "/api/jobs/list")
    E.wait_job()
    req("POST", "/api/scan/start")
    j = E.wait_job(1800)
    vids = req("GET", f"/api/files?folder={urllib.parse.quote(VIDS)}&recursive=true")["items"]
    check("face video fixtures scanned", len(vids) == 2 and all(v.get("media") == "video" for v in vids), str(len(vids)))
    req("POST", "/api/faces/start")
    j = E.wait_job(900)
    check("face run over the videos", j["status"] == "done" and j["total"] == 2, f"{j['status']} {j['total']}")
    per = {}
    for v in sorted(vids, key=lambda v: v["path"]):
        per[v["path"].rsplit("/", 1)[-1]] = req("GET", f"/api/file/{v['id']}/faces")["items"]
    names = sorted(per)
    check("video: face found on the poster frame", len(per[names[0]]) >= 1, str({k: len(x) for k, x in per.items()}))
    check("video: face found in a later frame when the poster frame shows nobody", len(per[names[1]]) >= 1,
          str({k: len(x) for k, x in per.items()}))
    assigned = [f for fl in per.values() for f in fl if f.get("person_id") or f.get("name")]
    check("video faces are assigned to a person", bool(assigned), str([list(f) for f in list(per.values())[0]][:1]))
    if assigned:
        pid = assigned[0].get("person_id")
        if pid:
            pv = req("GET", f"/api/files?person={pid}")["items"]
            check("person filter includes the video", any(f["path"].startswith(VIDS) for f in pv))

    req("POST", "/api/folders/rule", {"path": VIDS, "mode": None})
    check("no job running afterwards", req("GET", "/api/jobs/current")["job"]["status"] == "done")
    failed = [r for r in E.results if not r[1]]
    print(f"\n{len(E.results) - len(failed)}/{len(E.results)} checks passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
