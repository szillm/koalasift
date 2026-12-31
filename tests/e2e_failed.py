#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Failed shots (suggestion category "failed") on the TEST instance, synthetic pictures only.
Run after e2e_test (library scanned).

Five synthetic camera photos (EXIF make "TestCam") are written next to a scanned test picture:
almost black, overexposed, blurred, a "finger" border and a normal sharp picture. After a scan
the first three are "certain", the finger one "suspect", the normal one not listed. The level
filter, the thresholds (prefs fail_*) and the overview count are checked; the files are removed
again at the end (scan: missing).

  KS_URL=http://<ip>:8766 KS_PASS=<pw> python3 tests/e2e_failed.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
import e2e_test as E  # noqa: E402

check, req, sh = E.check, E.req, E.sh
NAMES = {"black": "FAILTEST_black.jpg", "white": "FAILTEST_white.jpg", "blur": "FAILTEST_blur.jpg",
         "finger": "FAILTEST_finger.jpg", "good": "FAILTEST_good.jpg"}

MAKE = r'''
import sys
import numpy as np
from PIL import Image, ImageFilter
folder = sys.argv[1]
rng = np.random.default_rng(7)
W, H = 800, 600
def textured():
    y, x = np.mgrid[0:H, 0:W]
    base = (((x // 100) + (y // 100)) % 2) * 120 + 60
    return np.clip(base + rng.normal(0, 30, (H, W)), 0, 255)
def save(arr, name):
    img = Image.fromarray(np.stack([arr] * 3, -1).astype("uint8"))
    ex = Image.Exif()
    ex[0x010F] = "TestCam"
    ex[0x0110] = "Synthetic 1"
    img.save(f"{folder}/{name}", quality=92, exif=ex.tobytes())
save(np.full((H, W), 4.0) + rng.normal(0, 1, (H, W)), "FAILTEST_black.jpg")
save(np.full((H, W), 253.0), "FAILTEST_white.jpg")
blur = Image.fromarray(textured().astype("uint8")).filter(ImageFilter.GaussianBlur(40))
save(np.asarray(blur, dtype=float), "FAILTEST_blur.jpg")
f = textured()
f[:, : W // 4] = 3
save(f, "FAILTEST_finger.jpg")
save(textured(), "FAILTEST_good.jpg")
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
        req("PUT", "/api/prefs", {"fail_blur_certain": 6.0, "fail_dark_certain": 0.92})
        if folder:
            sh(E.APP, "rm -f " + " ".join(f'"/library/{folder}/{n}"' for n in NAMES.values()))
            scan()
            left = [f["path"] for f in req("GET", "/api/review?unreviewed=0")["items"] if "FAILTEST_" in f["path"]]
            check("test files removed again", not left, str(left))
    failed = [r for r in E.results if not r[1]]
    print(f"\n{len(E.results) - len(failed)}/{len(E.results)} checks passed")
    sys.exit(1 if failed else 0)


def run():
    src = next(f for f in req("GET", "/api/review?unreviewed=0&limit=400")["items"]
               if f.get("media", "image") == "image" and f["path"].lower().endswith(".jpg") and f.get("integrity") == "ok")
    folder = src["path"].rsplit("/", 1)[0]
    sh(E.APP, f"cat > /tmp/ks_failtest.py <<'PYEOF'\n{MAKE}\nPYEOF\n"
              f'python /tmp/ks_failtest.py "/library/{folder}" && chown --reference="/library/{src["path"]}" '
              + " ".join(f'"/library/{folder}/{n}"' for n in NAMES.values()) + " && rm -f /tmp/ks_failtest.py")
    j = scan()
    check("scan done", j["status"] == "done", str(j.get("message")))
    rel = {k: f"{folder}/{n}" for k, n in NAMES.items()}
    r = req("GET", "/api/suggest?cat=failed")
    by = {i["path"]: i for i in r["items"]}
    lv = {k: (by.get(p) or {}).get("level") for k, p in rel.items()}
    check("almost black: certain", lv["black"] == "certain", str(by.get(rel["black"], {}).get("reasons")))
    check("overexposed: certain", lv["white"] == "certain", str(by.get(rel["white"], {}).get("reasons")))
    check("blurred: certain", lv["blur"] == "certain", str(by.get(rel["blur"], {}).get("reasons")))
    check("finger border: suspect", lv["finger"] == "suspect", str(by.get(rel["finger"], {})))
    check("normal sharp photo is not a failed shot", lv["good"] is None, str(by.get(rel["good"], {}).get("reasons")))
    check("reasons are given", all(by[rel[k]]["reasons"] for k in ("black", "white", "blur") if rel[k] in by))
    check("counts per level", r["counts"]["failed_certain"] >= 3 and r["counts"]["failed_suspect"] >= 1
          and r["counts"]["failed"] == r["counts"]["failed_certain"] + r["counts"]["failed_suspect"], str(r["counts"]))
    c = req("GET", "/api/suggest?cat=failed&level=certain")
    check("level filter: only certain", c["items"] and all(i["level"] == "certain" for i in c["items"])
          and rel["finger"] not in {i["path"] for i in c["items"]})
    s = req("GET", "/api/suggest?cat=failed&level=suspect")
    check("level filter: only suspect", rel["finger"] in {i["path"] for i in s["items"]}
          and all(i["level"] == "suspect" for i in s["items"]))
    rv = req("GET", "/api/review?cat=failed")
    check("review mode with the category", {rel["black"], rel["white"]} <= {i["path"] for i in rv["items"]})
    # thresholds: blur certain only below 0 -> the blurred one is no longer certain
    req("PUT", "/api/prefs", {"fail_blur_certain": 0.0})
    r2 = req("GET", "/api/suggest?cat=failed")
    l2 = {i["path"]: i.get("level") for i in r2["items"]}
    check("threshold change takes effect", l2.get(rel["blur"]) != "certain", str(l2.get(rel["blur"])))
    req("PUT", "/api/prefs", {"fail_blur_certain": 6.0})
    check("thresholds are settings", req("GET", "/api/prefs")["fail_blur_certain"] == 6.0)
    # suggestions only: nothing was put into the basket
    b = req("GET", "/api/bins")
    def _items(v):
        return v if isinstance(v, list) else (v or {}).get("items", []) if isinstance(v, dict) else []
    inbin = {i.get("path") for k in ("remove", "keep") for i in _items(b.get(k))}
    check("only suggestions: nothing in the basket", not (inbin & set(rel.values())))
    return folder


if __name__ == "__main__":
    main()
