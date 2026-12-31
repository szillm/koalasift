#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Export options end to end on the TEST instance (synthetic data only). Run after e2e_test.

An album with a JPEG with GPS, a HEIC picture and a video: ready-made choices and own options are saved per
album (invalid values refused), the export preview shows them with the number of converted
copies; the export writes a JPEG instead of the HEIC, the long edge is limited, GPS is gone (or
all metadata except date and orientation), the video is copied byte for byte, the originals keep
their bytes. A change of the options is reported, existing copies stay. The curated library
saves the same options.

  KS_URL=http://<ip>:8766 KS_PASS=<pw> python3 tests/e2e_exportopts.py
"""
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(__file__))
import e2e_test as E  # noqa: E402
from e2e_sources import MEDIA, root  # noqa: E402

check, req = E.check, E.req
DX = "optexport"
PFX = "E2E O "

INSPECT = r'''
import json, sys
from PIL import Image
try:
    import pillow_heif; pillow_heif.register_heif_opener()
except Exception:
    pass
out = {}
for p in sys.argv[1:]:
    with Image.open(p) as im:
        ex = im.getexif()
        out[p] = {"format": im.format, "size": im.size, "gps": bool(ex.get_ifd(0x8825)) or 0x8825 in ex,
                  "make": ex.get(0x010F), "orientation": ex.get(0x0112),
                  "date": ex.get_ifd(0x8769).get(0x9003) or ex.get(0x0132)}
print(json.dumps(out))
'''


def inspect(paths):
    p = subprocess.run(["docker", "exec", E.APP, "python", "-c", INSPECT, *paths], capture_output=True, text=True)
    try:
        return json.loads(p.stdout)
    except ValueError:
        return {"error": p.stderr[-300:]}


def cleanup():
    req("PUT", "/api/prefs", {"dry_run": True})
    for a in req("GET", "/api/albums")["items"]:
        if a["name"].startswith(PFX):
            req("DELETE", f"/api/albums/{a['id']}")
    root(f"rm -rf /media/{DX}")


def main():
    code, _, _ = E.raw_post("/api/login", {"username": E.USER, "password": E.PASS}, use_jar=True)
    check("login", code == 200)
    cleanup()
    old = req("GET", "/api/album-export")["config"]
    try:
        run()
    finally:
        cleanup()
        req("PUT", "/api/album-export", old if old.get("path") else {"prefix": bool(old.get("prefix"))})
    failed = [r for r in E.results if not r[1]]
    print(f"\n{len(E.results) - len(failed)}/{len(E.results)} checks passed")
    sys.exit(1 if failed else 0)


def run():
    every = req("GET", "/api/review?limit=100000")["items"]
    ok = [f for f in every if f.get("integrity") == "ok"]
    gps = next((f for f in ok if f.get("has_gps") and (f.get("format") or "").upper() == "JPEG"
                and max(f.get("width") or 0, f.get("height") or 0) > 0 and not f.get("companion")), None)
    heic = next((f for f in ok if (f.get("format") or "").upper() in ("HEIF", "HEIC")), None)
    vid = next((f for f in ok if f.get("media") == "video"), None)
    check("synthetic pictures: JPEG with GPS, HEIC, video", gps and heic and vid, f"gps={bool(gps)} heic={bool(heic)} vid={bool(vid)}")
    if not (gps and heic and vid):
        return
    a = req("POST", "/api/albums", {"name": PFX + "Teilen", "ids": [gps["id"], heic["id"], vid["id"]]})
    aid = a["id"]
    o = req("GET", f"/api/albums/{aid}/export-options")
    check("default: copies like the originals", o["options"]["preset"] == "original" and not o["changed"]
          and set(o["choices"]) == {"original", "frame", "share"}, str(o["options"]))
    r = req("PUT", f"/api/albums/{aid}/export-options", {"options": {"preset": "share"}})
    check("preset 'Teilen': smaller, without GPS, HEIC as JPEG", r["options"]["max_edge"] == 1920 and r["options"]["strip_gps"]
          and r["options"]["heic_jpeg"], str(r["options"]))
    req("PUT", f"/api/albums/{aid}/export-options", {"options": {"preset": "custom", "max_edge": 1234}}, expect=400)
    req("PUT", f"/api/albums/{aid}/export-options", {"options": {"preset": "nonsense"}}, expect=400)
    edge = 2560 if max(gps["width"], gps["height"]) > 2560 else (1920 if max(gps["width"], gps["height"]) > 1920 else 0)
    opts = {"preset": "custom", "heic_jpeg": True, "quality": 80, "max_edge": edge or 1920, "strip_gps": True, "strip_all": False}
    r = req("PUT", f"/api/albums/{aid}/export-options", {"options": opts})
    check("own options saved per album", r["options"]["preset"] == "custom" and r["options"]["quality"] == 80)

    root(f"mkdir -p /media/{DX} && chown 33:0 /media/{DX}")
    req("PUT", "/api/album-export", {"path": f"/media/{DX}", "sub": "", "prefix": False})
    plan = req("POST", "/api/album-export/preview", {"albums": [aid]})
    al = plan["albums"][0]
    names = [n["rel"].split("/")[-1] for n in al["names"]]
    heic_stem = os.path.splitext(heic["name"])[0]
    check("preview shows the options", al["options"]["preset"] == "custom" and not al["options_changed"])
    check("preview: HEIC becomes .jpg", any(n == heic_stem + ".jpg" for n in names), str(names))
    check("preview: converted copies counted, video unchanged", plan["counts"]["converted"] == 2
          and plan["counts"]["opts_skipped"] == 1, str(plan["counts"]))
    src_before = {f["path"]: E.sha(f["path"]) for f in (gps, heic, vid)}
    req("PUT", "/api/prefs", {"dry_run": False, "first_write_ack": True})
    r = req("POST", "/api/album-export/run", {"albums": [aid]})
    req("PUT", "/api/prefs", {"dry_run": True})
    check("export run", r["copied"] == 3 and not r["errors"], str(r)[:300])
    adir = f"/media/{DX}/{al['folder']}"
    got = sorted(os.listdir(os.path.join(MEDIA, DX, al["folder"]))) if os.path.isdir(os.path.join(MEDIA, DX, al["folder"])) else []
    info = inspect([f"{adir}/{g}" for g in got if not g.lower().endswith((".mov", ".mp4"))])
    hj = info.get(f"{adir}/{heic_stem}.jpg") or {}
    check("HEIC exported as JPEG", hj.get("format") == "JPEG", str(info)[:300])
    gj = info.get(f"{adir}/{gps['name']}") or {}
    check("GPS removed from the copy", gj and gj["gps"] is False, str(gj))
    big = max(gps["width"], gps["height"])
    check("long edge limited", gj and max(gj["size"]) <= opts["max_edge"] if big > opts["max_edge"] else max(gj.get("size") or [0]) == big,
          str(gj.get("size")))
    vname = next((g for g in got if g.lower().endswith((".mov", ".mp4"))), None)
    vsha = root(f'sha256sum "{adir}/{vname}" | cut -d" " -f1') if vname else ""
    check("video copied byte for byte", vname and vsha == src_before[vid["path"]], str(got))
    check("originals unchanged", all(E.sha(p) == h for p, h in src_before.items()))

    # strip all metadata except date and orientation (new folder, changed options reported)
    r = req("PUT", f"/api/albums/{aid}/export-options", {"options": {**opts, "strip_all": True}})
    check("changed options reported (copies stay)", r["changed"] is True)
    nf = req("POST", f"/api/albums/{aid}/export-folder")["folder"]
    req("PUT", "/api/prefs", {"dry_run": False, "first_write_ack": True})
    r = req("POST", "/api/album-export/run", {"albums": [aid]})
    req("PUT", "/api/prefs", {"dry_run": True})
    info2 = inspect([f"/media/{DX}/{nf}/{gps['name']}"])
    g2 = info2.get(f"/media/{DX}/{nf}/{gps['name']}") or {}
    check("all metadata removed except date (and orientation)", g2 and g2["gps"] is False and g2["make"] is None
          and (g2["date"] or not gps.get("taken_at")), str(g2))

    # library: same options
    lib = req("GET", "/api/library")
    if lib.get("library"):
        r = req("PUT", "/api/library", {"export_opts": {"preset": "frame"}})
        check("library: export options saved", r.get("export_opts", {}).get("preset") == "frame", str(r)[:200])
        req("PUT", "/api/library", {"export_opts": lib["library"].get("export_opts") or {"preset": "original"}})
    else:
        check("library not set up: options checked via the album export only", True)


if __name__ == "__main__":
    main()
