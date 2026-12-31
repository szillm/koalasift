#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Curated library ("Auswahl-Bibliothek") end to end on the TEST instance.

An archive source (mode "Preserve archive") on the simulated drive area gets healthy photos
(one with a .xmp sidecar), a video, an exact copy, a picture marked "Skip" and a broken picture
marked "Keep" (so it is copied and later replaced). The library goes to /media/bibliothek.
Checks: target validation (inside the archive / outside the allowed areas / bad placeholder
refused), selection and reasons, preview (count, size, free space, structure, clean names),
dry run writes nothing, real sync = verified copies with the original time stamps, sidecar and
video copied, second sync copies nothing (incremental, also for the same picture from another
source), deleted copies are respected and can be restored from a list, changed copies are not
overwritten, a replaced original updates the unchanged copy (old copy in the library's cleanup
folder, journal), the archives stay byte-identical. Then a library inside the Nextcloud source:
excluded from the scan and only its folder queued for occ files:scan.

  KS_URL=http://<ip>:8766 KS_PASS=<pw> python3 tests/e2e_library.py [--keep | --cleanup]
"""
import hashlib
import os
import re
import shutil
import sys
import time

sys.path.insert(0, os.path.dirname(__file__))
import e2e_test as E  # noqa: E402
from e2e_sources import MEDIA, q, root, wait_kind  # noqa: E402

check, req = E.check, E.req
ARCH, ARCH2 = "Archiv Bibliothek", "Archiv Zweit"
DA, DB, DL = "libarch", "libarch2", "bibliothek"
NC_LIB = "Bibliothek Test"


def sha(p):
    with open(p, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def tree(d):
    out = {}
    base = os.path.join(MEDIA, d)
    for dp, _, fn in os.walk(base):
        for f in fn:
            out[os.path.relpath(os.path.join(dp, f), base)] = sha(os.path.join(dp, f))
    return out


def by_name(n):
    return next((s for s in req("GET", "/api/sources")["items"] if s["name"] == n), None)


def cleanup():
    req("DELETE", "/api/library")
    for n in (ARCH, ARCH2):
        s = by_name(n)
        if s:
            req("DELETE", f"/api/sources/{s['id']}")
    root(f"rm -rf /media/{DA} /media/{DB} /media/{DL} '/library/{E.U}/{NC_LIB}'")
    req("POST", "/api/folders/rule", {"path": f"{E.U}/{NC_LIB}", "mode": None})
    for d in (DA, DB, DL):
        shutil.rmtree(os.path.join(MEDIA, d), ignore_errors=True)


def main():
    code, _, _ = E.raw_post("/api/login", {"username": E.USER, "password": E.PASS}, use_jar=True)
    check("login", code == 200)
    if "--cleanup" in sys.argv:
        cleanup()
        check("library and archive removed again", req("GET", "/api/library")["library"] is None and by_name(ARCH) is None)
    else:
        cleanup()
        try:
            run()
        finally:
            req("PUT", "/api/prefs", {"dry_run": True})
            if "--keep" not in sys.argv:
                cleanup()
    failed = [r for r in E.results if not r[1]]
    print(f"\n{len(E.results) - len(failed)}/{len(E.results)} checks passed")
    sys.exit(1 if failed else 0)


def run():
    fotos = [f for f in E.files_in(f"{E.U}/Fotos/Handy") if f.get("integrity") == "ok"][:5]
    vid = next(f for f in E.files_in(f"{E.U}/Fotos/Videos") if f.get("integrity") == "ok"
               and not re.search(r"screen|bildschirm", f["name"], re.I))   # no screen-recording suggestion
    b = next(x for x in req("GET", "/api/broken?kind=with")["items"] if x["best"])
    uid, gid = os.getuid(), os.getgid()
    cmds = [f"mkdir -p /media/{DA}/DCIM /media/{DA}/Defekt /media/{DA}/Kopie /media/{DB} /media/{DL}"]
    cmds += [f'cp -p "/library/{f["path"]}" "/media/{DA}/DCIM/"' for f in fotos]
    cmds += [f'cp -p "/library/{fotos[0]["path"]}" "/media/{DA}/Kopie/"']                      # exact copy
    cmds += [f'cp -p "/library/{vid["path"]}" "/media/{DA}/DCIM/"']
    cmds += [f'cp -p "/library/{b["path"]}" "/media/{DA}/Defekt/{b["name"]}"']
    cmds += [f'cp -p "/library/{fotos[1]["path"]}" "/media/{DB}/"']                            # same picture, 2nd archive
    stem = os.path.splitext(fotos[0]["name"])[0]
    cmds += [f"printf '<x:xmpmeta/>' > '/media/{DA}/DCIM/{stem}.xmp'"]
    cmds += [f"chown -R {uid}:{gid} /media/{DA} /media/{DB}", f"chown 33:0 /media/{DL}"]   # target: written by the app
    root(" && ".join(cmds))
    before = tree(DA)

    a = req("POST", "/api/sources", {"name": ARCH, "kind": "folder", "path": f"/media/{DA}", "role": "backup",
                                     "writable": True, "mode": "preserve"})
    req("POST", "/api/jobs/list")
    wait_kind("list")
    req("POST", "/api/scan/start")
    j = wait_kind("scan")
    check("archive scanned", j["status"] == "done", j.get("message"))
    fa = req("GET", f"/api/files?folder={q(a['prefix'])}&recursive=true")["items"]
    byname = {f["path"].split("/", 1)[1]: f for f in fa}
    skip = byname.get(f"DCIM/{fotos[4]['name']}")
    bad = byname.get(f"Defekt/{b['name']}")
    check("archive files indexed", len(fa) == 8 and skip and bad, str(sorted(byname)))
    req("POST", "/api/bins/put", {"ids": [skip["id"]], "bin": "remove"})
    req("POST", "/api/bins/put", {"ids": [bad["id"]], "bin": "keep"})

    # ---- target validation
    r = req("PUT", "/api/library", {"path": f"/media/{DA}/Auswahl"}, expect=400)
    check("library inside the archive refused", "Archiv" in r["detail"], r["detail"])
    r = req("PUT", "/api/library", {"path": "/etc/koala"}, expect=400)
    check("library outside the allowed areas refused", "freigegebenen" in r["detail"], r["detail"])
    r = req("PUT", "/api/library", {"path": f"/media/{DL}", "template": "{year}/{bogus}"}, expect=400)
    check("unknown placeholder refused", "bogus" in r["detail"], r["detail"])
    lib = req("PUT", "/api/library", {"path": f"/media/{DL}", "name": "Beste Bilder", "template": "{year}/{date} {event}"})
    check("library target saved", lib["path"] == f"/media/{DL}" and lib["template"] == "{year}/{date} {event}", str(lib))

    # ---- selection
    sel = req("GET", "/api/library/selection?limit=1000")
    dec = {i["id"]: (i["decision"], i["reason"]) for i in sel["items"]}
    check("selection: only the archive source", set(dec) == {f["id"] for f in fa}, f"{len(dec)} vs {len(fa)}")
    check("selection: 'Skip' mark respected", dec.get(skip["id"], ("",))[0] == "skip" and dec[skip["id"]][1] == "skip_marked", str(dec.get(skip["id"])))
    check("selection: broken picture marked 'Keep' is included", dec.get(bad["id"], ("",))[0] == "include", str(dec.get(bad["id"])))
    copies = [i for i in sel["items"] if i["sha256"] == byname[f"DCIM/{fotos[0]['name']}"]["sha256"]]
    check("selection: exact copy included once", sorted(c["decision"] for c in copies) == ["include", "skip"], str([(c["path"], c["decision"]) for c in copies]))
    n_inc = sel["counts"]["include"]
    check("selection: counts add up", n_inc + sel["counts"]["skip"] == len(fa) and n_inc == 6, str(sel["counts"]))

    # ---- preview and dry run
    p = req("POST", "/api/library/plan", {})
    check("preview: new copies = included pictures", p["counts"]["new"] == n_inc, str(p["counts"]))
    check("preview: size and free space", p["bytes"] > 0 and p["free"] and p["free"] > p["bytes"] and p["enough_space"])
    check("preview: video and sidecar counted", p["counts"]["videos"] == 1 and p["counts"]["companions"] == 1, str(p["counts"]))
    check("preview: structure with year folders, no ' · '", p["sample"] and all(s[:4].isdigit() or s.startswith("Ohne") for s in p["sample"])
          and not any("·" in s for s in p["sample"]), str(p["sample"][:5]))
    req("PUT", "/api/prefs", {"dry_run": True})
    r = req("POST", "/api/library/sync", {})
    check("dry run: plan only", r["dry_run"] and r["plan"]["counts"]["new"] == n_inc)
    check("dry run: nothing written", not os.listdir(os.path.join(MEDIA, DL)), str(os.listdir(os.path.join(MEDIA, DL))))

    # ---- real sync
    req("PUT", "/api/prefs", {"dry_run": False, "first_write_ack": True})
    r = req("POST", "/api/library/sync", {})
    check("sync: copies written", not r["dry_run"] and r["copied"] == n_inc and not r["errors"], str(r)[:300])
    lt = tree(DL)
    src_sha = {f["sha256"] for f in fa if dec[f["id"]][0] == "include"}
    check("sync: every copy verified (same checksums as the originals)", src_sha <= set(lt.values()), f"{len(lt)} files")
    check("sync: nothing from the skipped pictures", skip["sha256"] not in lt.values())
    xmp = [k for k in lt if k.endswith(".xmp")]
    check("sync: sidecar copied next to its picture", len(xmp) == 1 and os.path.splitext(xmp[0])[0] + ".jpg" in lt
          or any(os.path.splitext(xmp[0])[0] == os.path.splitext(k)[0] for k in lt if not k.endswith(".xmp")), str(xmp))
    check("sync: video copied", any(k.lower().endswith(".mp4") for k in lt))
    vcopy = next(k for k, v in lt.items() if v == byname[f"DCIM/{vid['name']}"]["sha256"])
    st_src = os.stat(os.path.join(MEDIA, DA, "DCIM", vid["name"]))
    st_dst = os.stat(os.path.join(MEDIA, DL, vcopy))
    check("sync: original modification time kept", abs(st_src.st_mtime - st_dst.st_mtime) < 1)
    check("sync: real copies, no links", st_dst.st_nlink == 1 and not os.path.islink(os.path.join(MEDIA, DL, vcopy)))
    check("sync: no temp files left", not any(".koalasift-tmp" in k for k in lt))
    acts = req("GET", "/api/actions?limit=10")["items"]
    check("journal: sync in the action log", any(x["kind"] == "library_sync" for x in acts))

    # ---- incremental
    r = req("POST", "/api/library/sync", {})
    check("second sync copies nothing", r["copied"] == 0 and r["updated"] == 0, str(r)[:200])
    b2 = req("POST", "/api/sources", {"name": ARCH2, "kind": "folder", "path": f"/media/{DB}", "role": "backup",
                                      "writable": False, "mode": "preserve"})
    req("POST", "/api/jobs/list")
    wait_kind("list")
    req("POST", "/api/scan/start")
    wait_kind("scan")
    p = req("POST", "/api/library/plan", {})
    check("another archive with a picture already in the library: nothing new", p["counts"]["new"] == 0, str(p["counts"]))

    # ---- the user deletes / changes copies in the library
    some = sorted(k for k in lt if k.endswith(".jpg"))
    gone, changed = some[0], some[1]
    root(f"rm '/media/{DL}/{gone}' && printf edited >> '/media/{DL}/{changed}'")      # the user deletes / edits copies
    p = req("POST", "/api/library/plan", {})
    check("deleted copy recognised, not copied again", p["counts"]["deleted"] == 1 and p["counts"]["new"] == 0, str(p["counts"]))
    check("changed copy recognised, not overwritten", p["counts"]["modified"] == 1, str(p["counts"]))
    r = req("POST", "/api/library/sync", {})
    check("sync leaves the deleted copy away", not os.path.exists(os.path.join(MEDIA, DL, gone)) and r["copied"] == 0)
    check("sync leaves the changed copy as it is", open(os.path.join(MEDIA, DL, changed), "rb").read().endswith(b"edited"))
    miss = req("GET", "/api/library/missing")["items"]
    check("restore missing: list first", len(miss) == 1 and miss[0]["rel"] == gone and miss[0]["available"], str(miss)[:300])
    r = req("POST", "/api/library/restore", {"ids": [miss[0]["id"]]})
    check("restore missing: copy back", r["restored"] == 1 and os.path.exists(os.path.join(MEDIA, DL, gone)), str(r)[:200])

    # ---- original replaced (broken -> intact): unchanged library copy is updated
    bad_copy = next(k for k, v in tree(DL).items() if v == bad["sha256"])
    cands = req("GET", f"/api/broken/{bad['id']}/candidates")["candidates"]
    healthy = next((c for c in cands if c["path"].startswith(E.U + "/")), None)
    check("replacement for the broken original found", healthy is not None)
    if healthy:
        req("POST", "/api/actions/replace", {"broken_id": bad["id"], "candidate_id": healthy["id"], "confirm_unsure": True})
        p = req("POST", "/api/library/plan", {})
        check("replaced original: update planned", p["counts"]["updates"] == 1, str(p["counts"]))
        r = req("POST", "/api/library/sync", {})
        now = tree(DL)
        check("replaced original: library copy now intact", now.get(bad_copy) == healthy["sha256"], f"{now.get(bad_copy)} {healthy['sha256']}")
        old = [k for k, v in now.items() if v == bad["sha256"]]
        check("replaced original: old copy in the library's cleanup folder", old and old[0].startswith("_KoalaSift-Cleanup/"), str(old))
        acts = req("GET", "/api/actions?limit=10")["items"]
        check("replaced original: journal entry", any(x["kind"] == "library_update" for x in acts))
        # undo the replace in the archive (restores the archive's original bytes)
        rep = next(x for x in acts if x["kind"] == "replace" and x["status"] == "done")
        req("POST", f"/api/actions/{rep['id']}/undo")

    check("archive unchanged (same files and checksums)", tree(DA) == before, str(set(tree(DA).items()) ^ set(before.items()))[:300])
    check("no cleanup folder or id file in the archive", not any(n.startswith(("_", ".koalasift")) for n in os.listdir(os.path.join(MEDIA, DA))))

    # ---- main person flag
    persons = req("GET", "/api/persons?show=named")["items"]
    if persons:
        r = req("PUT", f"/api/persons/{persons[0]['id']}", {"main": True})
        check("main person can be marked", r.get("main") is True, str(r)[:200])
        req("PUT", f"/api/persons/{persons[0]['id']}", {"main": False})

    # ---- library inside the Nextcloud source: excluded from the scan, occ only for its folder
    req("POST", "/api/occ/clear")
    req("DELETE", "/api/library")
    lib = req("PUT", "/api/library", {"path": f"/library/{E.U}/{NC_LIB}", "name": "NC"})
    check("library in the Nextcloud source accepted", lib["path"].endswith(NC_LIB))
    r = req("POST", "/api/library/sync", {})
    check("Nextcloud library: copies written", r["copied"] >= 1, str(r)[:200])
    occ = req("GET", "/api/occ")
    paths = occ.get("paths") or []
    check("Nextcloud library: only the library folder queued for occ files:scan",
          paths and all(p.startswith(f"{E.U}/{NC_LIB}") for p in paths), str(paths)[:300])
    req("POST", "/api/jobs/list")
    wait_kind("list")
    sub = req("GET", f"/api/files?folder={q(E.U + '/' + NC_LIB)}&recursive=true")["items"]
    check("Nextcloud library: not scanned as part of the source", not sub, str(len(sub)))
    req("POST", "/api/occ/clear")
    req("POST", "/api/bins/put", {"ids": [skip["id"], bad["id"]], "bin": None})
    time.sleep(0.5)


if __name__ == "__main__":
    main()
