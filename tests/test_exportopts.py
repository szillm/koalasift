#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Export options without a server (runs in the image: PIL, pillow-heif): ready-made choices, validation,
which files are re-encoded, names, and the written copies (size, GPS, metadata, date fix).

  python3 tests/test_exportopts.py
"""
import os
import sys
import tempfile

os.environ.setdefault("KS_SECRET_KEY", "test-secret-" + "x" * 20)
os.environ.setdefault("KS_DATA_DIR", tempfile.mkdtemp(prefix="ks-test-"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))

from PIL import Image  # noqa: E402
from koalasift import exportopts as EO  # noqa: E402

results = []


def check(name, cond, detail=""):
    results.append((name, bool(cond)))
    print(("PASS " if cond else "FAIL ") + name + (f"  ({detail})" if detail and not cond else ""), flush=True)


N = EO.normalize
check("default: original", N(None)["preset"] == "original" and EO.is_original(N(None)))
check("preset share", N({"preset": "share"})["max_edge"] == 1920 and N({"preset": "share"})["strip_gps"])
check("preset frame", N({"preset": "frame"})["max_edge"] == 3840 and N({"preset": "frame"})["heic_jpeg"])
for bad in ({"preset": "x"}, {"preset": "custom", "max_edge": 1000}, {"preset": "custom", "quality": "a"}):
    try:
        N(bad)
        check(f"refused {bad}", False)
    except EO.OptionsError:
        check(f"refused {bad}", True)
check("quality clamped", N({"preset": "custom", "quality": 5})["quality"] == 50)
check("strip all implies GPS", N({"preset": "custom", "strip_all": True})["strip_gps"])
check("bad stored JSON falls back", EO.parse("{oops")["preset"] == "original")

share = N({"preset": "share"})
jpg_gps = {"format": "JPEG", "media": "image", "width": 4000, "height": 3000, "has_gps": True, "size": 4_000_000}
small = {"format": "JPEG", "media": "image", "width": 800, "height": 600, "has_gps": False, "size": 100_000}
heic = {"format": "HEIF", "media": "image", "width": 4032, "height": 3024, "size": 2_000_000}
video = {"format": "MP4", "media": "video", "size": 9_000_000}
raw = {"format": "DNG", "media": "image", "width": 6000, "height": 4000, "size": 20_000_000}
check("big JPEG with GPS: re-encoded", EO.needs(jpg_gps, share))
check("small JPEG without GPS: byte copy", not EO.needs(small, share) and not EO.skipped(small, share))
check("HEIC with conversion: re-encoded, .jpg", EO.needs(heic, share) and EO.out_name("IMG_1.HEIC", heic, share) == "IMG_1.jpg")
check("HEIC without conversion: copied unchanged", not EO.needs(heic, N({"preset": "custom", "max_edge": 1920}))
      and EO.skipped(heic, N({"preset": "custom", "max_edge": 1920})))
check("video: never re-encoded, counted as unchanged", not EO.needs(video, share) and EO.skipped(video, share))
check("RAW: unchanged", not EO.needs(raw, share) and EO.skipped(raw, share))
check("original options: nothing", not EO.needs(jpg_gps, N(None)) and not EO.skipped(video, N(None)))
check("estimate smaller", EO.estimate(jpg_gps, share) < jpg_gps["size"])

d = tempfile.mkdtemp(prefix="ks-eo-")
src = os.path.join(d, "src.jpg")
img = Image.new("RGB", (4000, 3000), (120, 80, 40))
ex = Image.Exif()
ex[0x010F] = "TestCam"
ex[0x0112] = 6
ex.get_ifd(0x8769)[0x9003] = "2021:05:06 07:08:09"
gps = ex.get_ifd(0x8825)
gps[1] = "N"
gps[2] = (46.0, 30.0, 0.0)
img.save(src, quality=90, exif=ex.tobytes())
raw_src = open(src, "rb").read()


def info(p):
    with Image.open(p) as im:
        e = im.getexif()
        return {"size": im.size, "fmt": im.format, "gps": bool(e.get_ifd(0x8825)), "make": e.get(0x010F),
                "orient": e.get(0x0112), "date": e.get_ifd(0x8769).get(0x9003)}


f = {**jpg_gps}
EO.write(src, os.path.join(d, "a/share.jpg"), f, share, None, None)
i = info(os.path.join(d, "a/share.jpg"))
check("share: long edge 1920", max(i["size"]) == 1920 and i["fmt"] == "JPEG", str(i))
check("share: GPS removed, camera and orientation kept", not i["gps"] and i["make"] == "TestCam" and i["orient"] == 6, str(i))
allo = N({"preset": "custom", "strip_all": True})
EO.write(src, os.path.join(d, "a/all.jpg"), f, allo, None, None)
i = info(os.path.join(d, "a/all.jpg"))
check("strip all: only date and orientation", not i["gps"] and i["make"] is None and i["orient"] == 6
      and i["date"] == "2021:05:06 07:08:09", str(i))
fixed = {**f, "date_fixed": "shift", "taken_at": "2020-01-02T03:04:05"}
EO.write(src, os.path.join(d, "a/fixed.jpg"), fixed, share, None, None)
i = info(os.path.join(d, "a/fixed.jpg"))
check("corrected date in the re-encoded copy", i["date"] == "2020:01:02 03:04:05", str(i))
import time  # noqa: E402
check("corrected date as modification time", time.strftime("%Y-%m-%d", time.localtime(os.stat(os.path.join(d, "a/fixed.jpg")).st_mtime)) == "2020-01-02")
sm = {**small}
got = EO.write(src, os.path.join(d, "a/byte.jpg"), sm, share, None, None)
check("no option needed: bit-identical copy", open(os.path.join(d, "a/byte.jpg"), "rb").read() == raw_src)
try:
    EO.write(src, os.path.join(d, "a/byte.jpg"), sm, share, None, None)
    check("never overwrites", False)
except FileExistsError:
    check("never overwrites", True)
check("original untouched", open(src, "rb").read() == raw_src)
try:
    import pillow_heif
    pillow_heif.register_heif_opener()
    hsrc = os.path.join(d, "x.heic")
    Image.new("RGB", (3000, 2000), (10, 200, 30)).save(hsrc)
    EO.write(hsrc, os.path.join(d, "a/x.jpg"), {**heic, "width": 3000, "height": 2000}, share, None, None)
    i = info(os.path.join(d, "a/x.jpg"))
    check("HEIC converted to JPEG and resized", i["fmt"] == "JPEG" and max(i["size"]) == 1920, str(i))
except ImportError:
    check("HEIC conversion (pillow-heif missing: skipped)", True)

failed = [r for r in results if not r[1]]
print(f"\n{len(results) - len(failed)}/{len(results)} checks passed")
sys.exit(1 if failed else 0)
