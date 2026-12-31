#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Work mode, albums and album export end to end on the TEST instance (synthetic data only).

Work mode: default "Clean up" for an existing installation, a source with its own mode is marked
"differs", switching changes only the sources that follow the default (an archive keeps its own
mode also when the switch goes back and forth), apply=false only sets
the default, new sources get the work mode, bad values refused.
Albums: a picture in several albums, manual order (reorder, new pictures at the end), adding
twice adds nothing (undo only removes what was added), rename, delete removes only the album
(files stay), suggestions from events are only suggestions.
Review filters: only kept / included, without album, year, event, place; facets.
Album export: target validation (archive source, folder source, outside the allowed areas),
preview (count, size, free space, folder per album, 001_ prefix), dry run writes nothing, real
copies (no links) with checksum, time stamps and the owner of the target, second run copies
nothing, changed copies are never overwritten, deleted copies are not written again, new
pictures are added with the next number, name conflicts get " (2)" (folder and file), sources
byte-identical, an export inside the Nextcloud source is excluded from the scan and only its
folder is queued for occ files:scan.

  KS_URL=http://<ip>:8766 KS_PASS=<pw> python3 tests/e2e_albums.py [--keep | --cleanup]
"""
import hashlib
import os
import sys
import time

sys.path.insert(0, os.path.dirname(__file__))
import e2e_test as E  # noqa: E402
from e2e_sources import MEDIA, q, root, wait_kind  # noqa: E402

check, req = E.check, E.req
ARCH = "Albumtest Archiv"
DA, DX = "albarch", "albexport"
NC_EXP = "Albumexport Test"
PFX = "E2E "


def sha_file(p):
    with open(p, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def by_name(n):
    return next((s for s in req("GET", "/api/sources")["items"] if s["name"] == n), None)


def my_albums():
    return [a for a in req("GET", "/api/albums")["items"] if a["name"].startswith(PFX)]


def cleanup():
    req("PUT", "/api/prefs", {"dry_run": True})
    req("PUT", "/api/work-mode", {"mode": "cleanup", "apply": False})
    for a in my_albums():
        req("DELETE", f"/api/albums/{a['id']}")
    s = by_name(ARCH)
    if s:
        req("DELETE", f"/api/sources/{s['id']}")
    for s in req("GET", "/api/sources")["items"]:          # sources follow the default again
        if s["name"] != ARCH and s["mode"] != "cleanup" and s["prefix"] == E.U:
            req("PUT", f"/api/sources/{s['id']}", {"mode": "cleanup"})
    root(f"rm -rf /media/{DA} /media/{DX} '/library/{E.U}/{NC_EXP}'")
    req("POST", "/api/folders/rule", {"path": f"{E.U}/{NC_EXP}", "mode": None})


def main():
    code, _, _ = E.raw_post("/api/login", {"username": E.USER, "password": E.PASS}, use_jar=True)
    check("login", code == 200)
    if "--cleanup" in sys.argv:
        cleanup()
        check("albums, archive and export removed again", not my_albums() and by_name(ARCH) is None
              and req("GET", "/api/work-mode")["mode"] == "cleanup")
    else:
        cleanup()
        try:
            run()
        finally:
            req("PUT", "/api/prefs", {"dry_run": True})
            req("PUT", "/api/work-mode", {"mode": "cleanup", "apply": False})
            if "--keep" not in sys.argv:
                cleanup()
    failed = [r for r in E.results if not r[1]]
    print(f"\n{len(E.results) - failed.__len__()}/{len(E.results)} checks passed")
    sys.exit(1 if failed else 0)


def run():
    fotos = [f for f in E.files_in(f"{E.U}/Fotos/Handy") if f.get("integrity") == "ok" and f.get("media", "image") == "image"]
    check("synthetic pictures available", len(fotos) >= 8, str(len(fotos)))
    nc = next(s for s in req("GET", "/api/sources")["items"] if s["prefix"] == E.U)

    # ================================================================ work mode
    wm = req("GET", "/api/work-mode")
    check("work mode: existing installation stays 'cleanup'", wm["mode"] == "cleanup" and req("GET", "/api/me")["work_mode"] == "cleanup", str(wm))
    req("PUT", "/api/work-mode", {"mode": "bogus"}, expect=400)
    root(f"mkdir -p /media/{DA} && cp -p '/library/{fotos[7]['path']}' /media/{DA}/ && chown -R 33:0 /media/{DA}")
    a = req("POST", "/api/sources", {"name": ARCH, "kind": "folder", "path": f"/media/{DA}", "role": "backup",
                                     "writable": True, "mode": "preserve"})
    rows = {s["name"]: s for s in req("GET", "/api/sources")["items"]}
    check("work mode: source with its own mode is marked 'differs'", rows[ARCH]["differs"] and not rows[nc["name"]]["differs"],
          str({k: (v["mode"], v["differs"]) for k, v in rows.items()}))
    r = req("PUT", "/api/work-mode", {"mode": "preserve"})
    rows = {s["name"]: s for s in req("GET", "/api/sources")["items"]}
    check("work mode: switching changes the sources that followed the default", nc["name"] in r["changed"]
          and ARCH not in r["changed"] and rows[nc["name"]]["mode"] == "preserve" and not r["differs"], str(r))
    check("work mode: nothing differs after the switch", not any(s["differs"] for s in rows.values()))
    r = req("PUT", "/api/work-mode", {"mode": "cleanup"})
    rows = {s["name"]: s for s in req("GET", "/api/sources")["items"]}
    check("work mode: back to 'cleanup' for all that follow the default", rows[nc["name"]]["mode"] == "cleanup"
          and nc["name"] in r["changed"], str(r))
    check("work mode: the archive keeps its own mode after switching back and forth", rows[ARCH]["mode"] == "preserve"
          and rows[ARCH]["differs"] and ARCH not in r["changed"], str(r))
    req("PUT", f"/api/sources/{a['id']}", {"mode": "cleanup"})
    r = req("PUT", "/api/work-mode", {"mode": "preserve"})
    check("work mode: a source set to the default mode follows it again", ARCH in r["changed"], str(r))
    req("PUT", "/api/work-mode", {"mode": "cleanup"})
    req("PUT", f"/api/sources/{a['id']}", {"mode": "preserve"})
    r = req("PUT", "/api/work-mode", {"mode": "preserve", "apply": False})
    rows = {s["name"]: s for s in req("GET", "/api/sources")["items"]}
    check("work mode: apply=false only sets the default", r["changed"] == [] and rows[nc["name"]]["mode"] == "cleanup"
          and rows[nc["name"]]["differs"] and not rows[ARCH]["differs"], str(r))
    req("PUT", "/api/work-mode", {"mode": "cleanup", "apply": False})

    # ================================================================ albums
    f0, f1, f2, f3, f4 = fotos[:5]
    u = req("POST", "/api/albums", {"name": PFX + "Urlaub", "ids": [f0["id"], f1["id"], f2["id"]]})
    fam = req("POST", "/api/albums", {"name": PFX + "Familie", "ids": [f1["id"]]})
    check("album: a picture can be in several albums",
          sorted(req("GET", f"/api/file/{f1['id']}/albums")["albums"]) == sorted([u["id"], fam["id"]]))
    d = req("GET", f"/api/albums/{u['id']}")
    check("album: order = order of adding", [x["id"] for x in d["items"]] == [f0["id"], f1["id"], f2["id"]],
          str([x["id"] for x in d["items"]]))
    req("PUT", f"/api/albums/{u['id']}/order", {"ids": [f2["id"], f0["id"], f1["id"]]})
    d = req("GET", f"/api/albums/{u['id']}")
    check("album: manual order stored", [x["id"] for x in d["items"]] == [f2["id"], f0["id"], f1["id"]]
          and [x["order"] for x in d["items"]] == [1, 2, 3])
    r = req("POST", f"/api/albums/{u['id']}/items", {"add": [f3["id"]]})
    d = req("GET", f"/api/albums/{u['id']}")
    check("album: a new picture goes to the end of the manual order", [x["id"] for x in d["items"]][-1] == f3["id"]
          and r["added_ids"] == [f3["id"]], str(r))
    r = req("POST", f"/api/albums/{u['id']}/items", {"add": [f0["id"]]})
    check("album: adding again adds nothing (undo would remove nothing)", r["added"] == 0 and r["added_ids"] == [], str(r))
    check("album: items carry event / place / persons for grouping",
          all(k in d["items"][0] for k in ("event", "place", "persons", "order", "taken_at")))
    req("PUT", f"/api/albums/{fam['id']}", {"name": PFX + "Familie 2025"})
    check("album: renamed", any(x["name"] == PFX + "Familie 2025" for x in my_albums()))
    n_files = len(req("GET", f"/api/files?folder={q(E.U)}&recursive=true")["items"])
    req("DELETE", f"/api/albums/{fam['id']}")
    check("album: deleting removes only the album", fam["id"] not in [x["id"] for x in my_albums()]
          and len(req("GET", f"/api/files?folder={q(E.U)}&recursive=true")["items"]) == n_files
          and E.sha(f1["path"]) != "")

    # suggestions from events (only offered, nothing added automatically)
    evs = [e for e in req("GET", "/api/events")["items"] if e["n"] >= 3]
    if evs:
        ev = evs[0]
        members = req("GET", f"/api/events/{ev['id']}")["items"]
        s_al = req("POST", "/api/albums", {"name": PFX + "Vorschlag", "ids": [members[0]["id"]]})
        d = req("GET", f"/api/albums/{s_al['id']}")
        sg = [x for x in d["suggestions"] if x["kind"] == "event" and x["key"] == ev["id"]]
        check("suggestion: rest of the event offered", sg and sg[0]["n"] >= 2 and d["total"] == 1, str(d["suggestions"])[:300])
        r = req("POST", f"/api/albums/{s_al['id']}/suggestion", {"kind": "event", "key": ev["id"]})
        d = req("GET", f"/api/albums/{s_al['id']}")
        check("suggestion: taken on request", r["added"] >= 2 and d["total"] == 1 + r["added"]
              and not [x for x in d["suggestions"] if x["kind"] == "event" and x["key"] == ev["id"]], str(r))
        req("DELETE", f"/api/albums/{s_al['id']}")
    else:
        check("suggestion: events available in the synthetic library", False, "no events built")

    # ================================================================ review filters
    req("POST", "/api/bins/put", {"ids": [f4["id"]], "bin": "keep"})
    r = req("GET", "/api/review?kept=1&limit=1000")
    ids = {x["id"] for x in r["items"]}
    check("review filter: only kept / included pictures", f4["id"] in ids and f0["id"] not in ids, str(len(ids)))
    req("POST", "/api/bins/put", {"ids": [f4["id"]], "bin": None})
    r_all = req("GET", "/api/review?limit=0")["total"]
    r_no = req("GET", "/api/review?noalbum=1&limit=5000")
    ids = {x["id"] for x in r_no["items"]}
    check("review filter: without album", r_no["total"] < r_all and not ({f0["id"], f1["id"], f2["id"], f3["id"]} & ids)
          and f4["id"] in ids, f"{r_no['total']} / {r_all}")
    fc = req("GET", "/api/review/facets")
    check("review facets: years and events", fc["years"] and isinstance(fc["events"], list), str(fc)[:200])
    if fc["years"]:
        y = fc["years"][0]["year"]
        r = req("GET", f"/api/review?year={y}&limit=5000")
        check("review filter: year", r["total"] > 0 and all((x.get("taken_at") or "").startswith(y) for x in r["items"]), y)
    if evs:
        r = req("GET", f"/api/review?event={evs[0]['id']}&limit=5000")
        shas = {x["sha256"] for x in req("GET", f"/api/events/{evs[0]['id']}")["items"]}
        check("review filter: event", r["total"] >= len(shas) and all(x["sha256"] in shas for x in r["items"]), str(r["total"]))
    if fc["places"]:
        pl = fc["places"][0]["place"]
        r = req("GET", f"/api/review?place={q(pl)}&limit=5000")
        check("review filter: place", r["total"] > 0, pl)

    # ================================================================ album export
    req("PUT", "/api/albums/" + str(u["id"]) + "/order", {"ids": [f0["id"], f1["id"], f2["id"], f3["id"]]})
    root(f"mkdir -p /media/{DX} && chown 33:0 /media/{DX}")
    src_before = {f["path"]: E.sha(f["path"]) for f in (f0, f1, f2, f3)}
    r = req("PUT", "/api/album-export", {"path": f"/media/{DA}/Export"}, expect=400)
    check("export: inside an archive source refused", "Quelle" in r["detail"], r["detail"])
    r = req("PUT", "/api/album-export", {"path": "/etc/koala"}, expect=400)
    check("export: outside the allowed areas refused", "freigegebenen" in r["detail"], r["detail"])
    r = req("PUT", "/api/album-export", {"path": f"/media/{DX}", "sub": "bogus"}, expect=400)
    cfg = req("PUT", "/api/album-export", {"path": f"/media/{DX}", "sub": "", "prefix": True})
    check("export: target saved", {k: cfg.get(k) for k in ("path", "sub", "prefix", "target")} == {"path": f"/media/{DX}", "sub": "", "prefix": True, "target": "folder"}, str(cfg))
    p = req("POST", "/api/album-export/preview", {"albums": [u["id"]]})
    names = [x for x in p["sample"]]
    check("export preview: count, size, free space", p["counts"]["new"] == 4 and p["bytes"] > 0 and p["free"] and p["enough_space"], str(p["counts"]))
    check("export preview: one folder per album, order prefix", names and all(n.startswith(PFX + "Urlaub/") for n in names)
          and [n.split("/")[-1][:4] for n in names] == ["001_", "002_", "003_", "004_"], str(names))
    req("PUT", "/api/prefs", {"dry_run": True})
    r = req("POST", "/api/album-export/run", {"albums": [u["id"]]})
    check("export: dry run writes nothing", r["dry_run"] and not os.listdir(os.path.join(MEDIA, DX)), str(os.listdir(os.path.join(MEDIA, DX))))
    req("PUT", "/api/prefs", {"dry_run": False, "first_write_ack": True})
    r = req("POST", "/api/album-export/run", {"albums": [u["id"]]})
    check("export: copies written", not r["dry_run"] and r["copied"] == 4 and not r["errors"], str(r)[:300])
    adir = os.path.join(MEDIA, DX, PFX + "Urlaub")
    got = sorted(os.listdir(adir))
    check("export: file names keep the album order", [g[:4] for g in got] == ["001_", "002_", "003_", "004_"], str(got))
    first = os.path.join(adir, got[0])
    st = os.stat(first)
    check("export: real copy, no link", st.st_nlink == 1 and not os.path.islink(first))
    check("export: checksum equal to the original", sha_file(first) == f0["sha256"])
    check("export: time stamp of the original kept", abs(st.st_mtime - f0["mtime"]) < 2, f"{st.st_mtime} vs {f0['mtime']}")
    check("export: owner like the target folder (PUID:PGID)", st.st_uid == 33, str(st.st_uid))
    check("export: no temporary files left", not [x for x in got if x.startswith(".koalasift-tmp")])
    r = req("POST", "/api/album-export/run", {"albums": [u["id"]]})
    check("export again: nothing copied twice", r["copied"] == 0 and r["counts"]["unchanged"] == 4, str(r)[:300])
    # changed and deleted copies are respected
    root(f"sh -c \"printf 'x' >> '/media/{DX}/{PFX}Urlaub/{got[1]}'\" && rm '/media/{DX}/{PFX}Urlaub/{got[2]}'")
    changed = sha_file(os.path.join(adir, got[1]))
    p = req("POST", "/api/album-export/preview", {"albums": [u["id"]]})
    check("export preview: changed and deleted copies recognised", p["counts"]["modified"] == 1 and p["counts"]["deleted"] == 1
          and p["counts"]["new"] == 0, str(p["counts"]))
    r = req("POST", "/api/album-export/run", {"albums": [u["id"]]})
    check("export: changed copy never overwritten", sha_file(os.path.join(adir, got[1])) == changed and r["copied"] == 0)
    check("export: deleted copy not written again", not os.path.exists(os.path.join(adir, got[2])))
    # new picture: next number
    req("POST", f"/api/albums/{u['id']}/items", {"add": [f4["id"]]})
    r = req("POST", "/api/album-export/run", {"albums": [u["id"]]})
    new = sorted(set(os.listdir(adir)) - set(got))
    check("export: new picture added with the next number", r["copied"] == 1 and new and new[0].startswith("005_"), str(new))
    # name conflicts: a foreign folder with the album's name gets " (2)"
    k = req("POST", "/api/albums", {"name": PFX + "Konflikt", "ids": [f0["id"]]})
    root(f"mkdir -p '/media/{DX}/{PFX}Konflikt' && touch '/media/{DX}/{PFX}Konflikt/fremd.txt' && chown -R 33:0 /media/{DX}")
    p = req("POST", "/api/album-export/preview", {"albums": [k["id"]]})
    rel = p["sample"][0] if p["sample"] else ""
    check("export: foreign folder with the album name -> ' (2)'", rel.startswith(PFX + "Konflikt (2)/"), rel)
    r = req("POST", "/api/album-export/run", {"albums": [k["id"]]})
    check("export: copy in the ' (2)' folder, foreign folder untouched", r["copied"] == 1
          and os.path.exists(os.path.join(MEDIA, DX, rel))
          and os.listdir(os.path.join(MEDIA, DX, PFX + "Konflikt")) == ["fremd.txt"])
    # a file in the way inside the album's own folder gets " (2)"
    req("POST", f"/api/albums/{u['id']}/items", {"add": [fotos[5]["id"]]})
    p = req("POST", "/api/album-export/preview", {"albums": [u["id"]]})
    rel = p["sample"][0] if p["sample"] else ""
    check("export: next new picture of the album", rel.startswith(PFX + "Urlaub/006_"), rel)
    root(f"touch '/media/{DX}/{rel}' && chown 33:0 '/media/{DX}/{rel}'")
    p = req("POST", "/api/album-export/preview", {"albums": [u["id"]]})
    rel2 = p["sample"][0] if p["sample"] else ""
    stem, ext = os.path.splitext(rel)
    check("export: file in the way -> ' (2)'", rel2 == f"{stem} (2){ext}", rel2)
    r = req("POST", "/api/album-export/run", {"albums": [u["id"]]})
    check("export: conflict copy written, existing file untouched", r["copied"] == 1
          and os.path.getsize(os.path.join(MEDIA, DX, rel)) == 0 and os.path.exists(os.path.join(MEDIA, DX, rel2)))
    check("export: sources byte-identical", all(E.sha(pth) == h for pth, h in src_before.items()))
    st_ = req("GET", "/api/album-export")
    check("export status: copies counted", st_["copies"] >= 5, str(st_))
    # a deleted album leaves its copies on disk, a new album never takes them over (same id possible)
    tmp = req("POST", "/api/albums", {"name": PFX + "Kurz", "ids": [f3["id"]]})
    req("POST", "/api/album-export/run", {"albums": [tmp["id"]]})
    req("DELETE", f"/api/albums/{tmp['id']}")
    check("export: copies of a deleted album stay on disk", os.listdir(os.path.join(MEDIA, DX, PFX + "Kurz")) != [])
    nxt = req("POST", "/api/albums", {"name": PFX + "Kurz neu", "ids": [f3["id"]]})
    p = req("POST", "/api/album-export/preview", {"albums": [nxt["id"]]})
    check("export: a new album does not inherit the records of a deleted one", p["counts"]["new"] == 1
          and p["counts"]["deleted"] == 0 and p["counts"]["unchanged"] == 0, f"id {tmp['id']}->{nxt['id']} {p['counts']}")
    req("DELETE", f"/api/albums/{nxt['id']}")
    # subfolders per year
    req("PUT", "/api/album-export", {"sub": "year", "prefix": False})
    y = req("POST", "/api/albums", {"name": PFX + "Jahre", "ids": [f0["id"], f1["id"]]})
    p = req("POST", "/api/album-export/preview", {"albums": [y["id"]]})
    yrs = {(f.get("taken_at") or "")[:4] for f in (f0, f1)}
    check("export: subfolders per year", p["sample"] and all(s.split("/")[1] in yrs and not s.split("/")[-1][:3].isdigit()
                                                            for s in p["sample"]), str(p["sample"]))

    # export inside the Nextcloud source: excluded from the scan, occ only for its folder
    req("POST", "/api/occ/clear")
    cfg = req("PUT", "/api/album-export", {"path": f"/library/{E.U}/{NC_EXP}", "sub": "", "prefix": False})
    check("export in the Nextcloud source accepted", cfg["path"].endswith(NC_EXP), str(cfg))
    r = req("POST", "/api/album-export/run", {"albums": [u["id"]]})
    check("Nextcloud export: copies written", r["copied"] == 6, str(r)[:200])
    paths = req("GET", "/api/occ").get("paths") or []
    check("Nextcloud export: only the export folder queued for occ files:scan",
          paths and all(x.startswith(f"{E.U}/{NC_EXP}") for x in paths), str(paths)[:300])
    req("POST", "/api/jobs/list")
    wait_kind("list")
    sub = req("GET", f"/api/files?folder={q(E.U + '/' + NC_EXP)}&recursive=true")["items"]
    check("Nextcloud export: not scanned as part of the source", not sub, str(len(sub)))
    req("POST", "/api/occ/clear")
    req("PUT", "/api/prefs", {"dry_run": True})
    req("PUT", "/api/album-export", {"path": f"/media/{DX}", "sub": "", "prefix": True})
    time.sleep(0.3)


if __name__ == "__main__":
    main()
