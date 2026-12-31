#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Capture date repair on the TEST instance, synthetic pictures only. Run after e2e_test.

Synthetic JPEGs next to a scanned test picture: a WhatsApp name without EXIF date (missing), a
Signal name with a far-off EXIF date (mismatch), EXIF dates in the future and in 1980, and a
series of one camera. Checked: detection per kind, the date from the name (day-only names
keep 12:00), confirmation required, the correction shows in the catalog, the content of the
originals never changes (hash), the modification time of the original only with the option
(or not at all in a dry run), journal entry "redate" and undo, time shift of a series, set by
hand, invalid values refused. Everything is undone and the files removed at the end.

  KS_URL=http://<ip>:8766 KS_PASS=<pw> python3 tests/e2e_dates.py
"""
import os
import sys
import urllib.parse

sys.path.insert(0, os.path.dirname(__file__))
import e2e_test as E  # noqa: E402

check, req, sh = E.check, E.req, E.sh
FILES = {"wa": "IMG-20210314-WA0001.jpg", "signal": "signal-2022-07-01-10-20-30-111.jpg",
         "future": "DATETEST_future.jpg", "old": "DATETEST_old.jpg",
         "s1": "DATETEST_series1.jpg", "s2": "DATETEST_series2.jpg"}

MAKE = r'''
import sys
import numpy as np
from PIL import Image
folder = sys.argv[1]
rng = np.random.default_rng(3)
def save(name, date=None, make="DateCam"):
    arr = rng.integers(0, 255, (300, 400, 3), dtype=np.uint8)
    img = Image.fromarray(arr)
    ex = Image.Exif()
    if make:
        ex[0x010F] = make
        ex[0x0110] = "Synthetic D"
    if date:
        ex.get_ifd(0x8769)[0x9003] = date
    img.save(f"{folder}/{name}", quality=90, exif=ex.tobytes())
save("IMG-20210314-WA0001.jpg", None, None)
save("signal-2022-07-01-10-20-30-111.jpg", "2019:01:01 08:00:00", None)
save("DATETEST_future.jpg", "2035:01:01 10:00:00")
save("DATETEST_old.jpg", "1980:01:01 00:00:00")
save("DATETEST_series1.jpg", "2020:06:01 10:00:00")
save("DATETEST_series2.jpg", "2020:06:01 10:05:00")
'''


def scan():
    req("POST", "/api/scan/start", {})
    return E.wait_job()


def main():
    code, _, _ = E.raw_post("/api/login", {"username": E.USER, "password": E.PASS}, use_jar=True)
    check("login", code == 200)
    folder = None
    try:
        folder = run()
    finally:
        fixed = req("GET", "/api/dates?kind=fixed&limit=5000")["items"]
        ids = [f["id"] for f in fixed if "DATETEST_" in f["path"] or f["name"] in FILES.values()]
        if ids:
            req("POST", "/api/dates/undo", {"ids": ids})
        if folder:
            sh(E.APP, "rm -f " + " ".join(f'"/library/{folder}/{n}"' for n in FILES.values()))
            scan()
    failed = [r for r in E.results if not r[1]]
    print(f"\n{len(E.results) - len(failed)}/{len(E.results)} checks passed")
    sys.exit(1 if failed else 0)


def by_name(items):
    return {i["name"]: i for i in items}


def mdate(rel):
    return sh(E.APP, f'date -r "/library/{rel}" "+%Y-%m-%d %H:%M:%S"')


def run():
    src = next(f for f in req("GET", "/api/review?unreviewed=0&limit=400")["items"]
               if f.get("media", "image") == "image" and f["path"].lower().endswith(".jpg") and f.get("integrity") == "ok")
    folder = src["path"].rsplit("/", 1)[0]
    sh(E.APP, f"cat > /tmp/ks_datetest.py <<'PYEOF'\n{MAKE}\nPYEOF\n"
              f'python /tmp/ks_datetest.py "/library/{folder}" && chown --reference="/library/{src["path"]}" '
              + " ".join(f'"/library/{folder}/{n}"' for n in FILES.values())
              + " && touch -d '2024-01-02 03:04:05' " + " ".join(f'"/library/{folder}/{n}"' for n in FILES.values())
              + " && rm -f /tmp/ks_datetest.py")
    j = scan()
    check("scan done", j["status"] == "done", str(j.get("message")))
    rel = {k: f"{folder}/{n}" for k, n in FILES.items()}
    sha_before = {k: E.sha(r) for k, r in rel.items()}

    # ---- detection
    miss = by_name(req("GET", "/api/dates?kind=missing&limit=5000")["items"])
    wa = miss.get(FILES["wa"])
    check("missing date found", wa is not None, str(list(miss)[:5]))
    check("date in the WhatsApp name recognised (day only)", wa and wa["name_date"]["pattern"] == "whatsapp"
          and wa["name_date"]["day_only"] is True and wa["name_date"]["date"].startswith("2021-03-14"), str(wa and wa["name_date"]))
    mm = by_name(req("GET", "/api/dates?kind=mismatch&limit=5000")["items"])
    sg = mm.get(FILES["signal"])
    check("EXIF and file name differ: mismatch", sg is not None and sg["name_date"]["pattern"] == "signal", str(list(mm)[:5]))
    fu = by_name(req("GET", "/api/dates?kind=future&limit=5000")["items"])
    check("date in the future found", FILES["future"] in fu)
    od = by_name(req("GET", "/api/dates?kind=old&limit=5000")["items"])
    check("date before 1990 found", FILES["old"] in od)
    r = req("GET", "/api/dates?kind=missing")
    check("counts per kind", all(r["counts"][k] >= 1 for k in ("missing", "mismatch", "future", "old")), str(r["counts"]))
    check("writable flag for cleanup sources", wa and wa["writable"] is True, str(wa and wa.get("writable")))

    # ---- preview, confirmation
    ids = [wa["id"], sg["id"]]
    pv = req("POST", "/api/dates/preview", {"ids": ids, "op": "name"})
    after = {c["name"]: c["after"] for c in pv["changes"]}
    check("preview: WhatsApp day-only -> 12:00", after.get(FILES["wa"]) == "2021-03-14T12:00:00", str(after))
    check("preview: Signal with time", after.get(FILES["signal"]) == "2022-07-01T10:20:30", str(after))
    check("preview: before = current dates", {c["name"]: c["before"] for c in pv["changes"]}.get(FILES["signal"]) == "2019-01-01T08:00:00")
    check("preview changes nothing", req("GET", "/api/dates?kind=fixed")["counts"]["fixed"] == 0
          or not any(f["name"] in after for f in req("GET", "/api/dates?kind=fixed")["items"]))
    req("POST", "/api/dates/apply", {"ids": ids, "op": "name"}, expect=400)
    check("without confirmation nothing is saved", FILES["wa"] in by_name(req("GET", "/api/dates?kind=missing&limit=5000")["items"]))

    # ---- apply: database + modification time of the originals
    prefs = req("GET", "/api/prefs")
    m_before = mdate(rel["wa"])
    a = req("POST", "/api/dates/apply", {"ids": ids, "op": "name", "write_original": True, "confirm": True})
    check("saved", a["saved"] == 2, str(a))
    if prefs["dry_run"]:
        check("dry run: originals not touched", a["written"] == 0 and a["would_write"] == 2 and mdate(rel["wa"]) == m_before, str(a))
    else:
        check("modification time of the originals set", a["written"] == 2 and mdate(rel["wa"]) == "2021-03-14 12:00:00"
              and mdate(rel["signal"]) == "2022-07-01 10:20:30", str((a, mdate(rel["wa"]))))
        acts = req("GET", "/api/actions?limit=50")["items"]
        check("journal: 'redate' entries", sum(1 for x in acts if x.get("kind") == "redate" and x.get("src") in (rel["wa"], rel["signal"])) == 2)
    check("content of the originals unchanged (hash)", E.sha(rel["wa"]) == sha_before["wa"] and E.sha(rel["signal"]) == sha_before["signal"])
    fx = by_name(req("GET", "/api/dates?kind=fixed&limit=5000")["items"])
    check("corrected dates in the catalog", fx.get(FILES["wa"], {}).get("taken_at") == "2021-03-14T12:00:00"
          and fx.get(FILES["signal"], {}).get("taken_at") == "2022-07-01T10:20:30", str({k: v.get("taken_at") for k, v in fx.items()}))
    check("read date kept", fx.get(FILES["signal"], {}).get("taken_orig") == "2019-01-01T08:00:00" and fx.get(FILES["wa"], {}).get("date_fixed") == "name")
    check("no longer listed as missing / mismatch", FILES["wa"] not in by_name(req("GET", "/api/dates?kind=missing&limit=5000")["items"])
          and FILES["signal"] not in by_name(req("GET", "/api/dates?kind=mismatch&limit=5000")["items"]))
    rv = {f["path"]: f for f in req("GET", "/api/review?unreviewed=0&limit=5000")["items"]}
    check("review mode shows the corrected date", rv.get(rel["wa"], {}).get("taken_at") == "2021-03-14T12:00:00")
    j = scan()
    check("rescan: no re-analysis because of the own change", j["status"] == "done" and fx.get(FILES["wa"]) is not None
          and by_name(req("GET", "/api/dates?kind=fixed&limit=5000")["items"]).get(FILES["wa"], {}).get("taken_at") == "2021-03-14T12:00:00",
          str(j.get("message")))

    # ---- undo
    u = req("POST", "/api/dates/undo", {"ids": ids})
    check("undo", u["undone"] == 2 and not u["errors"], str(u))
    check("undo: modification time back", mdate(rel["wa"]) == m_before, mdate(rel["wa"]))
    check("undo: read date counts again", FILES["wa"] in by_name(req("GET", "/api/dates?kind=missing&limit=5000")["items"]))

    # ---- time shift of a series (database only)
    cams = req("GET", "/api/dates?kind=all&limit=1")["cameras"]
    camname = next((c["name"] for c in cams if c["name"].startswith("DateCam")), "DateCam")
    allr = req("GET", "/api/dates?kind=all&camera=" + urllib.parse.quote(camname) + "&limit=5000")
    series = by_name(allr["items"])
    check("filter by camera for a series", {FILES["s1"], FILES["s2"]} <= set(series) and any(c["name"] == camname for c in allr["cameras"]),
          str(list(series)[:6]))
    if not {FILES["s1"], FILES["s2"]} <= set(series):
        return folder
    sids = [series[FILES["s1"]]["id"], series[FILES["s2"]]["id"]]
    m_s1 = mdate(rel["s1"])
    pv = req("POST", "/api/dates/preview", {"ids": sids, "op": "shift", "delta_s": -3600})
    check("shift preview: one hour back", sorted(c["after"] for c in pv["changes"]) == ["2020-06-01T09:00:00", "2020-06-01T09:05:00"],
          str([c["after"] for c in pv["changes"]]))
    a = req("POST", "/api/dates/apply", {"ids": sids, "op": "shift", "delta_s": -3600, "confirm": True})
    check("shift applied (database only)", a["saved"] == 2 and a["written"] == 0 and mdate(rel["s1"]) == m_s1, str(a))
    # ---- set by hand, invalid values
    oid = od[FILES["old"]]["id"]
    req("POST", "/api/dates/preview", {"ids": [oid], "op": "set", "value": "1970-01-01T00:00:00"}, expect=400)
    req("POST", "/api/dates/preview", {"ids": [oid], "op": "set", "value": "nonsense"}, expect=400)
    req("POST", "/api/dates/preview", {"ids": [oid], "op": "magic"}, expect=400)
    a = req("POST", "/api/dates/apply", {"ids": [oid], "op": "set", "value": "2018-02-03T04:05:06", "confirm": True})
    check("set by hand", a["saved"] == 1 and by_name(req("GET", "/api/dates?kind=fixed&limit=5000")["items"]).get(FILES["old"], {}).get("taken_at")
          == "2018-02-03T04:05:06")
    pv = req("POST", "/api/dates/preview", {"ids": [wa["id"]], "op": "shift", "delta_s": 60})
    check("shift without a date: skipped with a reason", pv["total"] == 0 and pv["n_skipped"] == 1 and pv["skipped"][0]["why"], str(pv))
    check("content never changed", all(E.sha(r) == sha_before[k] for k, r in rel.items()))
    return folder


if __name__ == "__main__":
    main()
