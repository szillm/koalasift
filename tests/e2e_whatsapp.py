#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""WhatsApp cluster in the suggestions, against the TEST instance after tests/e2e_v34.py
(models present, images classified, faces scanned). Never against real data.

  KS_URL=http://<ip>:8766 KS_PASS=<pw> python3 tests/e2e_whatsapp.py
"""
import os
import re
import sys
import time
import urllib.parse

sys.path.insert(0, os.path.dirname(__file__))
import e2e_test as E  # noqa: E402

check, req, U = E.check, E.req, E.U
SUBS = ["meme", "screenshot", "photo_nofaces", "photo_people"]
WA_NAME = re.compile(r"^(img|vid)-\d{8}-wa\d+|^whatsapp (image|video) \d{4}-\d{2}-\d{2}", re.I)


def wa(**kw):
    return req("GET", "/api/suggest?" + urllib.parse.urlencode({"cat": "whatsapp", **kw}))


WA_DIR = f"{U}/WhatsApp Test"
# made by tests/fixtures/generate.py: (file name, expected group)
FIXTURES = [("WhatsApp Image 2021-06-12 at 19.04.33.jpeg", "meme"),   # square quote picture
            ("IMG-20210614-WA0001.jpg", "meme"),                      # cropped text post
            ("2021-06-15 19.04.33.jpg", "meme"),                      # WhatsApp folder name only
            ("Screenshot_20230210-001225.png", "screenshot")]


def wait(kind, timeout=1800):
    import time
    t0 = time.time()
    while time.time() - t0 < timeout:
        j = req("GET", f"/api/jobs/current?kind={kind}")["job"]
        if j and j["kind"] == kind and j["status"] not in ("queued", "running", "paused"):
            return j
        time.sleep(2)
    raise AssertionError("timeout " + kind)


def fixtures():
    """Select, scan and classify the WhatsApp test folder of the synthetic library."""
    if len(E.files_in(WA_DIR)) < len(FIXTURES):
        req("POST", "/api/jobs/list")
        wait("list")
        if not E.files_in(WA_DIR):
            req("POST", "/api/folders/toggle", {"path": WA_DIR})
        req("POST", "/api/scan/start")
        wait("scan")
    while (req("GET", "/api/jobs/current")["job"] or {}).get("status") in ("queued", "running", "paused"):
        time.sleep(2)                           # the scan may have queued the embeddings job itself
    st = req("GET", "/api/suggest/status")
    if st["to_process"]:
        req("POST", "/api/suggest/start")
        wait("classify")
    return {f["name"]: f for f in E.files_in(WA_DIR)}


def main():
    code, _, out = E.raw_post("/api/login", {"username": E.USER, "password": E.PASS}, use_jar=True)
    check("login", code == 200, f"{code} {out}")
    fx = fixtures()
    check("fixtures: WhatsApp test folder scanned", len(fx) == len(FIXTURES), str(list(fx)))
    r = wa()
    got = {i["name"]: i for i in r["items"]}
    for name, sub in FIXTURES:
        it = got.get(name)
        check(f"detection + group: {name} -> {sub}", it and it["sub"] == sub, str(it and (it["sub"], it["reasons"])))
    folder_only = got.get(FIXTURES[2][0])
    check("detection by WhatsApp folder alone", folder_only and "liegt in einem WhatsApp-Ordner" in folder_only["wa_reasons"]
          and not any("Dateiname" in w for w in folder_only["wa_reasons"]), str(folder_only and folder_only["wa_reasons"]))
    print("  wa_counts:", r["wa_counts"], "total", r["total"])
    check("cluster: total = tab count = sum of the groups",
          r["total"] == r["counts"]["whatsapp"] == sum(r["wa_counts"].values()) and r["total"] > 50, str(r["counts"]))
    check("cluster: every image has a group and WhatsApp evidence",
          all(i["sub"] in SUBS and i["wa_reasons"] and i["reasons"] for i in r["items"]))
    order = [SUBS.index(i["sub"]) for i in r["items"]]
    check("cluster: grouped (sorted by group)", order == sorted(order))

    # detection: all files named like WhatsApp are in the cluster unless protected
    files = req("GET", f"/api/files?folder={urllib.parse.quote(U)}&recursive=1")["items"]
    named = {f["id"] for f in files if WA_NAME.search(f["name"])}
    in_cl = {i["id"] for i in r["items"]}
    persons = req("GET", "/api/persons")["items"]
    keep_shas = set()
    for p in persons:
        if p["mark"] == "keep":
            keep_shas |= {f["sha256"] for f in req("GET", f"/api/files?person={p['id']}")["items"]}
    flagged = {f["id"] for f in files if f["sha256"] in keep_shas or f.get("severity") == "certain"}
    missing = named - in_cl - flagged
    check("detection: file names IMG-…-WA… / 'WhatsApp Image …' are found", named and not missing,
          f"{len(named)} named, {len(missing)} missing: " + str([f['name'] for f in files if f['id'] in list(missing)[:3]]))
    check("protection: images with a 'keep' person are never in the cluster",
          not {i["sha256"] for i in r["items"]} & keep_shas)

    # group plausibility
    by = {s: [i for i in r["items"] if i["sub"] == s] for s in SUBS}
    check("groups: 'Fotos mit Personen' have faces", all(i["persons"] > 0 for i in by["photo_people"]) and by["photo_people"],
          str(len(by["photo_people"])))
    check("groups: 'Fotos ohne Gesichter' have none", all(i["persons"] == 0 for i in by["photo_nofaces"]))
    check("groups: memes/screenshots are graphics (CLIP share >= 50 % or name)", all(
        i["score"] >= 0.5 or "Screenshot" in i["name"] for i in by["meme"] + by["screenshot"]))
    for s in SUBS:
        if by[s]:
            print(f"   {s}: e.g. {by[s][0]['name']} {by[s][0]['reasons']}")
    reg = {c["path"]: c for c in __import__("json").load(open(os.environ.get("KS_REGRESSION", "data/synth/regression.json")))}
    quotes = [i for i in r["items"] if i["path"] in reg and reg[i["path"]]["note"] in ("Spruchbild", "Meme")]
    check("groups: quote pictures from WhatsApp land in 'Memes & Sprüche'",
          all(i["sub"] == "meme" for i in quotes), str([(i["name"], i["sub"]) for i in quotes]))

    # sub filter, keep flag, basket, review source
    sub = wa(sub="photo_people")
    check("sub filter", sub["total"] == r["wa_counts"]["photo_people"] and all(i["sub"] == "photo_people" for i in sub["items"]))
    v = r["items"][0]
    req("POST", "/api/actions/flag", {"ids": [v["id"]], "flag": "keep"})
    check("protection: 'Behalten' flag removes it from the cluster", all(i["id"] != v["id"] for i in wa()["items"]))
    req("POST", "/api/actions/flag", {"ids": [v["id"]], "flag": "keep", "on": False})
    req("POST", "/api/bins/put", {"ids": [v["id"]], "bin": "remove", "source": "suggestion"})
    check("basket: an image in 'Wird entfernt' is not listed twice", all(i["id"] != v["id"] for i in wa()["items"]))
    req("POST", "/api/bins/put", {"ids": [v["id"]], "bin": None})
    rv = req("GET", "/api/review?" + urllib.parse.urlencode({"cat": "whatsapp", "sub": "meme"}))
    check("review: WhatsApp cluster (group) as source", rv["total"] == r["wa_counts"]["meme"]
          and all(i["sub"] == "meme" and i["reasons"] for i in rv["items"]), f"{rv['total']} vs {r['wa_counts']['meme']}")
    rv_all = req("GET", "/api/review?" + urllib.parse.urlencode({"cat": "whatsapp"}))
    check("review: whole cluster in group order", rv_all["total"] == r["total"]
          and [SUBS.index(i["sub"]) for i in rv_all["items"]] == sorted(SUBS.index(i["sub"]) for i in rv_all["items"]))

    failed = [x for x in E.results if not x[1]]
    print(f"\n{len(E.results) - len(failed)}/{len(E.results)} checks passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
