#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Source mode "Preserve archive": nothing in such a source is moved, removed or deleted.

Two archive sources on the simulated drive area (/media of the test instance): a writable one
and a read-only one (write permission off, like an external drive that must stay untouched).
Checks: no id file and no cleanup folder created, removing / basket / duplicates / folder
structure / purge refused (decisions kept as "Skip"), replacing a broken picture by a verified
intact copy works and is undoable (original bytes kept in the data folder), the read-only
archive refuses even that, file count and checksums of both archives unchanged in the end.
Against the TEST instance only.

  KS_URL=http://<ip>:8766 KS_PASS=<pw> python3 tests/e2e_preserve.py [--keep | --cleanup]
  --keep: leave both archives in place (for tests/ui/ui_preserve.py), --cleanup: only remove them.
"""
import hashlib
import json
import os
import shutil
import sys
import time

sys.path.insert(0, os.path.dirname(__file__))
import e2e_test as E  # noqa: E402
from e2e_sources import MEDIA, q, root, wait_kind  # noqa: E402

check, req = E.check, E.req
ARCH, RO, ROM = "Archiv Test", "Archiv RO", "Archiv RO-Mount"
DIR_A, DIR_R = "arch1", "arch-ro"
# real read-only mount (tests/compose.test-ro.yaml): host folder, seen as /media/ro-disk read-only
RO_DISK = os.path.join(os.path.dirname(__file__), "..", "data", "testro")


def sources():
    return req("GET", "/api/sources")["items"]


def by_name(n):
    return next((s for s in sources() if s["name"] == n), None)


def tree_state(d):
    """{relative path: sha256} of everything below a test folder (host side)."""
    out = {}
    base = os.path.join(MEDIA, d)
    for dp, _, fn in os.walk(base):
        for f in fn:
            p = os.path.join(dp, f)
            with open(p, "rb") as fh:
                out[os.path.relpath(p, base)] = hashlib.sha256(fh.read()).hexdigest()
    return out


def cleanup():
    for n in (ARCH, RO, ROM):
        s = by_name(n)
        if s:
            req("DELETE", f"/api/sources/{s['id']}")
    root(f"rm -rf /media/{DIR_A} /media/{DIR_R}")
    for d in (DIR_A, DIR_R):
        shutil.rmtree(os.path.join(MEDIA, d), ignore_errors=True)
    if os.path.isdir(RO_DISK):
        for n in os.listdir(RO_DISK):
            p = os.path.join(RO_DISK, n)
            shutil.rmtree(p) if os.path.isdir(p) else os.unlink(p)


def host_tree(base):
    out = {}
    for dp, _, fn in os.walk(base):
        for f in fn:
            p = os.path.join(dp, f)
            with open(p, "rb") as fh:
                out[os.path.relpath(p, base)] = hashlib.sha256(fh.read()).hexdigest()
    return out


def ro_mount(before_r):
    """Archive on a real read-only mount: even with write permission set in KoalaSift, the
    file system refuses every write; KoalaSift reports it and leaves the drive unchanged."""
    if not os.path.isdir(RO_DISK) or " /media/ro-disk " not in root("cat /proc/mounts"):
        print("SKIP read-only mount: tests/compose.test-ro.yaml not enabled for the test instance")
        return
    check("read-only mount: mounted read-only in the container", "ro" in
          root("grep ' /media/ro-disk ' /proc/mounts").split()[3].split(","))
    src = os.path.join(MEDIA, DIR_R)
    for rel in before_r:
        os.makedirs(os.path.dirname(os.path.join(RO_DISK, rel)), exist_ok=True)
        shutil.copy2(os.path.join(src, rel), os.path.join(RO_DISK, rel))
    before = host_tree(RO_DISK)
    m = req("POST", "/api/sources", {"name": ROM, "kind": "folder", "path": "/media/ro-disk", "role": "backup",
                                     "writable": True, "mode": "preserve"})
    check("read-only mount: archive source added", m["mode"] == "preserve", str(m)[:200])
    req("POST", "/api/jobs/list")
    wait_kind("list")
    req("POST", "/api/scan/start")
    wait_kind("scan")
    fm = req("GET", f"/api/files?folder={q(m['prefix'])}&recursive=true")["items"]
    check("read-only mount: files indexed", len(fm) == len(before), f"{len(fm)} / {len(before)}")
    r = req("POST", "/api/actions/remove", {"ids": [f["id"] for f in fm], "reason": "@manual", "source": "manual"})
    check("read-only mount: remove refused", not r["done"] and r["preserved"] == len(fm), str(r)[:300])
    bad = next((f for f in fm if f["integrity"] != "ok"), None)
    cands = req("GET", f"/api/broken/{bad['id']}/candidates")["candidates"] if bad else []
    healthy = next((c for c in cands if c["path"].startswith(E.U + "/")), None)
    if healthy:
        code, _, body = E.raw_post("/api/actions/replace", {"broken_id": bad["id"], "candidate_id": healthy["id"],
                                                             "confirm_unsure": True}, use_jar=True)
        check("read-only mount: replace fails cleanly (file system read-only)", code == 400, f"{code} {str(body)[:200]}")
        it = next((i for i in req("GET", "/api/broken?kind=all")["items"] if i["id"] == bad["id"]), {})
        check("read-only mount: replace button greyed out with the reason", "schreibgeschützt" in (it.get("replace_block") or ""),
              str(it.get("replace_block")))
    else:
        check("read-only mount: broken picture with intact copy found", False, str(fm)[:200])
    check("read-only mount: no temp file, no id file, same files and checksums", host_tree(RO_DISK) == before,
          str(set(host_tree(RO_DISK)) ^ set(before)))
    req("POST", "/api/bins/put", {"ids": [f["id"] for f in fm], "bin": None})
    req("DELETE", f"/api/sources/{m['id']}")


def main():
    code, _, _ = E.raw_post("/api/login", {"username": E.USER, "password": E.PASS}, use_jar=True)
    check("login", code == 200)
    if "--cleanup" in sys.argv:
        cleanup()
        check("archive sources removed again", by_name(ARCH) is None and by_name(RO) is None)
    else:
        cleanup()
        req("PUT", "/api/prefs", {"dry_run": False, "first_write_ack": True})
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
    # ---- two archive folders: copies of healthy photos (duplicates of the library) and a
    # copy of a broken picture whose intact copy exists in the Nextcloud test library
    fotos = [f for f in E.files_in(f"{E.U}/Fotos/Handy") if f.get("integrity") == "ok"][:4]
    broken = [b for b in req("GET", "/api/broken?kind=with")["items"] if b["best"]]
    b = broken[0]
    uid, gid = os.getuid(), os.getgid()
    cmds = [f"mkdir -p /media/{DIR_A}/DCIM /media/{DIR_A}/Defekt /media/{DIR_R}/DCIM"]
    cmds += [f'cp -p "/library/{f["path"]}" "/media/{DIR_A}/DCIM/"' for f in fotos[:3]]
    cmds += [f'cp -p "/library/{b["path"]}" "/media/{DIR_A}/Defekt/{b["name"]}"']
    cmds += [f'cp -p "/library/{f["path"]}" "/media/{DIR_R}/DCIM/"' for f in fotos[2:4]]
    cmds += [f'cp -p "/library/{b["path"]}" "/media/{DIR_R}/DCIM/{b["name"]}"']
    cmds += [f"chown -R {uid}:{gid} /media/{DIR_A} /media/{DIR_R}", f"chmod -R u+rwX,go+rX /media/{DIR_A} /media/{DIR_R}"]
    root(" && ".join(cmds))
    before_a, before_r = tree_state(DIR_A), tree_state(DIR_R)
    check("archive folders prepared", len(before_a) == 4 and len(before_r) == 3, f"{len(before_a)} / {len(before_r)}")

    r = req("POST", "/api/sources", {"name": "X", "kind": "folder", "path": f"/media/{DIR_A}", "mode": "keep-all"}, expect=400)
    check("unknown mode refused", "Modus" in r["detail"] or "mode" in r["detail"].lower(), r["detail"])
    a = req("POST", "/api/sources", {"name": ARCH, "kind": "folder", "path": f"/media/{DIR_A}", "role": "backup",
                                     "writable": True, "mode": "preserve"})
    ro = req("POST", "/api/sources", {"name": RO, "kind": "folder", "path": f"/media/{DIR_R}", "role": "backup",
                                      "writable": False, "mode": "preserve"})
    check("archive sources added with mode preserve", a["mode"] == "preserve" and ro["mode"] == "preserve", f"{a} {ro}")
    check("no id file in an archive (nothing is created there)", not os.path.exists(os.path.join(MEDIA, DIR_A, ".koalasift-id")))
    plain = req("GET", "/api/sources")["items"][0]
    check("existing source stays on 'Clean up'", plain["mode"] == "cleanup", plain["mode"])
    me = req("GET", "/api/me")
    check("/api/me reports the mode per source", {x["name"]: x.get("mode") for x in me["libraries"]}.get(ARCH) == "preserve")
    PA, PR = a["prefix"], ro["prefix"]

    req("POST", "/api/jobs/list")
    wait_kind("list")
    req("POST", "/api/scan/start")
    j = wait_kind("scan")
    check("scan with the archive sources done", j["status"] == "done", j.get("message"))
    fa = req("GET", f"/api/files?folder={q(PA)}&recursive=true")["items"]
    fr = req("GET", f"/api/files?folder={q(PR)}&recursive=true")["items"]
    check("archive files in the index", len(fa) == 4 and len(fr) == 3, f"{len(fa)} / {len(fr)}")
    good_a = [f for f in fa if "/DCIM/" in f["path"]]
    bad_a = next(f for f in fa if "/Defekt/" in f["path"])
    bad_r = next(f for f in fr if f["name"] == b["name"])

    # ---- removing is refused, the decision is kept as "Skip"
    r = req("POST", "/api/actions/remove", {"ids": [good_a[0]["id"]], "reason": "@manual", "source": "manual"})
    check("remove in an archive: nothing moved", not r["done"] and r["preserved"] == 1, str(r)[:300])
    check("remove in an archive: clear reason", r["errors"] and r["errors"][0].get("preserved")
          and "Archiv bewahren" in r["errors"][0]["error"], str(r["errors"])[:300])
    bins = req("GET", "/api/bins")
    check("remove in an archive: picture marked as 'Skip' (remove column)", any(x["id"] == good_a[0]["id"] for x in bins["remove"]))
    nc = [f for f in E.files_in(f"{E.U}/Fotos/Handy") if f.get("integrity") == "ok"][5]
    req("POST", "/api/bins/put", {"ids": [good_a[1]["id"], nc["id"]], "bin": "remove"})
    r = req("POST", "/api/bins/apply", {"ids": [good_a[0]["id"], good_a[1]["id"], nc["id"]]})
    check("basket: only the clean-up source file is moved", [d["src"] for d in r["done"]] == [nc["path"]] and r["preserved"] == 2,
          str(r)[:300])
    bins = req("GET", "/api/bins")
    check("basket: archive pictures stay in the remove column as 'Skip'",
          {good_a[0]["id"], good_a[1]["id"]} <= {x["id"] for x in bins["remove"]})
    req("POST", f"/api/batches/{r['batch_id']}/undo")
    check("basket: the moved clean-up file is back", E.stat(nc["path"]) != "")

    groups = req("GET", "/api/dupes?mode=exact&limit=500")["groups"]
    g = next((g for g in groups if any(i["id"] == good_a[2]["id"] for i in g["items"])), None)
    check("duplicates across library and archive found", g is not None)
    if g:
        ids = [i["id"] for i in g["items"]]
        r = req("POST", "/api/dupes/apply", {"groups": [{"key": g["key"], "ids": ids, "remove": [good_a[2]["id"]]}]})
        check("duplicates: archive copy not removed", not r["done"] and r["preserved"] == 1, str(r)[:300])

    # bulk rule "keep in the library, remove in the archive": archive copies only marked "Skip"
    rule = {"threshold": 0, "mode": "exact", "keep_folder": f"{E.U}/Fotos", "remove_folder": f"{PA}/DCIM"}
    pv = req("POST", "/api/dupes/rule/preview", rule)
    check("bulk rule preview: archive copies not in the remove list, counted as skipped",
          not pv["remove"] and len(pv["preserved"]) >= 1 and "Archiv bewahren" in pv["preserved_note"], str(pv)[:300])
    r = req("POST", "/api/dupes/rule/apply", rule)
    check("bulk rule apply: nothing moved, archive copies reported", not r["done"] and r["preserved"] == len(pv["preserved"]),
          str(r)[:300])

    r = req("POST", "/api/structure/preview", {"source": PA, "base": "", "template": "{year}/{date} {event}"}, expect=400)
    check("folder structure refused for an archive", "Archiv bewahren" in r["detail"], r["detail"])
    r = req("POST", "/api/cleanup/purge", {"paths": [f"{PA}/_KoalaSift-Cleanup/{E.TODAY}"], "confirm": "LÖSCHEN"}, expect=400)
    check("purge in an archive refused", r and r.get("detail"), str(r)[:200])
    check("no cleanup folder created in the archive", not any(n.startswith("_") for n in os.listdir(os.path.join(MEDIA, DIR_A))),
          str(os.listdir(os.path.join(MEDIA, DIR_A))))

    # ---- replacing a broken picture by a verified copy: allowed, undoable
    cands = req("GET", f"/api/broken/{bad_a['id']}/candidates")["candidates"]
    healthy = next((c for c in cands if c["path"].startswith(E.U + "/")), None)
    check("archive: broken copy has an intact replacement", healthy is not None, str([c["path"] for c in cands])[:300])
    if healthy:
        legacy0 = root("find /data/replaced -type f 2>/dev/null | sort")
        r = req("POST", "/api/actions/replace", {"broken_id": bad_a["id"], "candidate_id": healthy["id"], "confirm_unsure": True})
        now = tree_state(DIR_A)
        rel = f"Defekt/{b['name']}"
        check("replace in an archive: intact content at the original place", now.get(rel) == healthy["sha256"], str(r)[:200])
        kept_dir = os.path.join(MEDIA, DIR_A, ".koalasift", "replaced")
        kept_files = [os.path.join(dp, f) for dp, _, fs in os.walk(kept_dir) for f in fs]
        check("replace in an archive: original kept on the source in .koalasift/replaced",
              len(kept_files) == 1 and kept_files[0].endswith("/Defekt/" + b["name"]), str(kept_files))
        check("replace in an archive: only .koalasift/ is new, nothing else appeared or vanished",
              {k for k in now if not k.startswith(".koalasift/")} == set(before_a), str(set(now) ^ set(before_a)))
        check("replace in an archive: nothing new in the data folder", root("find /data/replaced -type f 2>/dev/null | sort") == legacy0)
        check("replace in an archive: no cleanup folder created", not any(n.startswith("_") for n in os.listdir(os.path.join(MEDIA, DIR_A))))
        acts = req("GET", "/api/actions?limit=20")
        rep = next((x for x in (acts.get("items") if isinstance(acts, dict) else acts) if x["kind"] == "replace"
                    and x["src"] == bad_a["path"] and x["status"] == "done"), None)
        check("replace in an archive: in the action log", rep is not None)
        lst = req("GET", "/api/cleanup/replaced")
        grp = next((g for g in lst["groups"] if g["name"] == ARCH), None)
        check("cleanup page: kept original listed in the group of its source", grp and grp["online"] and any(
              k["path"] == bad_a["path"] and k["present"] and k["action_id"] == (rep or {}).get("id") for k in grp["items"]), str(lst)[:300])
        check("kept originals: total size and retention (default forever)", lst["total_bytes"] > 0 and lst["keep_days"] == 0, str(lst)[:200])
        inst = req("GET", "/api/statistics?fresh=true")["install"]
        check("statistics: replaced originals on the sources counted", inst.get("replaced", 0) >= lst["total_bytes"] > 0, str(inst.get("replaced")))
        # .koalasift is never scanned: no index entry, no duplicate, nothing for library or export
        req("POST", "/api/scan/start")
        js = wait_kind("scan")
        fa2 = req("GET", f"/api/files?folder={q(PA)}&recursive=true")["items"]
        check("scan skips .koalasift: no index entry from there", js["status"] == "done" and len(fa2) == len(fa)
              and not any("/.koalasift/" in f["path"] for f in fa2), str([f["path"] for f in fa2])[:300])
        dd = req("GET", "/api/dupes?mode=exact&limit=1000")
        check("duplicates: nothing from .koalasift", ".koalasift/" not in json.dumps(dd))
        code, _, out = E.raw_post("/api/cleanup/replaced/delete", {"action_ids": [rep["id"]]}, use_jar=True)
        check("delete for good: refused without confirmation", code == 400, f"{code} {out}")
        d = req("POST", "/api/cleanup/replaced/delete", {"action_ids": [rep["id"]], "confirm": True, "dry_run": True})
        check("delete for good: dry run only plans (.koalasift/replaced)", d["dry_run"] and ".koalasift/replaced/" in d["plan"][0]["path"]
              and os.path.exists(kept_files[0]), str(d)[:200])
        u = req("POST", f"/api/batches/{r['batch_id']}/undo")
        time.sleep(1)
        check("undo: the original broken picture is back unchanged", tree_state(DIR_A).get(rel) == before_a[rel], str(u)[:200])
        check("undo: no file left in .koalasift", not [f for _, _, fs in os.walk(os.path.join(MEDIA, DIR_A, ".koalasift")) for f in fs])
        check("cleanup page: restored original no longer listed",
              not any(k["path"] == bad_a["path"] for g in req("GET", "/api/cleanup/replaced")["groups"] for k in g["items"]))

    # ---- read-only archive: even replacing is refused
    cands = req("GET", f"/api/broken/{bad_r['id']}/candidates")["candidates"]
    healthy = next((c for c in cands if c["path"].startswith(E.U + "/")), None)
    if healthy:
        r = req("POST", "/api/actions/replace", {"broken_id": bad_r["id"], "candidate_id": healthy["id"], "confirm_unsure": True},
                expect=400)
        check("read-only archive: replace refused", "schreibgeschützt" in r["detail"] or "read-only" in r["detail"], r["detail"])
    r = req("POST", "/api/actions/remove", {"ids": [f["id"] for f in fr], "reason": "@manual", "source": "manual"})
    check("read-only archive: remove refused", not r["done"] and r["preserved"] == len(fr), str(r)[:300])

    ro_mount(before_r)

    # ---- the mode can be changed later; existing decisions stay
    s = req("PUT", f"/api/sources/{a['id']}", {"mode": "cleanup"})
    check("mode switched to 'Clean up'", s["mode"] == "cleanup")
    s = req("PUT", f"/api/sources/{a['id']}", {"mode": "preserve"})
    check("mode switched back to 'Preserve archive'", s["mode"] == "preserve")
    r = req("PUT", f"/api/sources/{a['id']}", {"mode": "nope"}, expect=400)
    check("unknown mode refused on update", r and r.get("detail"))

    # ---- in the end both archives are exactly as before
    check("archive: same files and checksums as before", tree_state(DIR_A) == before_a,
          str(set(tree_state(DIR_A).items()) ^ set(before_a.items()))[:300])
    check("read-only archive: same files and checksums as before", tree_state(DIR_R) == before_r)
    req("POST", "/api/bins/put", {"ids": [f["id"] for f in fa + fr], "bin": None})


if __name__ == "__main__":
    main()
