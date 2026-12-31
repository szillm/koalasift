#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Album workflow end to end on the TEST instance (synthetic data only). Run after the events
were built (tests/e2e_organize.py).

Shortcuts 1-9 per album (each digit once, removable), rename; suggested albums from events,
places and persons (only listed, nothing created until confirmed; a confirmed suggestion holds
the pictures of its event, a suggestion with dropped pictures only those); sorted-out pictures
(basket column "Aussortieren") are refused with check_skipped and left out of suggestions; a
whole event dropped onto an album; the event detail says which pictures are kept / sorted out;
old video addresses are handled in the browser (ui_workflow). Albums of the test are removed.

  KS_URL=http://<ip>:8766 KS_PASS=<pw> python3 tests/e2e_workflow.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
import e2e_test as E  # noqa: E402

check, req = E.check, E.req
PFX = "E2E W "


def mine():
    return [a for a in req("GET", "/api/albums")["items"] if a["name"].startswith(PFX)]


def cleanup(extra=()):
    for a in mine():
        req("DELETE", f"/api/albums/{a['id']}")
    for aid in extra:
        req("DELETE", f"/api/albums/{aid}", expect=None)


def main():
    code, _, _ = E.raw_post("/api/login", {"username": E.USER, "password": E.PASS}, use_jar=True)
    check("login", code == 200)
    cleanup()
    created = []
    binned = []
    try:
        run(created, binned)
    finally:
        if binned:
            req("POST", "/api/bins/put", {"ids": binned, "bin": None})
        cleanup(created)
    failed = [r for r in E.results if not r[1]]
    print(f"\n{len(E.results) - len(failed)}/{len(E.results)} checks passed")
    sys.exit(1 if failed else 0)


def run(created, binned):
    evs = sorted(req("GET", "/api/events")["items"], key=lambda e: -e["n"])
    check("events built", len(evs) >= 2, str(len(evs)))
    if len(evs) < 2:
        return
    a1 = req("POST", "/api/albums", {"name": PFX + "Eins"})["id"]
    a2 = req("POST", "/api/albums", {"name": PFX + "Zwei"})["id"]

    # ---- shortcuts
    req("PUT", f"/api/albums/{a1}", {"keyslot": 1})
    req("PUT", f"/api/albums/{a2}", {"keyslot": 2})
    ks = {a["id"]: a["keyslot"] for a in mine()}
    check("shortcuts 1 and 2 assigned", ks.get(a1) == 1 and ks.get(a2) == 2, str(ks))
    req("PUT", f"/api/albums/{a2}", {"keyslot": 1})
    ks = {a["id"]: a["keyslot"] for a in mine()}
    check("each digit once: 1 moves to the other album", ks.get(a2) == 1 and ks.get(a1) is None, str(ks))
    req("PUT", f"/api/albums/{a2}", {"keyslot": None})
    check("shortcut removed", {a["id"]: a["keyslot"] for a in mine()}.get(a2) is None)
    req("PUT", f"/api/albums/{a1}", {"keyslot": 12}, expect=400)
    req("PUT", f"/api/albums/{a1}", {"name": PFX + "Eins neu"})
    check("rename in place", any(a["name"] == PFX + "Eins neu" for a in mine()))

    # ---- sorted-out pictures do not go into albums
    big, small = evs[0], evs[1]
    d = req("GET", f"/api/events/{big['id']}")
    check("event detail: kept / sorted out per picture", all("kept" in f and "skipped" in f for f in d["items"]))
    # a picture without a second copy: a content with another copy that is not sorted out
    # still goes into suggested albums (the kept copy counts)
    dup_ids = set()

    def ids_in(x):
        if isinstance(x, dict):
            if isinstance(x.get("id"), int):
                dup_ids.add(x["id"])
            for v in x.values():
                ids_in(v)
        elif isinstance(x, list):
            for v in x:
                ids_in(v)
    ids_in(req("GET", "/api/dupes?limit=100000").get("groups"))
    single = [f["id"] for f in d["items"] if f["id"] not in dup_ids]
    check("event has pictures without copies", len(single) >= 3, str(len(single)))
    out = single[0]
    other = [f["id"] for f in d["items"] if f["id"] != out]
    req("POST", "/api/bins/put", {"ids": [out], "bin": "remove"})
    binned.append(out)
    r = req("POST", f"/api/albums/{a1}/items", {"add": [out, other[0]], "check_skipped": True})
    check("sorted-out picture refused, the other added", r["skipped_ids"] == [out] and r["added"] == 1, str(r))
    r = req("POST", f"/api/albums/{a1}/items", {"add": [out], "check_skipped": True})
    check("only sorted-out: nothing added", r["added"] == 0 and r["skipped_ids"] == [out])
    d2 = req("GET", f"/api/events/{big['id']}")
    check("event detail shows the picture as sorted out", next(f for f in d2["items"] if f["id"] == out)["skipped"] is True)

    # ---- whole event onto an album
    r = req("POST", f"/api/albums/{a2}/items", {"event": small["id"], "check_skipped": True})
    n_small = req("GET", f"/api/albums/{a2}")["total"]
    check("whole event dropped onto an album", r["added"] >= 1 and n_small == r["added"], f"{r} total {n_small} vs {small['n']}")

    # ---- suggested albums: only suggestions until confirmed
    before = len(req("GET", "/api/albums")["items"])
    props = req("GET", "/api/albums/proposals")["items"]
    check("suggested albums from events listed", any(p["kind"] == "event" for p in props), str(props[:3]))
    check("listing suggestions creates nothing", len(req("GET", "/api/albums")["items"]) == before)
    pe = next((p for p in props if p["kind"] == "event" and p["key"] == str(big["id"])), None) or \
        next(p for p in props if p["kind"] == "event")
    name = pe["name"]           # same name as the suggestion: it must disappear from the list
    r = req("POST", "/api/albums/proposal", {"kind": "event", "key": pe["key"], "name": name})
    created.append(r["id"])
    ev_n = len(req("GET", f"/api/events/{pe['key']}")["items"])
    sk = 1 if pe["key"] == str(big["id"]) else 0
    check("confirmed suggestion: album with the pictures of the event (sorted-out left out)", r["n"] == ev_n - sk, f"{r} vs {ev_n} - {sk}")
    props2 = req("GET", "/api/albums/proposals")["items"]
    check("a confirmed suggestion is not offered again", not any(p["kind"] == "event" and p["key"] == pe["key"] for p in props2))
    pick = other[:2]
    r = req("POST", "/api/albums/proposal", {"kind": "event", "key": str(small["id"]), "name": PFX + "Gezogen", "ids": pick + [out]})
    created.append(r["id"])
    check("pictures dropped onto a suggestion: only those, sorted-out left out", r["n"] == len(pick) and r["skipped_ids"] == [out], str(r))
    req("POST", "/api/albums/proposal", {"kind": "bogus", "key": "1", "name": PFX + "x"}, expect=400)
    req("POST", "/api/albums/proposal", {"kind": "event", "key": str(small["id"]), "name": "  "}, expect=400)


if __name__ == "__main__":
    main()
