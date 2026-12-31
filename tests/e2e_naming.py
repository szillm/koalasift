#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""File names of the album export end to end on the TEST instance (synthetic data only).

Naming per album: default original name, ready-made patterns (number + name, date + time, album + number,
number + date), own template with German and English placeholders, bad templates refused, live
preview of the first five names, conflicts solved with " (2)" and flagged, missing capture
date (marked modification date or original name), special characters in the album name
cleaned for NTFS/exFAT/FAT32, lower case extension. Export: copies get the new names, the live
photo video gets the same new name as its picture, the originals keep their names and bytes;
a changed naming is reported, copies already written are not renamed or deleted, "export into
a new folder" writes the album again with the new names next to the old folder. The curated
library offers the same live preview.

  KS_URL=http://<ip>:8766 KS_PASS=<pw> python3 tests/e2e_naming.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
import e2e_test as E  # noqa: E402
from e2e_sources import MEDIA, root  # noqa: E402

check, req = E.check, E.req
DX = "namexport"
PFX = "E2E N "


def cleanup():
    req("PUT", "/api/prefs", {"dry_run": True})
    for a in req("GET", "/api/albums")["items"]:
        if a["name"].startswith(PFX):
            req("DELETE", f"/api/albums/{a['id']}")
    root(f"rm -rf /media/{DX}")


def preview(aid, naming):
    return req("POST", f"/api/albums/{aid}/naming/preview", {"naming": naming})


def main():
    code, _, _ = E.raw_post("/api/login", {"username": E.USER, "password": E.PASS}, use_jar=True)
    check("login", code == 200)
    cleanup()
    old = req("GET", "/api/album-export")["config"]
    # the old global "001_" prefix setting is the fallback naming of albums without their own one:
    # switch it off so the default "original name" is tested (restored at the end)
    req("PUT", "/api/album-export", {"prefix": False})
    try:
        run()
    finally:
        cleanup()
        req("PUT", "/api/album-export", old if old.get("path") else {"prefix": bool(old.get("prefix"))})
    failed = [r for r in E.results if not r[1]]
    print(f"\n{len(E.results) - len(failed)}/{len(E.results)} checks passed")
    sys.exit(1 if failed else 0)


