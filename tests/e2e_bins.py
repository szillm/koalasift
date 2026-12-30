#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Click-through bins test ("Wird entfernt" / "Bleibt"), against the TEST instance after
tests/e2e_v34.py. Never against real data.

  KS_URL=http://<ip>:8766 KS_PASS=<pw> python3 tests/e2e_bins.py
"""
import os
import sys
import urllib.parse

sys.path.insert(0, os.path.dirname(__file__))
import e2e_test as E  # noqa: E402

check, req, U = E.check, E.req, E.U
FOLDER = f"{U}/Fotos"


def review(**kw):
    return req("GET", "/api/review?" + urllib.parse.urlencode(kw))


def main():
    code, _, out = E.raw_post("/api/login", {"username": E.USER, "password": E.PASS}, use_jar=True)
    check("login", code == 200, f"{code} {out}")
    b0 = req("GET", "/api/bins")
    for b in ("remove", "keep"):                                   # start clean (idempotent rerun)
        if b0[b]:
            req("POST", "/api/bins/put", {"ids": [f["id"] for f in b0[b]], "bin": None})
    r0 = review(folder=FOLDER, unreviewed=1)
    a, b, c, d = r0["items"][:4]

    # decisions are collected, nothing happens to the files
    before = {f["path"]: E.stat(f["path"]) for f in (a, b, c, d)}
    req("POST", "/api/bins/put", {"ids": [a["id"], b["id"]], "bin": "remove"})
    req("POST", "/api/bins/put", {"ids": [c["id"]], "bin": "keep"})
    bins = req("GET", "/api/bins")
    check("bins: decisions collected", bins["counts"] == {"remove": 2, "keep": 1}, str(bins["counts"]))
    check("bins: files untouched while collecting", all(E.stat(p) == s and s for p, s in before.items()))
    r1 = review(folder=FOLDER, unreviewed=1)
    check("bins: binned images count as reviewed and do not come up again",
          r1["total"] == r0["total"] - 3 and not {a["id"], b["id"], c["id"]} & {i["id"] for i in r1["items"]},
          f"{r1['total']} vs {r0['total']}")
    r_all = review(folder=FOLDER, unreviewed=0)
    bin_of = {i["id"]: i["bin"] for i in r_all["items"]}
    check("bins: review list reports the bin", bin_of[a["id"]] == "remove" and bin_of[c["id"]] == "keep")

    # moving between bins, taking out again
    req("POST", "/api/bins/put", {"ids": [b["id"]], "bin": "keep"})
    bins = req("GET", "/api/bins")
    check("bins: move to the other bin", [f["id"] for f in bins["remove"]] == [a["id"]]
          and {f["id"] for f in bins["keep"]} == {b["id"], c["id"]}, str(bins["counts"]))
    req("POST", "/api/bins/put", {"ids": [d["id"]], "bin": "remove"})
    req("POST", "/api/bins/put", {"ids": [d["id"]], "bin": None})
    check("bins: taken out = not reviewed again", any(i["id"] == d["id"] for i in review(folder=FOLDER, unreviewed=1)["items"]))
    req("POST", "/api/bins/put", {"ids": [a["id"]], "bin": "bogus"}, expect=400)
    check("bins: unknown bin refused", True)

    # the "keep" bin protects from suggestions
    s = req("GET", "/api/suggest")
    victim = s["items"][0]
    req("POST", "/api/bins/put", {"ids": [victim["id"]], "bin": "keep"})
    check("bins: 'Bleibt' protects from suggestions", all(i["id"] != victim["id"] for i in req("GET", "/api/suggest")["items"]))
    req("POST", "/api/bins/put", {"ids": [victim["id"]], "bin": None})

    # apply: dry run first, then for real, then undo
    req("PUT", "/api/prefs", {"dry_run": True})
    r = req("POST", "/api/bins/apply", {"ids": [a["id"], c["id"]]})
    check("apply: dry run only plans, only files of the 'remove' bin",
          r["dry_run"] and [p["id"] for p in r["plan"]] == [a["id"]] and E.stat(a["path"]) == before[a["path"]], str(r)[:200])
    check("apply: dry run keeps the bin", req("GET", "/api/bins")["counts"]["remove"] == 1)
    req("PUT", "/api/prefs", {"dry_run": False})
    r = req("POST", "/api/bins/apply", {"ids": [a["id"]]})
    dst = r["done"][0]["dst"] if r.get("done") else ""
    check("apply: moved to the cleanup folder with owner kept", not r["dry_run"] and E.stat(a["path"]) == ""
          and E.stat(dst).startswith("33:0"), f"{dst} {E.stat(dst)}")
    check("apply: bin emptied for moved files", req("GET", "/api/bins")["counts"]["remove"] == 0)
    acts = req("GET", "/api/actions?limit=5")["items"]
    check("apply: journal entry", any(x["src"] == a["path"] and "Durchklicken" in (x.get("reason") or "") for x in acts))
    req("POST", f"/api/batches/{r['batch_id']}/undo")
    check("apply: undo restores the file", E.stat(a["path"]) == before[a["path"]], E.stat(a["path"]))
    req("POST", "/api/bins/apply", {"ids": [a["id"]]})
    check("apply: refuses files not in the 'remove' bin (nothing happens)", E.stat(a["path"]) == before[a["path"]])

    # finish: keep bin -> permanent flags
    n = req("POST", "/api/bins/finish", {})["count"]
    bins = req("GET", "/api/bins")
    check("finish: 'Bleibt' emptied into flags", n == 2 and bins["counts"]["keep"] == 0, f"{n} {bins['counts']}")
    r2 = review(folder=FOLDER, unreviewed=1)
    check("finish: images stay reviewed", not {b["id"], c["id"]} & {i["id"] for i in r2["items"]})
    req("POST", "/api/actions/flag", {"ids": [b["id"], c["id"]], "flag": "reviewed", "on": False})
    req("POST", "/api/actions/flag", {"ids": [b["id"], c["id"]], "flag": "keep", "on": False})
    req("PUT", "/api/prefs", {"dry_run": True})

    # ---- shared basket: persons and suggestions (V4.2)
    persons = req("GET", "/api/persons")["items"]
    keep_p = next((p for p in persons if p["mark"] == "keep"), None)
    keep_shas = {f["sha256"] for f in req("GET", f"/api/files?person={keep_p['id']}")["items"]} if keep_p else set()
    target, both = None, set()
    for p in persons:
        if p["mark"] == "keep":
            continue
        files = req("GET", f"/api/files?person={p['id']}")["items"]
        ov = {f["id"] for f in files if f["sha256"] in keep_shas}
        if ov and len(files) > len(ov):
            target, both, all_ids = p, ov, {f["id"] for f in files}
            break
    check("setup: a person sharing images with a 'keep' person", target is not None, str([(p["id"], p["mark"]) for p in persons]))
    if target:
        pv = req("POST", "/api/bins/person", {"person": target["id"], "bin": "remove", "preview": True})
        check("person -> remove (preview): counts only, important persons protected",
              pv["protected"] == len(both) and pv["remove"] == len(all_ids) - len(both)
              and req("GET", "/api/bins/counts") == {"remove": 0, "keep": 0}, f"{pv} both={len(both)} all={len(all_ids)}")
        r = req("POST", "/api/bins/person", {"person": target["id"], "bin": "remove"})
        bins = req("GET", "/api/bins")
        rem = {f["id"] for f in bins["remove"]}
        kp = {f["id"]: f for f in bins["keep"]}
        check("person -> remove: images with an important person land in 'Bleibt' with a note",
              set(kp) == both and all((kp[i]["note"] or "").startswith("Wichtige Person") for i in both)
              and all(kp[i]["protected"] for i in both), str([(kp[i]["note"], kp[i]["protected"]) for i in list(kp)[:2]]))
        check("person -> remove: the others land in 'Wird entfernt'", rem == all_ids - both, f"{len(rem)} vs {len(all_ids - both)}")
        check("person -> remove: source recorded", all(f["source"] == "person" for f in bins["remove"]))
        pb = req("GET", f"/api/bins?person={target['id']}")
        check("basket filtered by person (person page)", {f["id"] for f in pb["remove"]} | {f["id"] for f in pb["keep"]} == all_ids)
        check("counts endpoint", req("GET", "/api/bins/counts") == {"remove": len(rem), "keep": len(both)})
        req("POST", "/api/bins/person", {"person": 999999, "bin": "remove"}, expect=404)
        check("unknown person refused (404)", True)
        req("POST", "/api/bins/put", {"ids": list(all_ids), "bin": None})
    # suggestions: not listed twice
    s0 = req("GET", "/api/suggest")
    v = s0["items"][0]
    req("POST", "/api/bins/put", {"ids": [v["id"]], "bin": "remove", "source": "suggestion"})
    s1 = req("GET", "/api/suggest")
    check("suggestion in 'Wird entfernt' is not listed again, counted as in_basket",
          all(i["id"] != v["id"] for i in s1["items"]) and s1["counts"]["in_basket"] == s0["counts"].get("in_basket", 0) + 1, str(s1["counts"]))
    check("one shared basket: the suggestion shows up in the basket with its source",
          [f["source"] for f in req("GET", "/api/bins")["remove"] if f["id"] == v["id"]] == ["suggestion"])
    req("POST", "/api/bins/put", {"ids": [v["id"]], "bin": None})
    check("basket empty again", req("GET", "/api/bins/counts") == {"remove": 0, "keep": 0})

    # film strip: series of pictures taken within seconds or nearly identical (review list)
    items = review(folder=FOLDER)["items"]
    groups = {}
    for i, x in enumerate(items):
        if x.get("series"):
            groups.setdefault(x["series"], []).append(i)
    check("series: review list marks picture series", len(groups) >= 1, str(len(groups)))
    check("series: each series is a run of neighbours with the right size and positions",
          all(idx == list(range(idx[0], idx[0] + len(idx)))
              and all(items[j]["series_n"] == len(idx) >= 2 for j in idx)
              and [items[j]["series_pos"] for j in idx] == list(range(1, len(idx) + 1)) for idx in groups.values()))
    check("series: pictures outside a series have no series fields",
          all(not x.get("series_n") for x in items if not x.get("series")))

    # overview flow numbers and the "Demnächst" preference
    fl = req("GET", "/api/flow")
    check("flow: numbers for the overview steps", all(k in fl for k in ("images", "reviewed", "bins", "suggestions", "persons", "cleanup"))
          and 0 <= fl["reviewed"] <= fl["images"] and fl["bins"] == req("GET", "/api/bins/counts"), str(fl)[:300])
    check("flow: '_Aufräumen' totals present", isinstance(fl["cleanup"].get("files"), int), str(fl["cleanup"]))
    check("prefs: 'Demnächst' entries shown by default", req("GET", "/api/me").get("show_soon") is True)
    req("PUT", "/api/prefs", {"show_soon": False})
    check("prefs: 'Demnächst' can be switched off", req("GET", "/api/me")["show_soon"] is False)
    req("PUT", "/api/prefs", {"show_soon": True})

    failed = [r for r in E.results if not r[1]]
    print(f"\n{len(E.results) - len(failed)}/{len(E.results)} checks passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
