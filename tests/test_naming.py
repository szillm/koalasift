#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Plain checks (no server) for the export naming: all ready-made patterns, own templates with English and
German placeholders, numbering by order or date, start value and digits, date formats,
separators, lower case extension, missing capture date (marked modification date or original
name), names safe for NTFS / exFAT / FAT32, length limit, companions, conflicts.
Run: python3 tests/test_naming.py"""
import datetime
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))
os.environ.setdefault("KS_DATA_DIR", "/tmp/koalasift-test-naming")
from koalasift import naming as N  # noqa: E402

results = []


def check(name, cond, detail=""):
    results.append(cond)
    print(("PASS " if cond else "FAIL ") + name + (f"  [{detail}]" if detail and not cond else ""))


F = {"id": 1, "name": "IMG_4711.JPG", "taken_at": "2023-05-12 14:32:10", "make": "Canon", "model": "EOS 80D", "mtime": 0}
CTX = {"album": "Urlaub Lissabon", "event": "Lissabon", "place": "Lisboa", "person": "Anna"}


def nm(f=F, nr=1, ctx=CTX, **cfg):
    return N.name(f, N.normalize(cfg), nr, ctx)


check("default: original name unchanged", nm() == "IMG_4711.JPG", nm())
check("preset number + original: 001_IMG_4711.JPG", nm(preset="nr_original") == "001_IMG_4711.JPG", nm(preset="nr_original"))
check("preset date + time + original", nm(preset="datetime_original") == "2023-05-12_14-32-10_IMG_4711.JPG", nm(preset="datetime_original"))
check("preset date + time only", nm(preset="datetime") == "2023-05-12_14-32-10.JPG", nm(preset="datetime"))
check("preset album + number: Urlaub-Lissabon_001", nm(preset="album_nr") == "Urlaub-Lissabon_001.JPG", nm(preset="album_nr"))
check("preset number + date: 001_2023-05-12", nm(preset="nr_date") == "001_2023-05-12.JPG", nm(preset="nr_date"))
check("lower case extension", nm(preset="nr_original", lower_ext=True) == "001_IMG_4711.jpg")
check("digits 2 and 4", nm(preset="nr_original", digits=2, nr=7) == "07_IMG_4711.JPG" and nm(preset="nr_original", digits=4, nr=7) == "0007_IMG_4711.JPG")
check("date format DD-MM-YYYY (no dots: file systems)", nm(preset="nr_date", date_fmt="dmy") == "001_12-05-2023.JPG", nm(preset="nr_date", date_fmt="dmy"))
check("date format YYYYMMDD", nm(preset="nr_date", date_fmt="compact") == "001_20230512.JPG")
check("separator '-' and ' '", nm(preset="nr_date", sep="-") == "001-2023-05-12.JPG" and nm(preset="nr_date", sep=" ") == "001 2023-05-12.JPG")
c = nm(preset="custom", template="{Jahr}-{Monat}-{Tag} {Ereignis} {Ort} {Person} {Kamera} {Nr}")
check("own template with German placeholders", c == "2023-05-12 Lissabon Lisboa Anna Canon EOS 80D 001.JPG", c)
c = nm(preset="custom", template="{year}{month}{day}_{album}_{original}")
check("own template with English placeholders", c == "20230512_Urlaub-Lissabon_IMG_4711.JPG", c)
for bad in ("{nope}_{nr}", "plain text", "{year}/{nr}"):
    try:
        N.normalize({"preset": "custom", "template": bad})
        check(f"bad template refused: {bad}", False)
    except N.NamingError:
        check(f"bad template refused: {bad}", True)
for k, v in (("preset", "x"), ("sep", "."), ("date_fmt", "dd.mm.yyyy"), ("numbering", "random"), ("no_date", "x")):
    try:
        N.normalize({k: v})
        check(f"bad value refused: {k}={v}", False)
    except N.NamingError:
        check(f"bad value refused: {k}={v}", True)

# missing capture date
nd = {"id": 2, "name": "scan 01.png", "taken_at": None, "mtime": datetime.datetime(2020, 1, 2, 3, 4, 5).timestamp()}
c = nm(nd, preset="datetime_original")
check("no capture date: modification date, marked 'mod-'", c == "mod-2020-01-02_03-04-05_scan 01.png", c)
check("no capture date: original name when chosen", nm(nd, preset="datetime_original", no_date="original") == "scan 01.png")
check("no capture date: number patterns unaffected", nm(nd, preset="nr_original", no_date="original") == "001_scan 01.png")
nothing = {"id": 3, "name": "x.jpg"}
check("no date at all: no empty separators left", nm(nothing, preset="nr_date") == "001.jpg", nm(nothing, preset="nr_date"))

# special characters and length
sp = {"id": 4, "name": "IMG.jpg", "taken_at": "2023-05-12 14:32:10"}
c = nm(sp, preset="custom", template="{album}_{nr}", ctx={"album": 'Ur:laub <"Lissabon"> | 50% * ?'})
check("reserved characters cleaned (NTFS/exFAT/FAT32)", not any(ch in c for ch in '<>:"/\\|?*'), c)
check("device names get a prefix", N.clean("CON.jpg") == "_CON.jpg" and N.clean("lpt1") == "_lpt1")
long = nm(sp, preset="custom", template="{album}_{nr}", ctx={"album": "x" * 400})
check("length limited, extension kept", len(long) <= N.MAX_LEN and long.endswith(".jpg"), str(len(long)))
check("no trailing dots or spaces", N.clean("Ende. . .jpg ") == "Ende. . .jpg" and N.clean("Ende. ") == "Ende")

# numbering by order or by date
files = [{"id": 10, "name": "c.jpg", "taken_at": "2023-01-03 10:00:00"}, {"id": 11, "name": "a.jpg", "taken_at": "2023-01-01 10:00:00"},
         {"id": 12, "name": "n.jpg"}, {"id": 13, "name": "b.jpg", "taken_at": "2023-01-02 10:00:00"}]
o = N.numbers(files, N.normalize({"numbering": "order", "start": 5}))
d = N.numbers(files, N.normalize({"numbering": "date"}))
check("numbering by album order, start value", [o[i] for i in (10, 11, 12, 13)] == [5, 6, 7, 8], str(o))
check("numbering by capture date (no date last)", [d[i] for i in (11, 13, 10, 12)] == [1, 2, 3, 4], str(d))

# companions and conflicts
check("live photo video gets the new stem", N.companion_rel("IMG_1.HEIC", "f/IMG_1.MOV", "Alb/001_IMG_1.HEIC") == "Alb/001_IMG_1.MOV")
check("sidecar IMG_1.xmp gets the new stem", N.companion_rel("IMG_1.HEIC", "f/IMG_1.xmp", "Alb/001_IMG_1.HEIC") == "Alb/001_IMG_1.xmp")
check("sidecar IMG_1.HEIC.aae gets the new full name", N.companion_rel("IMG_1.HEIC", "f/IMG_1.HEIC.aae", "Alb/001_IMG_1.HEIC") == "Alb/001_IMG_1.HEIC.aae")
taken = {"alb/001.jpg", "alb/001 (2).jpg"}
check("conflict: ' (3)' when ' (2)' is taken too (case-insensitive)", N.unique("Alb/001.jpg", taken) == "Alb/001 (3).jpg")
check("is_original: default naming", N.is_original(None) and N.is_original({"preset": "original"}) and not N.is_original({"preset": "nr_original"}))

failed = results.count(False)
print(f"\n{len(results) - failed}/{len(results)} checks passed")
sys.exit(1 if failed else 0)
