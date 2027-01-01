#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""V4.6 against the TEST instance (after tests/e2e_kept.py). Never against real data.

  * "gesichtet" separate from "behalten": list, filters, back into the review
  * review reset by scope (optionally with keep marks), basket untouched, logged, undoable
  * notes (toasts) stored for the log, merged
  * page "Aufräumen": listing with origin/reason/group, previews, restore, dry-run plans,
    single-file purge (dry run only: test images are never deleted here)
  * replacement below the threshold only with confirmation; bulk skips unsure cases
  * previews/thumbnails get new URLs after replace / undo

  KS_URL=http://<ip>:8766 KS_PASS=<pw> python3 tests/e2e_v46.py
"""
import datetime as dt
import os
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.dirname(__file__))
import e2e_test as E  # noqa: E402

check, req, U = E.check, E.req, E.U
qs = urllib.parse.urlencode


def get_raw(path):
    r = urllib.request.Request(E.URL + path, headers={"X-KoalaSift": "1"})
    try:
        with E.opener.open(r, timeout=120) as resp:
            return resp.status, resp.headers, resp.read()
    except urllib.error.HTTPError as e:
        return e.code, e.headers, e.read()


def flag(ids, name, on=True):
    req("POST", "/api/actions/flag", {"ids": ids, "flag": name, "on": on})


def flags_of(fid):
    return set(req("GET", f"/api/file/{fid}")["flags"])


def clean_basket():
    for b in ("remove", "keep"):
        bb = req("GET", "/api/bins")[b]
        if bb:
            req("POST", "/api/bins/put", {"ids": [f["id"] for f in bb], "bin": None})


def reviewed_marks():
    """Lift all reviewed/keep marks left over by earlier suites (test instance only)."""
    req("POST", "/api/reviewed/reset", {"scope": {"kind": "all"}, "include_keep": True})


def review_part():
    clean_basket()
    reviewed_marks()
    files = req("GET", "/api/files?" + qs({"folder": f"{U}/Fotos/Handy"}))["items"]
    a, b, c, d, e = files[:5]
    before = {f["path"]: E.stat(f["path"]) for f in (a, b, c, d)}
    flag([a["id"], b["id"], c["id"]], "reviewed")
    flag([c["id"], d["id"]], "keep")              # d: kept, but not reviewed

    r = req("GET", "/api/reviewed")
    ids = {i["id"]: i for i in r["items"]}
    check("Gesichtet: lists exactly the reviewed images", set(ids) == {a["id"], b["id"], c["id"]}, str(sorted(ids)))
    check("Gesichtet: shows which are also kept", ids[c["id"]]["kept"] and not ids[a["id"]]["kept"])
    other = req("GET", "/api/reviewed?" + qs({"folder": f"{U}/Sicherung"}))
    check("Gesichtet: folder filter", other["total"] == 0 and other["total_all"] == 3)
    today = dt.date.today().isoformat()
    yday = (dt.date.today() - dt.timedelta(days=1)).isoformat()
    check("Gesichtet: date filter (decision date)",
          req("GET", "/api/reviewed?" + qs({"since": today}))["total"] == 3
          and req("GET", "/api/reviewed?" + qs({"until": yday}))["total"] == 0)
    persons = req("GET", "/api/persons")["items"]
    if persons:
        pid = persons[0]["id"]
        shas = {f["sha256"] for f in req("GET", f"/api/files?person={pid}")["items"]}
        rp = req("GET", "/api/reviewed?" + qs({"person": pid}))
        check("Gesichtet: person filter", all(i["sha256"] in shas for i in rp["items"]))
    rc = req("GET", "/api/reviewed?" + qs({"cat": "any"}))
    check("Gesichtet: category filter answers", isinstance(rc["items"], list) and rc["total"] <= 3)

    # separation: kept without reviewed shows up in the click-through, reviewed does not
    un = {i["id"] for i in req("GET", "/api/review?" + qs({"folder": f"{U}/Fotos/Handy", "unreviewed": 1}))["items"]}
    check("separation: reviewed images are skipped in the click-through", not {a["id"], b["id"], c["id"]} & un)
    check("separation: 'behalten' alone does not count as reviewed", d["id"] in un)
    req("POST", "/api/kept/remove", {"ids": [c["id"]]})
    check("separation: lifting 'behalten' keeps 'gesichtet'", flags_of(c["id"]) == {"reviewed"}, str(flags_of(c["id"])))
    flag([c["id"]], "keep")

    # back into the review (single images): logged and undoable
    r = req("POST", "/api/reviewed/reset", {"scope": {"kind": "ids", "ids": [a["id"]]}})
    check("Zurück in die Sichtung: mark lifted, keep untouched", "reviewed" not in flags_of(a["id"])
          and flags_of(c["id"]) == {"reviewed", "keep"} and r["images"] == 1)
    un = {i["id"] for i in req("GET", "/api/review?" + qs({"folder": f"{U}/Fotos/Handy", "unreviewed": 1}))["items"]}
    check("Zurück in die Sichtung: image comes up in the click-through again", a["id"] in un)
    act = next(x for x in req("GET", "/api/actions?limit=5")["items"] if x["id"] == r["action_id"])
    check("reset is in the log (kind 'reset')", act["kind"] == "reset" and act["status"] == "done", act["reason"])
    req("POST", f"/api/actions/{r['action_id']}/undo")
    check("reset undo restores the mark", "reviewed" in flags_of(a["id"]))

    # reset a folder: preview counts, keep only on request, basket untouched
    req("POST", "/api/bins/put", {"ids": [e["id"]], "bin": "keep", "source": "review"})
    scope = {"kind": "folder", "folder": f"{U}/Fotos/Handy"}
    pv = req("POST", "/api/reviewed/preview", {"scope": scope})
    pvk = req("POST", "/api/reviewed/preview", {"scope": scope, "include_keep": True})
    check("reset preview: counts reviewed / keep / basket", pv["reviewed"] == 3 and pv["keep"] == 0 and pvk["keep"] == 2
          and pv["in_basket"] >= 1, str(pvk))
    r = req("POST", "/api/reviewed/reset", {"scope": scope})
    check("reset folder: reviewed gone, 'behalten' stays (option off by default)",
          not req("GET", "/api/reviewed")["total"] and flags_of(c["id"]) == {"keep"} and flags_of(d["id"]) == {"keep"})
    check("reset: basket unchanged", [f["id"] for f in req("GET", "/api/bins")["keep"]] == [e["id"]])
    r2 = req("POST", "/api/reviewed/reset", {"scope": scope, "include_keep": True})
    check("reset with option: 'behalten' gone too", r2["keep"] == 2 and not flags_of(c["id"]) and not flags_of(d["id"]))
    check("reset: files untouched", all(E.stat(p) == s for p, s in before.items()))
    req("POST", f"/api/batches/{r2['batch_id']}/undo")
    req("POST", f"/api/batches/{r['batch_id']}/undo")
    check("reset undo (both): all marks back", flags_of(c["id"]) == {"reviewed", "keep"} and flags_of(d["id"]) == {"keep"}
          and req("GET", "/api/reviewed")["total"] == 3)

    # person / category / selection scopes answer consistently
    if persons:
        pp = req("POST", "/api/reviewed/preview", {"scope": {"kind": "person", "person": persons[0]["id"]}})
        rp = req("GET", "/api/reviewed?" + qs({"person": persons[0]["id"]}))
        check("reset preview by person matches the filtered list", pp["reviewed"] == rp["total"], f"{pp['reviewed']} vs {rp['total']}")
    pc = req("POST", "/api/reviewed/preview", {"scope": {"kind": "category", "cat": "any"}})
    check("reset preview by category matches the filtered list", pc["reviewed"] == rc["total"], f"{pc['reviewed']} vs {rc['total']}")
    ps = req("POST", "/api/reviewed/preview", {"scope": {"kind": "selection"}})
    check("reset preview for the folder selection", ps["reviewed"] == 3)
    req("POST", "/api/reviewed/preview", {"scope": {"kind": "person"}}, expect=400)
    check("reset refuses an incomplete scope", True)
    clean_basket()
    reviewed_marks()


def notices_part():
    req("POST", "/api/notices", {"kind": "success", "text": "Bild ersetzt", "group": "t-e2e"})
    req("POST", "/api/notices", {"kind": "success", "text": "2 Bilder ersetzt", "group": "t-e2e", "merged": True})
    req("POST", "/api/notices", {"kind": "error", "text": "e2e Fehler", "group": "t-err"})
    n = req("GET", "/api/notices?limit=5")["items"]
    check("notes are stored for the log, merged notes update one entry",
          n[0]["text"] == "e2e Fehler" and n[1]["text"] == "2 Bilder ersetzt" and n[1]["count"] == 2, str(n[:2]))


def cleanup_part():
    req("PUT", "/api/prefs", {"dry_run": True})
    # dry run plans: "würde verschoben"
    files = req("GET", "/api/files?" + qs({"folder": f"{U}/Fotos/Handy"}))["items"]
    x = files[-1]
    req("POST", "/api/cleanup/dry/clear")
    r = req("POST", "/api/actions/remove", {"ids": [x["id"]], "source": "manual", "reason": "Manuell aussortiert"})
    lst = req("GET", "/api/cleanup/items")
    check("dry run: plan listed separately as 'würde verschoben'", r["dry_run"] and [i["src"] for i in lst["dry"]["items"]] == [x["path"]]
          and lst["dry"]["items"][0]["source"] == "manual" and E.stat(x["path"]) != "")
    req("POST", "/api/cleanup/dry/clear")
    check("dry run list can be cleared", not req("GET", "/api/cleanup/items")["dry"]["items"])

    # real move from the basket with source "person"
    req("PUT", "/api/prefs", {"dry_run": False})
    y = next(f for f in reversed(files) if f["integrity"] == "ok" and f["id"] != x["id"])
    before = E.stat(y["path"])
    req("POST", "/api/bins/put", {"ids": [y["id"]], "bin": "remove", "source": "person"})
    ap = req("POST", "/api/bins/apply", {"ids": [y["id"]]})
    lst = req("GET", "/api/cleanup/items")
    it = next((i for i in lst["items"] if i["orig"] == y["path"]), None)
    check("Aufräumen: moved image listed with original path, reason, time, size",
          it and it["reason"] and it["ts"] and it["size"] == y["size"] and it["path"] == ap["done"][0]["dst"], str(it)[:200])
    check("Aufräumen: grouped by day and kind ('aussortiert · Personen')", it and it["source"] == "person"
          and "Personen" in it["group_label"] and any(g["key"] == it["group"] and g["files"] >= 1 for g in lst["groups"]))
    check("Aufräumen: summary totals", lst["total"]["files"] >= 1 and lst["total"]["bytes"] >= y["size"])
    f2 = req("GET", "/api/cleanup/items?" + qs({"source": "replaced"}))
    check("Aufräumen: filter by reason", all(i["source"] == "replaced" for i in f2["items"]))
    code, hdr, body = get_raw("/api/cleanup/img?" + qs({"path": it["path"], "s": "s"}))
    check("Aufräumen: preview rendered from the file in _Aufräumen", code == 200 and body[:4] == b"RIFF", str(code))
    code, _, _ = get_raw("/api/cleanup/img?" + qs({"path": y["path"]}))
    check("Aufräumen: previews only for files inside _Aufräumen", code == 404, str(code))
    # single file purge: dry run only (never delete test images)
    req("PUT", "/api/prefs", {"dry_run": True})
    pr = req("POST", "/api/cleanup/purge", {"paths": [it["path"]], "confirm": "LÖSCHEN"})
    check("Aufräumen: single file can be purged (dry run plan)", pr["dry_run"] and pr["plan"][0]["path"] == it["path"]
          and pr["plan"][0]["files"] == 1)
    req("POST", "/api/cleanup/purge", {"paths": [y["path"]], "confirm": "LÖSCHEN"}, expect=400)
    check("Aufräumen: purge refuses files outside _Aufräumen", True)
    req("PUT", "/api/prefs", {"dry_run": False})
    rs = req("POST", "/api/cleanup/restore", {"paths": [it["path"]]})
    check("Aufräumen: restore puts the file back with owner/mode", rs["done"] and E.stat(y["path"]) == before
          and not any(i["orig"] == y["path"] for i in req("GET", "/api/cleanup/items")["items"]), str(rs)[:200])
    req("PUT", "/api/prefs", {"dry_run": True})


UNSURE_DIR = f"{U}/Unsicher Test"
# test copy only: a broken original and a slightly different "series shot" as its only copy
FIXTURE = r"""
import io, os, sys
from PIL import Image, ImageOps
src, base = sys.argv[1], sys.argv[2]
name = "Serie " + os.path.basename(src)
os.makedirs(f"{base}/Original", exist_ok=True)
os.makedirs(f"{base}/Kopie", exist_ok=True)
im = Image.open(src)
exif = im.info.get("exif", b"")
pic = ImageOps.mirror(im.convert("RGB"))          # not the source picture itself
buf = io.BytesIO()
pic.save(buf, "JPEG", quality=90, exif=exif)
data = buf.getvalue()
open(f"{base}/Original/{name}", "wb").write(data[: int(len(data) * 0.55)])     # broken original
ImageOps.flip(pic).save(f"{base}/Kopie/{name}", "JPEG", quality=90, exif=exif)  # same name/time, other picture
print(name)
"""


def wait_kind(kind, timeout=900):
    import time
    t0 = time.time()
    while time.time() - t0 < timeout:
        j = req("GET", f"/api/jobs/current?kind={kind}")["job"]
        if j and j["kind"] == kind and j["status"] in ("done", "cancelled", "error", "interrupted"):
            return j
        time.sleep(1)
    raise AssertionError("timeout " + kind)


def unsure_fixture():
    allf = req("GET", "/api/files?" + qs({"folder": U, "recursive": "true"}))["items"]
    names = {}
    times = {}
    for f in allf:
        names[f["name"]] = names.get(f["name"], 0) + 1
        times[f.get("taken_at")] = times.get(f.get("taken_at"), 0) + 1
    # a picture without any other copy (same name or time), so its only candidate is the fixture
    src = next(f for f in allf if f["integrity"] == "ok" and f["name"].lower().endswith(".jpg") and f.get("taken_at")
               and names[f["name"]] == 1 and times[f["taken_at"]] == 1 and not f["path"].startswith(UNSURE_DIR))
    E.sh(E.APP, f'rm -rf "/library/{UNSURE_DIR}"')       # own fixture of an earlier run (test copy only)
    p = subprocess.run(["docker", "exec", "-i", "--user", "33:0", E.APP, "python", "-", f"/library/{src['path']}",
                        f"/library/{UNSURE_DIR}"], input=FIXTURE, capture_output=True, text=True)
    check("unsure fixture created in the test copy", p.returncode == 0, p.stderr[-300:])
    req("POST", "/api/jobs/list")                 # make the new folder known
    wait_kind("list")
    req("POST", "/api/folders/rule", {"path": UNSURE_DIR, "mode": "include"})
    req("POST", "/api/scan/start")                 # always: the folder was rebuilt with new files
    wait_kind("scan")


def replace_part():
    reg = f"{U}/Regression"
    req("POST", "/api/folders/rule", {"path": reg, "mode": "include"})
    unsure_fixture()
    try:
        import time
        for _ in range(30):            # the app reloads its catalog shortly after the scan job
            lists = {k: req("GET", f"/api/broken?kind={k}") for k in ("with", "unsure", "without")}
            if any(i["path"].startswith(UNSURE_DIR) for i in lists["unsure"]["items"]):
                break
            time.sleep(1)
        check("broken: tab 'Unsicherer Ersatz' counted", "unsure" in lists["with"]["counts"])
        uns = lists["unsure"]["items"]
        check("unsure: the series-shot fixture is listed under 'Unsicherer Ersatz'",
              any(i["path"].startswith(UNSURE_DIR) for i in uns), str([i["path"] for i in uns]))
        if uns:
            u = next((i for i in uns if i["path"].startswith(UNSURE_DIR)), uns[0])
            d = req("GET", f"/api/broken/{u['id']}/candidates")
            sims = [c["similarity"] or 0 for c in d["candidates"]]
            check("unsure: all candidates listed, sorted by similarity", d["candidates"] and sims == sorted(sims, reverse=True)
                  and all(c["rejected"] for c in d["candidates"]))
            out = req("POST", "/api/actions/replace", {"broken_id": u["id"], "candidate_id": d["candidates"][0]["id"], "dry_run": True}, expect=409)
            check("unsure: replacing needs a confirmation", "bestätigen" in out["detail"], out["detail"])
            ok = req("POST", "/api/actions/replace", {"broken_id": u["id"], "candidate_id": d["candidates"][0]["id"],
                                                      "dry_run": True, "confirm_unsure": True})
            check("unsure: allowed after confirmation", ok["dry_run"] and ok["plan"]["broken"] == u["path"])
        else:
            check("unsure: test set has an unsure case", False, str(lists["unsure"]["counts"]))
        req("PUT", "/api/prefs", {"dry_run": True})
        bulk = req("POST", "/api/actions/replace_bulk", {})
        check("bulk: only pre-selected (above threshold), unsure skipped",
              len(bulk["plan"]) == lists["with"]["counts"]["with"] and {s["id"] for s in bulk["skipped_unsure"]} == {i["id"] for i in uns},
              f"plan={len(bulk['plan'])} with={lists['with']['counts']['with']} skipped={len(bulk['skipped_unsure'])} unsure={len(uns)}")
        req("POST", "/api/cleanup/dry/clear")

        # real replace of one pre-selected image: caches, cleanup listing, restore with confirmation
        w = next((i for i in lists["with"]["items"] if i["path"].startswith(reg)), lists["with"]["items"][0])
        old_sha = w["sha256"]
        req("PUT", "/api/prefs", {"dry_run": False})
        bulk = req("POST", "/api/actions/replace_bulk", {"ids": [w["id"]]})
        check("bulk (real, one image): replaced", len(bulk["done"]) == 1 and len(bulk["batches"]) == 1, str(bulk)[:200])
        nf = req("GET", f"/api/file/{w['id']}")
        check("after replace: new content hash and its own thumbnail", nf["sha256"] != old_sha and nf["thumb"]
              and get_raw(f"/api/thumb/{nf['sha256']}.webp")[0] == 200)
        code, hdr, _ = get_raw(f"/api/preview/{w['id']}?v={nf['sha256'][:16]}")
        code2, hdr2, _ = get_raw(f"/api/preview/{w['id']}")
        check("previews: cached for good only under the content-hash URL",
              code == 200 and "immutable" in hdr["Cache-Control"] and "no-cache" in hdr2["Cache-Control"], f"{hdr['Cache-Control']} / {hdr2['Cache-Control']}")
        lst = req("GET", "/api/cleanup/items?" + qs({"source": "replaced"}))
        it = next((i for i in lst["items"] if i["orig"] == w["path"]), None)
        check("Aufräumen: replaced image listed with the healthy copy", it and it["kind"] == "replace" and it["copy_id"] == w["id"]
              and it["copy_from"] == w["best"]["path"] and "Ersetzt" in it["group_label"], str(it)[:200])
        code, _, _ = get_raw("/api/cleanup/img?" + qs({"path": it["path"], "s": "s"}))
        check("Aufräumen: broken original gives a picture or 'nicht darstellbar' (415)", code in (200, 415), str(code))
        rs = req("POST", "/api/cleanup/restore", {"paths": [it["path"]]})
        check("restore replaced: asks first (healthy copy lies at the original path)", not rs["done"] and rs["errors"][0].get("needs_confirm"))
        rs = req("POST", "/api/cleanup/restore", {"paths": [it["path"]], "replaced_ok": True})
        back = req("GET", f"/api/file/{w['id']}")
        check("restore replaced: broken original back, caches follow", rs["done"] and back["sha256"] == old_sha
              and E.sha(w["path"]) == old_sha, str(rs)[:200])
    finally:
        req("PUT", "/api/prefs", {"dry_run": True})
        req("POST", "/api/folders/rule", {"path": reg, "mode": "exclude"})
        req("POST", "/api/folders/rule", {"path": UNSURE_DIR, "mode": "exclude"})


def main():
    code, _, out = E.raw_post("/api/login", {"username": E.USER, "password": E.PASS}, use_jar=True)
    check("login", code == 200, f"{code} {out}")
    review_part()
    notices_part()
    cleanup_part()
    replace_part()
    failed = [x for x in E.results if not x[1]]
    print(f"\n{len(E.results) - len(failed)}/{len(E.results)} checks passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
