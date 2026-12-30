#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
""""behalten" everywhere + reasons for disabled start buttons, against the TEST instance
after tests/e2e_bins.py. Never against real data.

  KS_URL=http://<ip>:8766 KS_PASS=<pw> python3 tests/e2e_kept.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
import e2e_test as E  # noqa: E402

check, req = E.check, E.req


def flag(ids, on=True):
    req("POST", "/api/actions/flag", {"ids": ids, "flag": "keep", "on": on})


def main():
    code, _, out = E.raw_post("/api/login", {"username": E.USER, "password": E.PASS}, use_jar=True)
    check("login", code == 200, f"{code} {out}")
    for b in ("remove", "keep"):                      # clean basket
        bb = req("GET", "/api/bins")[b]
        if bb:
            req("POST", "/api/bins/put", {"ids": [f["id"] for f in bb], "bin": None})

    # status fields used for the reasons below the start buttons
    fs, ss = req("GET", "/api/faces/status"), req("GET", "/api/suggest/status")
    check("status: folders_selected reported (faces, suggestions)", fs["folders_selected"] > 0 and ss["folders_selected"] > 0)

    # duplicates: a kept file is never offered for removal
    d = req("GET", "/api/dupes?limit=500")
    g = next(g for g in d["groups"] if len(g["ids"]) >= 2)
    victim = next(i for i in g["ids"] if i != g["keep"])
    flag([victim])
    g2 = next(x for x in req("GET", "/api/dupes?limit=500")["groups"] if x["key"] == g["key"])
    check("dupes: kept file is protected and becomes the suggested keeper", victim in g2["protected"] and g2["keep"] == victim
          and "behalten" in g2["keep_reasons"][0], f"{g2['protected']} keep={g2['keep']} {g2['keep_reasons']}")
    out = req("POST", "/api/dupes/apply", {"groups": [{"key": g["key"], "ids": g["ids"], "remove": [victim]}], "dry_run": True}, expect=400)
    check("dupes: removing a kept file refused", "behalten" in out["detail"], out["detail"])
    r = req("POST", "/api/actions/remove", {"ids": [victim], "dry_run": True})
    check("everywhere: kept file cannot be moved to the cleanup folder", not r["plan"] and r["errors"]
          and "behalten" in r["errors"][0]["error"], str(r)[:200])
    # mass rule: find a group spanning two folders, keep the file of the remove folder
    cat = {f["id"]: f for g_ in d["groups"] for f in g_["items"]}
    rule = None
    for gg in d["groups"]:
        fol = {cat[i]["folder"] for i in gg["ids"]}
        if len(fol) >= 2:
            a, b = sorted(fol)[:2]
            rule = (gg, a, b)
            break
    if rule:
        gg, keep_f, rm_f = rule
        rm_ids = [i for i in gg["ids"] if cat[i]["folder"] == rm_f]
        flag(rm_ids)
        pv = req("POST", "/api/dupes/rule/preview", {"keep_folder": keep_f, "remove_folder": rm_f})
        check("dupes rule: kept files are skipped", not set(rm_ids) & {f["id"] for f in pv["remove"]}
              and pv["skipped_kept"] >= len(rm_ids), f"skipped={pv['skipped_kept']}")
        flag(rm_ids, False)
        flag([victim])                # the rule group may contain the victim itself

    # person -> remove: kept images land in "Bleibt"
    persons = [p for p in req("GET", "/api/persons")["items"] if p["mark"] != "keep"]
    p = persons[0]
    files = req("GET", f"/api/files?person={p['id']}")["items"]
    k = files[0]["id"]
    flag([k])
    req("POST", "/api/bins/person", {"person": p["id"], "bin": "remove"})
    kb = {f["id"]: f for f in req("GET", "/api/bins")["keep"]}
    check("persons: 'Alle → Wird entfernt' puts kept images into 'Bleibt'", k in kb and kb[k]["note"].startswith("Als „behalten“")
          and kb[k]["kept"], str(kb.get(k, {}).get("note")))
    req("POST", "/api/bins/put", {"ids": [f["id"] for f in files], "bin": None})

    # view "Behalten" and lifting the mark
    kept = req("GET", "/api/kept")
    ids = {i["id"] for i in kept["items"]}
    check("view 'Behalten' lists all kept images", {victim, k} <= ids, f"{len(ids)}")
    s = req("GET", "/api/suggest")
    check("suggestions: kept images never suggested", not ids & {i["id"] for i in s["items"]})
    req("POST", "/api/kept/remove", {"ids": [victim, k]})
    kept2 = req("GET", "/api/kept")
    check("lift the mark: gone from 'Behalten'", not {victim, k} & {i["id"] for i in kept2["items"]})
    r = req("POST", "/api/actions/remove", {"ids": [victim], "dry_run": True})
    check("lift the mark: can be moved again", r["plan"] and not r["errors"], str(r)[:160])
    g3 = next(x for x in req("GET", "/api/dupes?limit=500")["groups"] if x["key"] == g["key"])
    check("lift the mark: dupes back to the normal suggestion", g3["keep"] == g["keep"] and not g3["protected"])

    failed = [x for x in E.results if not x[1]]
    print(f"\n{len(E.results) - len(failed)}/{len(E.results)} checks passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