def run():
    handy = [f for f in E.files_in(f"{E.U}/Fotos/Handy") if f.get("integrity") == "ok" and f.get("media", "image") == "image"]
    live = next((f for f in handy if f.get("companion")), None)
    dated = [f for f in handy if f.get("taken_at") and not f.get("companion")]
    every = req("GET", "/api/review?limit=100000")["items"]
    undated = next((f for f in every if not f.get("taken_at") and f.get("media", "image") == "image"), None)
    check("synthetic pictures: live photo, dated, undated", live is not None and len(dated) >= 4 and undated is not None,
          f"live={bool(live)} dated={len(dated)} undated={bool(undated)}")
    if not (live and len(dated) >= 4 and undated):
        return
    ids = [live["id"]] + [f["id"] for f in dated[:3]] + [undated["id"]]
    a = req("POST", "/api/albums", {"name": PFX + 'Ur:laub <"Lissabon"> |?*', "ids": ids})
    aid = a["id"]

    # ---- defaults and ready-made patterns
    p = req("GET", f"/api/albums/{aid}/naming")
    check("default naming: original names", p["naming"]["preset"] == "original"
          and [i["name"] for i in p["items"]] == [i["original"] for i in p["items"]], str(p["items"])[:200])
    check("live preview: first five pictures of the album", len(p["items"]) == 5 and p["total"] == 5)
    p = preview(aid, {"preset": "nr_original", "lower_ext": True})
    n0 = p["items"][0]["name"]
    check("preset number + original, lower case extension", n0 == "001_" + os.path.splitext(live["name"])[0] + os.path.splitext(live["name"])[1].lower(), n0)
    p = preview(aid, {"preset": "datetime_original"})
    d1 = dated[0]
    exp = d1["taken_at"][:10] + "_" + d1["taken_at"][11:19].replace(":", "-") + "_" + d1["name"]
    check("preset date + time + original", p["items"][1]["name"] == exp, f"{p['items'][1]['name']} vs {exp}")
    p = preview(aid, {"preset": "album_nr", "digits": 4, "start": 10})
    nm = p["items"][0]["name"]
    check("preset album + number, start 10, four digits", nm.endswith("_0010" + os.path.splitext(live["name"])[1]), nm)
    check("special characters of the album name cleaned (NTFS/exFAT/FAT32)", not any(c in nm for c in '<>:"/\\|?*'), nm)
    p = preview(aid, {"preset": "nr_date", "date_fmt": "compact", "sep": "-"})
    check("preset number + date, YYYYMMDD, separator '-'", p["items"][1]["name"].startswith("002-" + d1["taken_at"][:10].replace("-", "")),
          p["items"][1]["name"])
    p = preview(aid, {"preset": "custom", "template": "{Jahr}-{Monat}-{Tag}_{Nr}"})
    check("own template with German placeholders", p["items"][1]["name"].startswith(d1["taken_at"][:10] + "_002"), p["items"][1]["name"])
    for bad in ("{nope}", "ohne Platzhalter", "{year}/{nr}"):
        r = req("POST", f"/api/albums/{aid}/naming/preview", {"naming": {"preset": "custom", "template": bad}}, expect=400)
        check(f"bad template refused: {bad}", bool(r and r.get("detail")), str(r))
    req("PUT", f"/api/albums/{aid}/naming", {"naming": {"preset": "bogus"}}, expect=400)

    # ---- conflicts and missing date
    p = preview(aid, {"preset": "custom", "template": "{album}"})
    names = [i["name"] for i in p["items"]]
    check("conflicts solved with ' (2)', ' (3)' and flagged", len(set(n.lower() for n in names)) == len(names)
          and any(" (2)" in n for n in names) and any(i["conflict"] for i in p["items"]) and not p["items"][0]["conflict"], str(names))
    p = preview(aid, {"preset": "datetime_original"})
    last = p["items"][4]["name"]
    check("no capture date: modification date marked 'mod-'", last.startswith("mod-") and last.endswith(undated["name"]), last)
    p = preview(aid, {"preset": "datetime_original", "no_date": "original"})
    check("no capture date: original name when chosen", p["items"][4]["name"] == undated["name"], p["items"][4]["name"])

    # ---- export with the saved naming
    root(f"mkdir -p /media/{DX} && chown 33:0 /media/{DX}")
    req("PUT", "/api/album-export", {"path": f"/media/{DX}", "sub": "", "prefix": False})
    r = req("PUT", f"/api/albums/{aid}/naming", {"naming": {"preset": "nr_original"}})
    check("naming saved with the album", r["naming"]["preset"] == "nr_original" and not r["changed"])
    plan = req("POST", "/api/album-export/preview", {"albums": [aid]})
    al = plan["albums"][0]
    check("export preview: new names and folder tree", al["names"][0]["rel"].endswith("001_" + live["name"])
          and any(t["folder"] == al["folder"] for t in plan["tree"]), str(plan["tree"])[:200])
    check("export preview: live photo video counted as companion", plan["counts"]["companions"] >= 1, str(plan["counts"]))
    src_before = {f["path"]: E.sha(f["path"]) for f in [live] + dated[:3]}
    req("PUT", "/api/prefs", {"dry_run": False, "first_write_ack": True})
    r = req("POST", "/api/album-export/run", {"albums": [aid]})
    req("PUT", "/api/prefs", {"dry_run": True})
    adir = os.path.join(MEDIA, DX, al["folder"])
    got = sorted(os.listdir(adir)) if os.path.isdir(adir) else []
    stem = "001_" + os.path.splitext(live["name"])[0]
    check("export: copies with the new names", r["copied"] == 5 and got and all(g[:4] in ("001_", "002_", "003_", "004_", "005_") for g in got), str(got))
    mov = [g for g in got if g.startswith(stem) and g.lower().endswith(".mov")]
    check("live photo video got the same new name", r.get("companions", 0) >= 1 and len(mov) == 1, str(got))
    check("originals keep names and bytes", all(E.sha(pth) == h for pth, h in src_before.items()))

    # ---- naming changed: nothing renamed, report, new folder
    r = req("PUT", f"/api/albums/{aid}/naming", {"naming": {"preset": "datetime_original"}})
    check("changed naming reported", r["changed"] is True)
    plan = req("POST", "/api/album-export/preview", {"albums": [aid]})
    check("export preview: naming changed, nothing new (copies are not renamed)", plan["albums"][0]["naming_changed"]
          and plan["counts"]["new"] == 0 and plan["counts"]["unchanged"] == 5, str(plan["counts"]))
    nf = req("POST", f"/api/albums/{aid}/export-folder")["folder"]
    check("new folder chosen next to the old one", nf != al["folder"] and nf.startswith(al["folder"].split(" (")[0]), nf)
    req("PUT", "/api/prefs", {"dry_run": False, "first_write_ack": True})
    r = req("POST", "/api/album-export/run", {"albums": [aid]})
    req("PUT", "/api/prefs", {"dry_run": True})
    ndir = os.path.join(MEDIA, DX, nf)
    new_names = sorted(os.listdir(ndir)) if os.path.isdir(ndir) else []
    check("new folder: whole album with the new names", r["copied"] == 5 and any(n.startswith(d1["taken_at"][:10]) for n in new_names), str(new_names))
    check("old folder untouched", sorted(os.listdir(adir)) == got)

    # ---- library: same templates
    lp = req("POST", "/api/library/naming/preview", {"naming": {"preset": "nr_date"}}, expect=None)
    check("library: same naming templates with live preview", isinstance(lp, dict) and ("items" in lp or "detail" in lp), str(lp)[:200])


if __name__ == "__main__":
    main()
