#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""End-to-end test against a running TEST instance (never against real data).

Usage (on the docker host, from the project folder, against a FRESH test instance
without user - the test runs the first-run setup itself):
  KS_URL=http://<ip>:8766 KS_APP=koalasift-test-app-1 \
  KS_WORKER=koalasift-test-worker-1 python3 tests/e2e_test.py
The test instance should have KS_TRUSTED_PROXIES=127.0.0.1 (proxy check from inside the container).

File system checks run via `docker exec` inside the app container, because the
library belongs to 33:0 and is not readable for the host user.
"""
import datetime as dt
import http.cookiejar
import json
import os
import secrets
import subprocess
import sys
import time
import urllib.error
import urllib.request

URL = os.environ["KS_URL"].rstrip("/")
APP = os.environ.get("KS_APP", "koalasift-test-app-1")
WORKER = os.environ.get("KS_WORKER", "koalasift-test-worker-1")
# library prefix inside the test library, e.g. "<nextcloud user>/files"
U = os.environ.get("KS_TEST_PREFIX", "testuser/files")
TODAY = f"{dt.date.today():%Y-%m-%d}"
CDIR = os.environ.get("KS_CLEANUP_NAME", "_KoalaSift-Cleanup")
CLEAN = f"{U}/{CDIR}/{TODAY}"
USER = os.environ.get("KS_USER", "tester")
PASS = os.environ.get("KS_PASS") or "pw-" + secrets.token_urlsafe(12)

jar = http.cookiejar.CookieJar()
opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
results = []


def req(method, path, body=None, expect=200):
    data = json.dumps(body).encode() if body is not None else None
    r = urllib.request.Request(URL + path, data=data, method=method,
                               headers={"Content-Type": "application/json", "X-KoalaSift": "1"})
    try:
        with opener.open(r, timeout=120) as resp:
            code, raw = resp.status, resp.read()
    except urllib.error.HTTPError as e:
        code, raw = e.code, e.read()
    try:
        out = json.loads(raw) if raw else None
    except json.JSONDecodeError:
        out = raw
    if expect is not None and code != expect:
        raise AssertionError(f"{method} {path} -> {code} (expected {expect}): {out}")
    return out


def check(name, cond, detail=""):
    results.append((name, bool(cond), detail))
    print(("PASS " if cond else "FAIL ") + name + (f"  [{detail}]" if detail else ""))
    return cond


def sh(container, cmd):
    p = subprocess.run(["docker", "exec", container, "sh", "-c", cmd], capture_output=True, text=True)
    return p.stdout.strip()


def stat(rel):
    """owner:group:mode of a library path, '' if missing."""
    return sh(APP, f'stat -c "%u:%g:%a" "/library/{rel}" 2>/dev/null')


def sha(rel):
    return sh(APP, f'sha256sum "/library/{rel}" 2>/dev/null | cut -d" " -f1')


def wait_job(timeout=900):
    t0 = time.time()
    while time.time() - t0 < timeout:
        j = req("GET", "/api/jobs/current")["job"]
        if j and j["status"] in ("done", "cancelled", "error", "interrupted"):
            return j
        time.sleep(1)
    raise AssertionError("job timeout")


def files_in(folder):
    return req("GET", f"/api/files?folder={urllib.request.quote(folder)}")["items"]


def consistent(label, scanned_prefix=None):
    """Dashboard numbers must always match what the list pages show."""
    st = req("GET", "/api/stats")
    thr = req("GET", "/api/prefs")["similar_threshold"]
    lists = {k: req("GET", f"/api/broken?kind={k}") for k in ("with", "unsure", "without", "suspect", "accepted")}
    for k, r in lists.items():
        check(f"[{label}] dashboard broken.{k} == list length", st["broken"][k] == len(r["items"]),
              f"{st['broken'][k]} vs {len(r['items'])}")
        check(f"[{label}] broken.{k} tab count == list length", r["counts"][k] == len(r["items"]))
    # the page picks the first non-empty tab: whatever the dashboard counts must be visible somewhere
    shown = sum(len(r["items"]) for r in lists.values())
    check(f"[{label}] every broken image counted on the dashboard is listed", shown == sum(st["broken"].values()),
          f"{shown} vs {st['broken']}")
    d = req("GET", f"/api/dupes?mode=all&threshold={thr}&min_size=2&offset=0&limit=100000")
    check(f"[{label}] dashboard groups == dupes list total", st["groups"] == d["total"] == len(d["groups"]),
          f"{st['groups']} vs {d['total']}/{len(d['groups'])}")
    if scanned_prefix:
        # the reported bug: with no backup scanned most broken images have no replacement yet;
        # replacements may only come from scanned folders, and 'ohne Ersatz' must be listed
        bad = [i["best"]["path"] for i in lists["with"]["items"] if not i["best"]["path"].startswith(scanned_prefix)]
        check(f"[{label}] replacements only come from scanned folders", not bad, str(bad[:2]))
        check(f"[{label}] broken images without (sure) replacement are listed",
              len(lists["without"]["items"]) + len(lists["unsure"]["items"]) > 0)


def regression():
    """Hand-picked real cases (scripts/make_regression.py): known broken files with and without a
    real replacement, and intact graphics that the old grey-area rule flagged."""
    path = os.environ.get("KS_REGRESSION", "data/synth/regression.json")
    if not os.path.exists(path):
        check("regression set present (scripts/make_regression.py)", False, path)
        return
    cases = json.load(open(path))
    folder = f"{U}/Regression"
    req("POST", "/api/folders/toggle", {"path": folder})
    est = req("GET", "/api/scan/estimate")
    check("[regression] estimate counts only the new folder", est["to_scan"] == len(cases), str(est["to_scan"]))
    req("POST", "/api/scan/start")
    j = wait_job()
    check("[regression] scan done", j["status"] == "done", f"{j['done']}/{j['total']}")
    lists = {k: {i["path"]: i for i in req("GET", f"/api/broken?kind={k}")["items"]}
             for k in ("with", "unsure", "without", "suspect")}
    flagged = {p: k for k, d in lists.items() for p in d}
    for c in cases:
        p, name = c["path"], c["path"].rsplit("/", 1)[-1]
        label = f"[regression] {name} ({c['note'] or c['expect']})"
        if c["expect"] == "ok":
            check(f"{label}: not broken, not suspect", p not in flagged, flagged.get(p, ""))
        elif c["expect"] == "certain_with":
            it = lists["with"].get(p)
            best = it and it["best"]
            check(f"{label}: certain + replacement {c['replacement']}",
                  bool(best) and best["name"] == c["replacement"] and best["similarity"] >= 0.9,
                  f"{flagged.get(p)} {best and (best['name'], best['similarity'])}")
            if it:
                d = req("GET", f"/api/broken/{it['id']}/candidates")
                ok = [x for x in d["candidates"] if not x["rejected"]]
                check(f"{label}: no other image passes the threshold", [x["name"] for x in ok] == [c["replacement"]],
                      str([(x["name"], x["similarity"]) for x in d["candidates"]]))
        elif c["expect"] == "certain_without":
            # no real copy: either nothing found ('ohne Ersatz') or only look-alikes below the
            # threshold ('unsicherer Ersatz'); never pre-selected
            where = "without" if p in lists["without"] else "unsure" if p in lists["unsure"] else None
            check(f"{label}: certain, listed under 'ohne Ersatz' or 'unsicherer Ersatz'", where is not None, flagged.get(p, "-"))
            it = lists[where].get(p) if where else None
            if it:
                d = req("GET", f"/api/broken/{it['id']}/candidates")
                rej = [x for x in d["candidates"] if x["rejected"]]
                check(f"{label}: all candidates shown, none above the threshold",
                      all(x["similarity"] is None or x["similarity"] < d["min_similarity"] for x in rej) and
                      not [x for x in d["candidates"] if not x["rejected"]] and (where == "unsure") == bool(rej),
                      str([(x["name"], x["similarity"]) for x in d["candidates"]]))
                if rej:
                    out = req("POST", "/api/actions/replace", {"broken_id": it["id"], "candidate_id": rej[0]["id"],
                                                               "dry_run": True}, expect=409)
                    check(f"{label}: replacing below the threshold needs a confirmation", "bestätigen" in out["detail"], out["detail"])
                    ok = req("POST", "/api/actions/replace", {"broken_id": it["id"], "candidate_id": rej[0]["id"],
                                                              "dry_run": True, "confirm_unsure": True})
                    check(f"{label}: with confirmation it is allowed (dry run plan)", ok["dry_run"] and ok["plan"]["copy_from"] == rej[0]["path"])
    st = req("GET", "/api/stats")
    check("[regression] suspects are not counted on the dashboard by default",
          st["broken_count_suspect"] is False and "suspect" in st["broken"])
    req("POST", "/api/folders/toggle", {"path": folder})
    check("[regression] folder deselected again", all(not p.startswith(folder) for p in
          (i["path"] for i in req("GET", "/api/broken?kind=all")["items"])))


def raw_post(path, body, headers=None, use_jar=False):
    """POST without the shared cookie jar; returns (status, headers, json)."""
    h = {"Content-Type": "application/json", "X-KoalaSift": "1", **(headers or {})}
    r = urllib.request.Request(URL + path, data=json.dumps(body).encode(), method="POST", headers=h)
    op = opener if use_jar else urllib.request.build_opener()
    try:
        with op.open(r, timeout=60) as resp:
            return resp.status, resp.headers, json.loads(resp.read() or b"null")
    except urllib.error.HTTPError as e:
        return e.code, e.headers, json.loads(e.read() or b"null")


def session_cookie():
    return next((c.value for c in jar if c.name == "ks_session"), None)


def as_cookie(token, method, path):
    h = {"X-KoalaSift": "1", "Cookie": f"ks_session={token}"}
    r = urllib.request.Request(URL + path, method=method, headers=h)
    try:
        with urllib.request.build_opener().open(r, timeout=60) as resp:
            return resp.status
    except urllib.error.HTTPError as e:
        return e.code


def main():
    # ---- first-run setup
    st = req("GET", "/api/setup")
    check("fresh instance: setup page needed", st["needed"] is True, json.dumps(st))
    check("env file has no password (KS_PASSWORD gone)", sh(APP, "printenv KS_PASSWORD; printenv KS_USERNAME") == "")
    code, _, out = raw_post("/api/login", {"username": USER, "password": PASS})
    check("login before setup refused (409)", code == 409, f"{code} {out}")
    req("GET", "/api/stats", expect=401)
    check("API requires login", True)
    code, _, out = raw_post("/api/setup", {"username": USER, "password": PASS, "password2": PASS + "x"})
    check("setup: mismatching repetition rejected", code == 400 and "überein" in out["detail"], f"{code} {out}")
    code, _, out = raw_post("/api/setup", {"username": USER, "password": "kurz", "password2": "kurz"})
    check("setup: too short password rejected", code == 400 and "mindestens" in out["detail"], f"{code} {out}")
    code, _, out = raw_post("/api/setup", {"username": "a b", "password": PASS, "password2": PASS})
    check("setup: invalid user name rejected", code == 400, f"{code} {out}")
    r = urllib.request.Request(URL + "/api/setup", data=json.dumps({"username": USER, "password": PASS, "password2": PASS}).encode(),
                               method="POST", headers={"Content-Type": "application/json"})
    try:
        urllib.request.build_opener().open(r)
        check("setup without X-KoalaSift header rejected", False)
    except urllib.error.HTTPError as e:
        check("setup without X-KoalaSift header rejected", e.code == 403)
    code, hdr, out = raw_post("/api/setup", {"username": USER, "password": PASS, "password2": PASS}, use_jar=True)
    check("setup creates user and logs in", code == 200 and session_cookie(), f"{code} {out}")
    cookie_hdr = hdr.get("set-cookie", "")
    check("session cookie HttpOnly + SameSite=Strict", "HttpOnly" in cookie_hdr and "samesite=strict" in cookie_hdr.lower(), cookie_hdr.split(";", 1)[-1])
    check("no Secure flag over plain http", "Secure" not in cookie_hdr)
    check("setup page gone after setup", req("GET", "/api/setup")["needed"] is False)
    code, _, _ = raw_post("/api/setup", {"username": "evil", "password": PASS, "password2": PASS})
    check("second setup refused (404)", code == 404, str(code))
    meta = sh(APP, "stat -c %u:%g:%a /data/state/auth.json")
    check("auth.json owned by service user, mode 600", meta == "33:0:600", meta)
    stored = sh(APP, "cat /data/state/auth.json")
    check("only an argon2 hash is stored", "$argon2id$" in stored and PASS not in stored)
    check("logged in after setup", req("GET", "/api/me")["user"] == USER)
    # analyses of a new installation: the preset "recommended" (all but the video analysis). The
    # suites after this one also cover videos, so the video analysis is switched on here.
    an = {p["id"]: p["on"] for p in req("GET", "/api/analysis")["parts"]}
    check("new installation: all analyses on except the video analysis",
          an.get("video") is False and all(v for k, v in an.items() if k != "video"), json.dumps(an))
    r = req("PUT", "/api/analysis", {"id": "video", "on": True})
    check("video analysis switched on for the following suites", {p["id"]: p["on"] for p in r["parts"]}["video"] is True)

    # ---- login
    code, _, _ = raw_post("/api/login", {"username": USER, "password": PASS + "x"})
    check("login rejects wrong password (401)", code == 401, str(code))
    code, _, _ = raw_post("/api/login", {"username": "x" + USER, "password": PASS})
    check("login rejects wrong user name (401)", code == 401, str(code))
    code, _, _ = raw_post("/api/login", {"username": USER, "password": PASS})
    check("login works", code == 200)
    code, hdr, _ = raw_post("/api/login", {"username": USER, "password": PASS}, headers={"X-Forwarded-Proto": "https"})
    check("X-Forwarded-Proto from an untrusted client is ignored (no Secure)", "Secure" not in hdr.get("set-cookie", ""))
    probe = ("import json,urllib.request;"
             "r=urllib.request.Request('http://127.0.0.1:8765/api/login',data=json.dumps({'username':%r,'password':%r}).encode(),"
             "method='POST',headers={'Content-Type':'application/json','X-KoalaSift':'1','X-Forwarded-Proto':'https'});"
             "print(urllib.request.urlopen(r).headers.get('set-cookie'))") % (USER, PASS)
    out = subprocess.run(["docker", "exec", APP, "python", "-c", probe], capture_output=True, text=True).stdout
    check("trusted proxy (KS_TRUSTED_PROXIES) + https -> Secure cookie", "Secure" in out, out.strip()[-60:])
    r = urllib.request.Request(URL + "/api/jobs/list", data=b"{}", method="POST",
                               headers={"Content-Type": "application/json"})
    try:
        opener.open(r)
        check("POST without X-KoalaSift header rejected", False)
    except urllib.error.HTTPError as e:
        check("POST without X-KoalaSift header rejected", e.code == 403)

    # ---- nothing automatic
    check("no job ran automatically", req("GET", "/api/jobs/current")["job"] is None)
    check("tree empty before listing", req("GET", "/api/tree")["items"] == [])

    # ---- listing
    req("POST", "/api/jobs/list")
    j = wait_job()
    check("listing job done", j["status"] == "done", j.get("message"))
    root = req("GET", "/api/tree")["items"]
    check("tree root = library", root and root[0]["path"] == U, str([x["path"] for x in root]))
    total = root[0]["n_total"]
    check("tree counts images", total > 400, str(total))
    kids = {c["name"]: c["n_total"] for c in req("GET", "/api/tree?path=" + urllib.request.quote(U))["items"]}
    n_fotos, n_sich = kids["Fotos"], kids["Sicherung"]
    check("listing did not index anything", req("GET", "/api/stats")["indexed_total"] == 0)

    # ---- roles + start small with "Fotos"
    req("POST", "/api/folders/rule", {"path": f"{U}/Sicherung", "role": "backup"})
    req("POST", "/api/folders/toggle", {"path": f"{U}/Fotos"})
    est = req("GET", "/api/scan/estimate")
    check("estimate counts only selected folder", est["to_scan"] == n_fotos, json.dumps(est))
    req("POST", "/api/scan/start")
    j = wait_job()
    check("scan 1 done", j["status"] == "done", f"{j['done']}/{j['total']} err={j['errors']}")
    check("scan 1 analysed all of Fotos", j["total"] == n_fotos and j["done"] == n_fotos)
    st = req("GET", "/api/stats")
    check("Fotos images in scope", st["images"] == n_fotos, str(st["images"]))
    consistent("only originals scanned", scanned_prefix=f"{U}/Fotos/")

    # ---- add Sicherung: only new files are scanned
    req("POST", "/api/folders/toggle", {"path": f"{U}/Sicherung"})
    est = req("GET", "/api/scan/estimate")
    check("estimate after adding Sicherung = only new", est["to_scan"] == n_sich, f"{est['to_scan']} vs {n_sich}")
    req("POST", "/api/scan/start")
    j = wait_job()
    check("scan 2 only processes new files", j["total"] == n_sich, f"total={j['total']}")
    req("POST", "/api/scan/start")
    j = wait_job()
    check("scan 3 (unchanged) processes nothing", j["total"] == 0, f"total={j['total']}")
    consistent("originals + backups")
    regression()

    # ---- module A
    br = req("GET", "/api/broken?kind=all")
    by_name = {i["path"]: i for i in br["items"]}
    kaputt = {p: i for p, i in by_name.items() if "/Fotos/Kaputt/" in p}
    check("artificial broken images detected (>= 6)", len(kaputt) >= 6, str(len(kaputt)))
    kinds = sorted(i["integrity"] for i in kaputt.values())
    check("all artificial broken images are 'sicher kaputt'", all(i["severity"] == "certain" for i in kaputt.values()),
          str([(i["name"], i["severity"]) for i in kaputt.values()]))
    check("kinds: truncated/gray_area/zero_padded (a cut inside the data may show as corrupt_data)",
          {"truncated", "gray_area", "zero_padded"} <= set(kinds) <= {"truncated", "gray_area", "zero_padded", "corrupt_data"},
          str(kinds))
    with_backup = [i for i in kaputt.values() if i["best"] and "/Sicherung/Handy Kopie/" in i["best"]["path"]]
    check("best candidate is the healthy copy in Sicherung (templates that are broken themselves excluded)", len(with_backup) >= 5,
          str([(i["name"], i["best"] and i["best"]["path"]) for i in kaputt.values()]))
    real_broken = [p for p in by_name if "/Fotos/Handy/" in p]
    check("real broken originals in the copied folder detected", len(real_broken) >= 1, str(len(real_broken)))
    event = [i for i in br["items"] if "/Fotos/Event/" in i["path"]]
    event_ok = [i for i in event if i["best"] and "/Sicherung/OneDrive Event/" in i["best"]["path"]]
    check("broken event originals get healthy copies from the other backup", len(event_ok) >= len(event) * 0.8,
          f"{len(event_ok)}/{len(event)}")
    by_bytes = [i for i in event_ok if i["best"].get("method") == "bytes"]
    check("undecodable originals are matched by file comparison (bytes), not by name", len(by_bytes) >= 1,
          str(len(by_bytes)))
    dark = [i for i in br["items"] if "/Sicherung/Dropbox/" in i["path"] and i["integrity"] == "gray_area"]
    check("dark backgrounds are not reported as grey bars", not dark, str([i["name"] for i in dark]))

    # ---- module B
    d = req("GET", "/api/dupes?mode=exact&limit=500")
    check("exact duplicate groups found (Handy vs Handy Kopie)", d["total"] >= 30, str(d["total"]))
    g0 = d["groups"][0]
    keep = next(i for i in g0["items"] if i["id"] == g0["keep"])
    check("suggestion keeps file from 'Original' folder for exact dupes", keep["role"] == "original",
          keep["path"])
    ds = req("GET", "/api/dupes?mode=similar&threshold=6&limit=500")
    check("similar groups found (Event vs OneDrive Event)", ds["total"] >= 1, str(ds["total"]))

    # ---- dry run (default on)
    prefs = req("GET", "/api/prefs")
    check("dry run is on by default", prefs["dry_run"] is True)
    victim = next(i for i in g0["items"] if i["id"] != g0["keep"])
    before = stat(victim["path"])
    r = req("POST", "/api/actions/remove", {"ids": [victim["id"]]})
    check("dry run returns plan only", r["dry_run"] and r["plan"][0]["dst"].startswith(CLEAN), r["plan"][0]["dst"])
    check("dry run changed nothing", stat(victim["path"]) == before and before != "")

    # ---- first write needs acknowledgement
    req("PUT", "/api/prefs", {"dry_run": False})
    req("POST", "/api/actions/remove", {"ids": [victim["id"]]}, expect=428)
    check("first write requires backup acknowledgement (428)", True)
    req("PUT", "/api/prefs", {"first_write_ack": True})

    # ---- remove + undo
    r = req("POST", "/api/actions/remove", {"ids": [victim["id"]], "reason": "e2e"})
    dst = r["done"][0]["dst"]
    check("remove moved file to _Aufräumen/<date>/<rel>",
          dst == f"{CLEAN}/{victim['path'][len(U) + 1:]}" and stat(victim["path"]) == "", dst)
    check("moved file keeps owner 33:0 and mode", stat(dst) == before, f"{stat(dst)} vs {before}")
    check("created cleanup folders owned by 33:0", stat(CLEAN).startswith("33:0:"), stat(CLEAN))
    occ = req("GET", "/api/occ")
    check("occ command generated for affected paths", any("files:scan --path=" in c for c in occ["commands"]),
          occ["commands"][0] if occ["commands"] else "")
    check("removed file vanished from views", all(f["id"] != victim["id"] for f in files_in(victim["folder"])))
    journal = sh(APP, f"cat /data/state/journal/{TODAY[:7]}.jsonl | wc -l")
    check("journal written (JSONL)", int(journal or 0) >= 2, journal)
    req("POST", f"/api/batches/{r['batch_id']}/undo")
    check("undo restores file with same owner/mode", stat(victim["path"]) == before and stat(dst) == "")
    check("restored file is back in views", any(f["id"] == victim["id"] for f in files_in(victim["folder"])))

    # ---- replace + undo
    trunc = next(i for i in kaputt.values() if i["integrity"] == "truncated" and i["best"])
    cand = trunc["best"]
    b_sha, b_stat, c_sha = sha(trunc["path"]), stat(trunc["path"]), sha(cand["path"])
    r = req("POST", "/api/actions/replace", {"broken_id": trunc["id"], "candidate_id": cand["id"]})
    kept = next((i for g in req("GET", "/api/cleanup/replaced")["groups"] for i in g["items"]
                 if i["path"] == trunc["path"]), None)
    moved_to = f"{U}/{kept['where']}" if kept else ""
    check("replace: original path now has the healthy content", sha(trunc["path"]) == c_sha)
    check("replace: keeps original file name/owner/mode", stat(trunc["path"]) == b_stat, f"{stat(trunc['path'])} vs {b_stat}")
    check("replace: broken file kept on the source in .koalasift/replaced (not the cleanup folder)",
          r["plan"]["broken_to"] is None and moved_to.startswith(f"{U}/.koalasift/replaced/") and sha(moved_to) == b_sha, moved_to)
    check("replace: kept original listed under Aufräumen -> Ersetzte Originale", kept and kept["online"] and kept["present"])
    check("replace: backup copy still exists", sha(cand["path"]) == c_sha)
    exif_ok = sh(APP, f'exiftool -s3 -DateTimeOriginal "/library/{trunc["path"]}"')
    check("replace: EXIF preserved", bool(exif_ok), exif_ok)
    br2 = req("GET", "/api/broken?kind=all")
    check("replaced image no longer listed as broken", all(i["id"] != trunc["id"] for i in br2["items"]))
    acts = req("GET", "/api/actions?limit=5")["items"]
    rep = next(a for a in acts if a["kind"] == "replace")
    req("POST", f"/api/actions/{rep['id']}/undo")
    check("undo replace restores broken original", sha(trunc["path"]) == b_sha and stat(moved_to) == "")
    check("undo replace leaves backup untouched", sha(cand["path"]) == c_sha)
    consistent("after replace + undo")
    one = req("GET", "/api/broken?kind=without")["items"] or req("GET", "/api/broken?kind=with")["items"]
    req("POST", "/api/actions/flag", {"ids": [one[0]["id"]], "flag": "broken_ok", "on": True})
    check("accepted image moves to 'als ok markiert'", any(i["id"] == one[0]["id"] for i in req("GET", "/api/broken?kind=accepted")["items"]))
    consistent("one image accepted")
    req("POST", "/api/actions/flag", {"ids": [one[0]["id"]], "flag": "broken_ok", "on": False})

    # ---- live photo
    lp = next(f for f in files_in(f"{U}/Fotos/Handy") if f.get("companion"))
    r = req("POST", "/api/actions/remove", {"ids": [lp["id"]]})
    mov_dst = r["done"][0]["companion_dst"]
    check("live photo: .MOV moved together", stat(mov_dst) != "" and
          stat(f"{U}/Fotos/Handy/{lp['companion']}") == "", mov_dst)
    req("POST", f"/api/batches/{r['batch_id']}/undo")
    check("live photo: undo restores both", stat(f"{U}/Fotos/Handy/{lp['companion']}") != "" and stat(lp["path"]) != "")

    # ---- mass rule (preview only, dry run)
    req("PUT", "/api/prefs", {"dry_run": True})
    pv = req("POST", "/api/dupes/rule/preview", {"threshold": 6, "mode": "all", "keep_folder": f"{U}/Fotos",
                                                 "remove_folder": f"{U}/Sicherung"})
    check("mass rule preview lists files from Sicherung only",
          pv["remove"] and all(f["path"].startswith(f"{U}/Sicherung/") for f in pv["remove"]), str(len(pv["remove"])))
    r = req("POST", "/api/dupes/rule/apply", {"threshold": 6, "mode": "all", "keep_folder": f"{U}/Fotos",
                                              "remove_folder": f"{U}/Sicherung"})
    check("mass rule in dry run only plans", r["dry_run"] and len(r["plan"]) == len(pv["remove"]))
    req("PUT", "/api/prefs", {"dry_run": False})

    # ---- deselect -> vanishes, actions refused
    req("POST", "/api/folders/toggle", {"path": f"{U}/Sicherung"})
    st = req("GET", "/api/stats")
    check("deselected folder vanishes from views", st["images"] == n_fotos, str(st["images"]))
    some = req("GET", "/api/files?folder=" + urllib.request.quote(f"{U}/Sicherung/Dropbox"))["items"]
    check("deselected folder: no files listed", some == [])
    r = req("POST", "/api/actions/remove", {"ids": [cand["id"]]})
    check("action on deselected folder refused", not r["done"] and r["errors"], str(r["errors"][:1]))
    consistent("backup deselected")
    req("POST", "/api/folders/toggle", {"path": f"{U}/Sicherung"})

    # ---- pause / resume / cancel / restart
    req("POST", "/api/folders/toggle", {"path": f"{U}/Bilder"})
    req("PUT", "/api/prefs", {"workers": 1, "read_limit_mb_s": 0})
    sh(APP, "true")
    # make scan slow: re-scan everything by touching nothing; use Bilder (30 small files) + limit
    req("PUT", "/api/prefs", {"read_limit_mb_s": 0})
    req("POST", "/api/scan/start")
    time.sleep(0.5)
    req("POST", "/api/jobs/control", {"action": "pause"})
    time.sleep(3)
    j1 = req("GET", "/api/jobs/current")["job"]
    paused_ok = j1["status"] == "paused" or j1["status"] == "done"
    check("pause works (or job already finished)", paused_ok, f"{j1['status']} {j1['done']}/{j1['total']}")
    if j1["status"] == "paused":
        d1 = j1["done"]
        time.sleep(3)
        check("paused job makes no progress", req("GET", "/api/jobs/current")["job"]["done"] == d1)
        req("POST", "/api/jobs/control", {"action": "resume"})
        j = wait_job()
        check("resume finishes the scan", j["status"] == "done", f"{j['done']}/{j['total']}")

    # restart test: worker restart marks job interrupted, nothing auto-starts
    req("POST", "/api/scan/start")
    subprocess.run(["docker", "restart", "-t", "5", WORKER], capture_output=True)
    time.sleep(4)
    j = req("GET", "/api/jobs/current")["job"]
    check("after worker restart nothing runs by itself", j["status"] in ("interrupted", "done"), j["status"])

    # real interruption: forget Dropbox in the index, scan slowly, restart worker mid-scan
    sh(APP, "python -c \"import sqlite3; c=sqlite3.connect('/data/index/index.db'); "
            "c.execute(\\\"DELETE FROM files WHERE folder LIKE '%/Sicherung/Dropbox'\\\"); c.commit()\"")
    req("PUT", "/api/prefs", {"workers": 1, "read_limit_mb_s": 2})
    req("POST", "/api/scan/start")
    t0 = time.time()
    while time.time() - t0 < 120:
        j = req("GET", "/api/jobs/current")["job"]
        if j["status"] == "running" and j["total"] and j["done"] >= 5:
            break
        time.sleep(1)
    subprocess.run(["docker", "restart", "-t", "5", WORKER], capture_output=True)
    time.sleep(5)
    j = req("GET", "/api/jobs/current")["job"]
    done_before, total_before = j["done"], j["total"]
    check("worker restart mid-scan -> job 'interrupted', nothing restarts by itself",
          j["status"] == "interrupted" and 0 < done_before < total_before, f"{j['status']} {done_before}/{total_before}")
    time.sleep(3)
    check("still nothing running after restart", req("GET", "/api/jobs/current")["job"]["status"] == "interrupted")
    req("PUT", "/api/prefs", {"read_limit_mb_s": 0, "workers": 4})
    req("POST", "/api/scan/start")
    j = wait_job()
    check("resuming scans only the remaining files", j["status"] == "done" and j["total"] <= total_before - done_before + 2,
          f"remaining={total_before - done_before} now total={j['total']}")

    # ---- purge (double confirmation)
    req("POST", "/api/cleanup/purge", {"paths": [CLEAN], "confirm": "nein"}, expect=400)
    check("purge requires typed confirmation", True)
    r = req("POST", "/api/actions/remove", {"ids": [victim["id"]]})
    req("PUT", "/api/prefs", {"dry_run": True})
    r = req("POST", "/api/cleanup/purge", {"paths": [CLEAN], "confirm": "LÖSCHEN"})
    check("purge dry run lists folder", r["dry_run"] and r["plan"][0]["path"] == CLEAN)
    req("PUT", "/api/prefs", {"dry_run": False})
    # the test library is reused across runs: stash the date folder so the purge
    # does not consume test images for good (restored right after the check)
    sh(APP, f'rm -rf /tmp/ks-stash && cp -a "/library/{CLEAN}" /tmp/ks-stash')
    r = req("POST", "/api/cleanup/purge", {"paths": [CLEAN], "confirm": "LÖSCHEN"})
    check("purge deletes date folder", stat(CLEAN) == "" and r["purged"])
    sh(APP, f'cd /tmp/ks-stash && find . -type f | while read -r f; do t="/library/{U}/${{f#./}}"; '
            f'[ -e "$t" ] || {{ mkdir -p "$(dirname "$t")"; cp -a "$f" "$t"; }}; done; rm -rf /tmp/ks-stash')
    occ = req("GET", "/api/occ")
    check("occ after purge: only existing folders (parent of the purged one)",
          CLEAN not in occ["paths"] and all(stat(p) != "" for p in occ["paths"]), str(occ["paths"]))
    req("PUT", "/api/prefs", {"dry_run": True, "workers": 4})

    # ---- export
    raw = opener.open(urllib.request.Request(URL + "/api/actions/export.csv")).read().decode("utf-8-sig")
    check("CSV export contains actions", raw.count("\n") > 5 and "quelle" in raw.splitlines()[0])

    # ---- account: change password, reset via command, brute force brake
    old_token = session_cookie()
    new_pw = PASS + "-neu"
    code, _, out = raw_post("/api/account/password", {"current": PASS + "x", "password": new_pw, "password2": new_pw}, use_jar=True)
    check("password change needs the current password", code == 400, f"{code} {out}")
    code, _, out = raw_post("/api/account/password", {"current": PASS, "password": "kurz", "password2": "kurz"}, use_jar=True)
    check("password change enforces minimum length", code == 400, f"{code} {out}")
    other_code, _, _ = raw_post("/api/login", {"username": USER, "password": PASS})   # a second "browser"
    _, ohdr, _ = raw_post("/api/login", {"username": USER, "password": PASS})
    other = ohdr.get("set-cookie", "").split(";")[0].split("=", 1)[-1]
    code, _, out = raw_post("/api/account/password", {"current": PASS, "password": new_pw, "password2": new_pw}, use_jar=True)
    check("password changed", code == 200, f"{code} {out}")
    check("this browser stays logged in", req("GET", "/api/me")["user"] == USER and session_cookie() != old_token)
    check("other sessions are logged out", as_cookie(other, "GET", "/api/me") == 401)
    code, _, _ = raw_post("/api/login", {"username": USER, "password": PASS})
    check("old password no longer works", code == 401)
    code, _, _ = raw_post("/api/login", {"username": USER, "password": new_pw})
    check("new password works", code == 200)

    reset_pw = PASS + "-reset"
    p = subprocess.run(["docker", "exec", "-i", APP, "python", "-m", "koalasift.auth", "reset-password", "--stdin"],
                       input=f"{reset_pw}\n{reset_pw}\n", capture_output=True, text=True)
    check("reset via command in the container", p.returncode == 0 and "geändert" in p.stdout, p.stdout + p.stderr)
    check("reset logs out existing sessions", req("GET", "/api/me", expect=None) == {"detail": "login required", "setup": False})
    meta = sh(APP, "stat -c %u:%g:%a /data/state/auth.json")
    check("auth.json still owned by service user after reset (command ran as root)", meta == "33:0:600", meta)
    code, _, _ = raw_post("/api/login", {"username": USER, "password": new_pw})
    check("password before reset no longer works", code == 401)
    code, _, _ = raw_post("/api/login", {"username": USER, "password": reset_pw}, use_jar=True)
    check("login with reset password works", code == 200)
    p = subprocess.run(["docker", "exec", APP, "python", "-m", "koalasift.auth", "remove-user"], capture_output=True, text=True)
    check("remove-user command: setup page is back", p.returncode == 0 and req("GET", "/api/setup")["needed"] is True, p.stdout + p.stderr)
    code, _, _ = raw_post("/api/setup", {"username": USER, "password": PASS, "password2": PASS}, use_jar=True)
    check("setup works again after remove-user (index and decisions kept)", code == 200 and req("GET", "/api/stats")["images"] > 0)
    # the first-start tour is tested in ui_help; the other browser tests start without it
    req("PUT", "/api/prefs", {"tour_done": True})

    # brute force brake: 10 failures per IP within 5 minutes (keep this last)
    codes = [raw_post("/api/login", {"username": USER, "password": f"falsch{i}"})[0] for i in range(10)]
    check("failed logins answer 401", set(codes) <= {401, 429} and codes.count(401) >= 8, str(codes))
    code, _, out = raw_post("/api/login", {"username": USER, "password": PASS})
    check("after 10 failures even the right password is braked (429)", code == 429, f"{code} {out}")

    failed = [r for r in results if not r[1]]
    print(f"\n{len(results) - len(failed)}/{len(results)} checks passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
