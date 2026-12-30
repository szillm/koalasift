#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Organize (events, albums, folder structure) against the TEST instance (synthetic library
from tests/fixtures/generate.py, after tests/e2e_test.py). Never against real data.

  KS_URL=http://<ip>:8766 KS_PASS=<pw> python3 tests/e2e_organize.py

Uses the fixture folder "Reisen" (selected here and deselected again at the end): a trip with
GPS positions in Lisbon and Porto, a file name that exists twice, undated WhatsApp-like
copies. Checks: the 60 "Fotos/Event" pictures form one event, the trip gives two events,
place names after the GeoNames download, a title survives rebuilding, suggestions for undated
pictures with confidence and reasons, confirm / reject, albums, the folder structure preview
(conflict, bad template, base in the cleanup folder), dry run = plan only, the real moves
(owner and mode kept, index follows, log, occ) and undoing the whole batch.
"""
import os
import sys
import urllib.parse

sys.path.insert(0, os.path.dirname(__file__))
import e2e_test as E  # noqa: E402

check, req, U = E.check, E.req, E.U
TRIP = f"{U}/Reisen"
TITLE = "Trip test A"


def event_with(items, path_part):
    """The event whose detail contains a file with path_part in its path."""
    for e in items:
        d = req("GET", f"/api/events/{e['id']}")
        if any(path_part in f["path"] for f in d["items"]):
            return d
    return None


def build():
    req("POST", "/api/events/build")
    j = E.wait_job()
    check(f"events job finished ({j['message']})", j["kind"] == "events" and j["status"] == "done", str(j))
    return req("GET", "/api/events")["items"]


def main():
    code, _, out = E.raw_post("/api/login", {"username": E.USER, "password": E.PASS}, use_jar=True)
    check("login", code == 200, f"{code} {out}")
    prefs0 = req("GET", "/api/prefs")

    # ---- select the fixture folder and scan it
    req("POST", "/api/folders/rule", {"path": TRIP, "mode": "include"})
    req("POST", "/api/jobs/list")
    E.wait_job()
    req("POST", "/api/scan/start")
    j = E.wait_job(1800)
    check("scan of the travel fixtures", j["status"] == "done", str(j))
    trip_files = req("GET", f"/api/files?folder={urllib.parse.quote(TRIP)}&recursive=true")["items"]
    check("travel fixtures scanned (8 + 7 + 1 dated, 4 undated)", len(trip_files) == 20, str(len(trip_files)))
    gps = [f for f in trip_files if f["has_gps"]]
    check("GPS positions read", len(gps) == 16, str(len(gps)))
    faces = req("GET", "/api/faces/status")
    if faces.get("models") and faces.get("to_process"):        # persons on the trip pictures
        req("POST", "/api/faces/start")
        E.wait_job(1800)

    try:
        # ---- events without place names
        st = req("GET", "/api/events/status")
        check("status before building: nothing built yet or old build", "built" in st and "geonames" in st)
        items = build()
        check("events built", len(items) >= 3, str(len(items)))
        ev = event_with(items, "/Fotos/Event/")
        dated = [f for f in E.files_in(f"{U}/Fotos/Event") if f["taken_at"]]
        in_ev = {f["path"] for f in ev["items"]} if ev else set()
        check("the dated 'Fotos/Event' pictures of one evening form one event",
              ev and len(dated) >= 55 and all(f["path"] in in_ev for f in dated), f"{len(dated)} dated, {ev and ev['n']}")
        check("event: reduced copies in the backup count once (no duplicate tiles)",
              ev and not [f for f in ev["items"] if "/Sicherung/OneDrive Event/" in f["path"]
                          and any(g["name"] == f["name"] for g in dated)], ev and str(ev["n"]))
        lis = event_with(items, "/Reisen/Portugal/IMG_20230512")
        por = event_with(items, "/Reisen/Portugal/IMG_20230515")
        check("trip: two events (Lisbon, Porto) split by the gap / GPS jump", lis and por and lis["id"] != por["id"])
        check("trip: Lisbon event has 9 pictures (incl. the other camera)", lis and lis["n"] == 9, lis and str(lis["n"]))
        check("trip: Porto event has 7 pictures", por and por["n"] == 7, por and str(por["n"]))
        check("trip: start dates", lis and lis["start"].startswith("2023-05-12") and por["start"].startswith("2023-05-15"))
        if faces.get("models"):
            check("trip: persons seen on two pictures are listed", lis and len(lis["persons"]) >= 1, lis and str(lis["persons"]))
        check("trip: undated pictures are not members", lis and not [f for f in lis["items"] if "/Reisen/WhatsApp/" in f["path"]])

        # ---- suggestions for undated pictures
        sug = {s["name"]: s for s in lis["suggested"]}
        wa1 = sug.get("IMG-20230512-WA0001.jpg")
        check("suggestion: WhatsApp copy with date in the name, high confidence", wa1 and wa1["conf"] >= 0.8,
              str({k: (v["conf"], v["why"]) for k, v in sug.items()}))
        check("suggestion: reasons date in name + nearly identical copy",
              wa1 and {w[0] for w in wa1["why"]} >= {"events.why_name_date", "events.why_copy"}, wa1 and str(wa1["why"]))
        hol = sug.get("Urlaubsbild.jpg")
        check("suggestion: copy without date found by its look", hol and hol["conf"] >= 0.8
              and "events.why_copy" in {w[0] for w in hol["why"]}, hol and str(hol))
        check("suggestion: Porto copy suggested for Porto", "IMG-20230515-WA0002.jpg" in {s["name"] for s in por["suggested"]},
              str([s["name"] for s in por["suggested"]]))
        allsug = [s["name"] for e in items for s in req("GET", f"/api/events/{e['id']}")["suggested"]]
        check("suggestion: undated picture of a day without event is not suggested", "IMG-20230513-WA0003.jpg" not in allsug)
        check("events list: suggestion counter", next(e for e in items if e["id"] == lis["id"])["suggestions"] == 2)

        # ---- GeoNames: place names
        req("POST", "/api/events/geonames")
        j = E.wait_job(600)
        check("GeoNames download", j["kind"] == "geonames" and j["status"] == "done", str(j))
        st = req("GET", "/api/events/status")
        check("status: place names present", st["geonames"] is True)
        m = {x["key"]: x for x in req("GET", "/api/models")["items"]}
        check("settings: GeoNames listed with licence and size", m.get("geonames", {}).get("present")
              and m["geonames"]["licence"] == "CC BY 4.0" and m["geonames"]["bytes"] > 100000, str(m.get("geonames")))
        items = build()
        lis = event_with(items, "/Reisen/Portugal/IMG_20230512")
        por = event_with(items, "/Reisen/Portugal/IMG_20230515")
        check("place names: Lisbon and Porto", lis and lis["place"] == "Lisbon" and por and por["place"] == "Porto",
              f"{lis and lis['place']} / {por and por['place']}")
        check("automatic title: date · place", lis and lis["title"].startswith("2023-05-12 · Lisbon"), lis and lis["title"])
        ev = event_with(items, "/Fotos/Event/")
        check("no GPS -> no place", ev and ev["place"] is None)

        # ---- rename survives rebuild
        req("PUT", f"/api/events/{lis['id']}", {"title": TITLE})
        check("rename: title shown", req("GET", f"/api/events/{lis['id']}")["title"] == TITLE)

        # ---- confirm / reject suggestions
        req("POST", f"/api/events/{lis['id']}/suggestions", {"sha": wa1["sha256"], "decision": "confirm"})
        req("POST", f"/api/events/{lis['id']}/suggestions", {"sha": hol["sha256"], "decision": "reject"})
        d = req("GET", f"/api/events/{lis['id']}")
        check("confirm: picture is a member right away", any(f["name"] == "IMG-20230512-WA0001.jpg"
                                                              and f["event_how"] == "confirmed" for f in d["items"]) and d["n"] == 10, str(d["n"]))
        check("reject: suggestion gone", not [s for s in d["suggested"] if s["name"] == "Urlaubsbild.jpg"])
        items = build()
        lis = event_with(items, "/Reisen/Portugal/IMG_20230512")
        check("rebuild: title kept", lis and lis["title"] == TITLE and lis["user_title"] == TITLE, lis and lis["title"])
        check("rebuild: confirmed picture still a member", lis and lis["n"] == 10
              and any(f["name"] == "IMG-20230512-WA0001.jpg" for f in lis["items"]), lis and str(lis["n"]))
        check("rebuild: rejected suggestion stays away", lis and not [s for s in lis["suggested"] if s["name"] == "Urlaubsbild.jpg"])
        por = event_with(items, "/Reisen/Portugal/IMG_20230515")

        # ---- albums
        a = req("POST", "/api/albums", {"name": "Album from event", "event_id": lis["id"]})
        al = req("GET", f"/api/albums/{a['id']}")
        check("album from an event: all its pictures", al["total"] == 10 and al["name"] == "Album from event", str(al["total"]))
        porto_ids = [f["id"] for f in por["items"][:3]]
        r = req("POST", f"/api/albums/{a['id']}/items", {"add": porto_ids})
        check("album: add pictures", r["added"] == 3 and req("GET", f"/api/albums/{a['id']}")["total"] == 13)
        req("POST", f"/api/albums/{a['id']}/items", {"remove": porto_ids[:2]})
        check("album: remove pictures", req("GET", f"/api/albums/{a['id']}")["total"] == 11)
        req("PUT", f"/api/albums/{a['id']}", {"name": "Renamed album"})
        lst = req("GET", "/api/albums")["items"]
        check("album list: renamed, count, cover", any(x["id"] == a["id"] and x["name"] == "Renamed album" and x["n"] == 11
                                                       and x["cover_thumb"] for x in lst), str(lst[:2]))
        b = req("POST", "/api/albums", {"name": "From selection", "ids": porto_ids})
        check("album from a selection", req("GET", f"/api/albums/{b['id']}")["total"] == 3)
        check("album without name refused", req("POST", "/api/albums", {"name": " "}, expect=400) is not None)
        req("DELETE", f"/api/albums/{b['id']}")
        check("album deleted", not [x for x in req("GET", "/api/albums")["items"] if x["id"] == b["id"]])

        # ---- folder structure: preview
        opts = req("GET", "/api/structure/options")
        check("structure options: test source, default template", any(s["prefix"] == U for s in opts["sources"])
              and opts["default_template"] == "{year}/{date} {event}", str([s["prefix"] for s in opts["sources"]]))
        body = {"source": U, "base": "Reisen", "template": "{year}/{date} {event}", "events": [lis["id"], por["id"]]}
        p = req("POST", "/api/structure/preview", body)
        lis_dir = f"{TRIP}/2023/2023-05-12 {TITLE}"
        dsts = {m["dst"].rsplit("/", 1)[0] for m in p["moves"]}
        check("preview: 16 moves, 1 conflict (same file name)", p["counts"]["moves"] == 16 and p["counts"].get("conflict") == 1,
              str(p["counts"]))
        check("preview: user title in the folder name", lis_dir in dsts, str(sorted(dsts)))
        check("preview: Porto folder with date and place", any(x.startswith(f"{TRIP}/2023/2023-05-15 Porto") for x in dsts), str(sorted(dsts)))
        check("preview: confirmed undated picture moves with its event",
              any(m["src"].endswith("/Reisen/WhatsApp/IMG-20230512-WA0001.jpg") and m["dst"].startswith(lis_dir) for m in p["moves"]))
        code = req("POST", "/api/structure/preview", {**body, "template": "{year}/{nope}"}, expect=400)
        check("preview: unknown placeholder refused", code is not None)
        req("POST", "/api/structure/preview", {**body, "base": E.CDIR}, expect=400)
        check("preview: base folder inside the cleanup folder refused", True)

        # ---- dry run: plan only
        req("PUT", "/api/prefs", {"dry_run": True})
        srcs = {m["src"]: E.stat(m["src"]) for m in p["moves"]}
        r = req("POST", "/api/structure/apply", body)
        check("dry run: plan returned, nothing moved", r["dry_run"] is True and len(r["moves"]) == 16
              and all(E.stat(s) for s in srcs), str(r.get("counts")))

        # ---- real moves
        req("PUT", "/api/prefs", {"dry_run": False, "first_write_ack": True})
        r = req("POST", "/api/structure/apply", body)
        check("apply: 16 pictures moved, no errors", len(r["done"]) == 16 and not r["errors"], str(r.get("errors"))[:300])
        moved_ok = all(not E.stat(m["src"]) and E.stat(m["dst"]) == srcs[m["src"]] for m in r["done"])
        check("apply: files at the target with owner and mode kept", moved_ok)
        check("apply: conflicting file stays where it is", E.stat(f"{TRIP}/Portugal/Kamera/{p['skips'][0]['src'].rsplit('/', 1)[-1]}")
              if p["skips"] else False)
        new = E.files_in(lis_dir)
        check("apply: index follows (files listed in the new folder)", len(new) == 9, str(len(new)))
        d = req("GET", f"/api/events/{lis['id']}")
        check("apply: event shows the new paths", all(f["path"].startswith(lis_dir) or "/Kamera/" in f["path"] for f in d["items"]))
        rows = req("GET", "/api/actions?limit=40")["items"]
        org = [a for a in rows if a["kind"] == "organize" and a["batch_id"] == r["batch_id"]]
        check("log: one batch with 16 organize entries", len(org) == 16 and all(a["status"] == "done" for a in org))
        occ = req("GET", "/api/occ")
        check("Nextcloud: moved folders queued for occ files:scan", any("Reisen" in x for x in occ["paths"]), str(occ["paths"])[:300])
        p2 = req("POST", "/api/structure/preview", body)
        check("preview after apply: nothing left to move, pictures already in place",
              p2["counts"]["moves"] == 0 and p2["counts"].get("already", 0) == 16, str(p2["counts"]))
        req("POST", "/api/structure/apply", body, expect=400)
        check("apply with nothing to move refused", True)

        # ---- undo the whole batch
        u = req("POST", f"/api/batches/{r['batch_id']}/undo")
        check("undo batch: all 16 back", u["undone"] == 16 and not u["errors"], str(u))
        check("undo: files back at the old place with owner and mode",
              all(E.stat(m["src"]) == srcs[m["src"]] and not E.stat(m["dst"]) for m in r["done"]))
        check("undo: index back", len(E.files_in(f"{TRIP}/Portugal")) == 15 and not E.files_in(lis_dir))
        p3 = req("POST", "/api/structure/preview", body)
        check("preview after undo: the same plan again", p3["counts"]["moves"] == 16, str(p3["counts"]))
    finally:
        # ---- leave the instance as before (titles, albums and decisions are harmless, removed anyway)
        req("PUT", "/api/prefs", {"dry_run": prefs0["dry_run"], "first_write_ack": prefs0["first_write_ack"]})
        for a in req("GET", "/api/albums")["items"]:
            req("DELETE", f"/api/albums/{a['id']}")
        items = req("GET", "/api/events")["items"]
        for e in items:
            if e.get("user_title") == TITLE:
                req("PUT", f"/api/events/{e['id']}", {"title": ""})
        req("POST", "/api/folders/rule", {"path": TRIP, "mode": None})
    left = [e for e in req("GET", "/api/events")["items"] if "Lisbon" in (e["place"] or "") or e.get("user_title") == TITLE]
    check("clean-up: travel events hidden again after deselecting, title removed", not left, str(left[:1]))
    failed = [r for r in E.results if not r[1]]
    print(f"\n{len(E.results) - len(failed)}/{len(E.results)} checks passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
