#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Thumbnails and previews after replace / undo, rebuild button, rebuild job, one-time repair.
Against the TEST instance (after tests/e2e_v46.py). Never against real data.

  KS_URL=http://<ip>:8766 KS_PASS=<pw> python3 tests/e2e_thumbs.py
"""
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(__file__))
import e2e_test as E  # noqa: E402

check, req = E.check, E.req


def get_raw(path):
    r = urllib.request.Request(E.URL + path, headers={"X-KoalaSift": "1"})
    try:
        with E.opener.open(r, timeout=120) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def thumb_file(f):
    return f"/data/thumbs/{f['thumb']}"


def decodes(path):
    out = subprocess.run(["docker", "exec", E.APP, "python", "-c",
                          f"from PIL import Image; im=Image.open({path!r}); im.load(); print(im.size)"],
                         capture_output=True, text=True)
    return out.returncode == 0


def corrupt(path):
    subprocess.run(["docker", "exec", "--user", "33:0", E.APP, "sh", "-c", f"printf 'garbage' > '{path}'"], check=True)


def wait_kind(kind, timeout=1800):
    t0 = time.time()
    while time.time() - t0 < timeout:
        j = req("GET", f"/api/jobs/current?kind={kind}")["job"]
        if j and j["kind"] == kind and j["status"] in ("done", "cancelled", "error", "interrupted"):
            return j
        time.sleep(1)
    raise AssertionError("timeout " + kind)


def main():
    code, _, _ = E.raw_post("/api/login", {"username": E.USER, "password": E.PASS}, use_jar=True)
    check("login", code == 200)
    req("PUT", "/api/prefs", {"dry_run": False, "first_write_ack": True})
    try:
        items = [i for i in req("GET", "/api/broken?kind=with")["items"] if i["best"] and i["integrity"] != "ok"]
        check("a broken image with a healthy copy exists", bool(items))
        b = items[0]
        before = req("GET", f"/api/file/{b['id']}")
        r = req("POST", "/api/actions/replace", {"broken_id": b["id"], "candidate_id": b["best"]["id"]})
        after = req("GET", f"/api/file/{b['id']}")
        check("replace: index entry has the content hash of the copy", after["sha256"] == b["best"]["sha256"] != before["sha256"])
        check("replace: index says intact now", after["integrity"] == "ok", after["integrity"])
        check("replace: thumbnail path follows the new content (new URL)", after["thumb"] != before["thumb"], after["thumb"])
        code, body = get_raw(f"/api/thumb/{after['sha256']}.webp")
        check("replace: new thumbnail is served and decodes", code == 200 and body[:4] == b"RIFF" and decodes(thumb_file(after)))
        code, _ = get_raw(f"/api/preview/{b['id']}?v={after['sha256'][:16]}")
        check("replace: preview under the new version URL", code == 200, str(code))

        # a defective cached thumbnail is repaired by the button in the big view
        corrupt(thumb_file(after))
        check("(setup) thumbnail corrupted", not decodes(thumb_file(after)))
        rb = req("POST", f"/api/file/{b['id']}/rebuild")
        check("rebuild button: thumbnail written again and verified", rb["thumb_ok"] and decodes(thumb_file(after)), str(rb)[:200])
        check("rebuild button: unchanged content keeps its hash", not rb["changed"] and rb["file"]["sha256"] == after["sha256"])

        # undo: the broken original is back, with its own thumbnail again
        acts = req("GET", "/api/actions?limit=5")["items"]
        rep = next(a for a in acts if a["kind"] == "replace" and a["status"] == "done")
        req("POST", f"/api/actions/{rep['id']}/undo")
        undone = req("GET", f"/api/file/{b['id']}")
        check("undo: index back to the broken original", undone["sha256"] == before["sha256"] and undone["integrity"] == before["integrity"])
        check("undo: thumbnail path of the original again", undone["thumb"] == before["thumb"])

        # one-time repair of everything that was ever replaced
        rep = req("POST", "/api/maintenance/repair_replaced")
        check("repair of replaced files runs without errors", rep["files"] >= 1 and not rep["errors"], str(rep)[:300])

        # rebuild job for the folder selection
        some = req("GET", "/api/files?folder=" + urllib.request.quote(E.U + "/Fotos/Event"))["items"][0]
        corrupt(thumb_file(some))
        req("POST", "/api/jobs/thumbs")
        j = wait_kind("thumbs")
        check("rebuild job done", j["status"] == "done" and j["total"] > 50, f"{j['status']} {j.get('total')} {j.get('message')}")
        check("rebuild job repaired the corrupted thumbnail", decodes(thumb_file(some)))
        check("rebuild job reports what it did", "Vorschaubilder neu erzeugt" in (j.get("message") or ""), j.get("message"))
        # detection works on originals: replacing thumbnails changes nothing about broken status
        again = req("GET", f"/api/file/{b['id']}")
        check("broken detection is not affected by thumbnails (original still broken)", again["integrity"] == before["integrity"])
        # a preview of a damaged original is either rendered or a clean 415 (UI placeholder), never a 500
        bad = [i for i in req("GET", "/api/broken?kind=all")["items"] if i.get("integrity") == "decode_error"]
        if bad:
            code, _ = get_raw(f"/api/preview/{bad[0]['id']}?v={(bad[0].get('sha256') or '')[:16]}")
            check("preview of a damaged file: picture or clean 415, never 500", code in (200, 404, 415), str(code))
    finally:
        req("PUT", "/api/prefs", {"dry_run": True})
    failed = [n for n, ok, _ in E.results if not ok]
    print(f"\n{len(E.results) - len(failed)}/{len(E.results)} checks passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
