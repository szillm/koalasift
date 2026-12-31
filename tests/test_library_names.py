#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Plain checks (no server) for the curated library: names safe for NTFS / exFAT / TVs,
folder templates, the main-person rule. Run: python3 tests/test_library_names.py"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))
os.environ.setdefault("KS_DATA_DIR", "/tmp/koalasift-test-names")
from koalasift import library as L  # noqa: E402
from koalasift.i18n import render  # noqa: E402

results = []


def check(name, cond, detail=""):
    results.append(cond)
    print(("PASS " if cond else "FAIL ") + name + (f"  [{detail}]" if detail and not cond else ""))


check("' · ' becomes ' - '", L.clean_name("2023-05-12 Lissabon · Strand") == "2023-05-12 Lissabon - Strand", L.clean_name("2023-05-12 Lissabon · Strand"))
check("reserved characters replaced", L.clean_name('a<b>c:d"e/f\\g|h?i*j') == "a-b-c-d-e-f-g-h-i-j", L.clean_name('a<b>c:d"e/f\\g|h?i*j'))
check("no trailing dots or spaces", L.clean_name("Ende. . ") == "Ende")
check("device names get a prefix", L.clean_name("CON") == "_CON" and L.clean_name("aux.txt") == "_aux.txt")
long = L.clean_name("x" * 300 + ".jpg")
check("long names cut, extension kept", len(long) <= 100 and long.endswith(".jpg"), str(len(long)))
check("control characters removed", "\x07" not in L.clean_name("a\x07b"))
check("template: empty segments dropped", L.render("{year}/{date} {event}/{person}", {"year": "2023", "date": "2023-05-12", "event": "", "person": ""}) == "2023/2023-05-12")
check("template: event title cleaned", L.render("{year}/{date} {event}", {"year": "2023", "date": "2023-05-12", "event": "Lissabon · Strand"}) == "2023/2023-05-12 Lissabon - Strand")
try:
    L.check_template("{year}/{nope}")
    check("unknown placeholder refused", False)
except L.LibraryError:
    check("unknown placeholder refused", True)
persons = {1: {"name": "Anna", "main": 0}, 2: {"name": "Ben", "main": 1}, 3: {"name": "Cem", "main": 0}, 4: {"name": None, "main": 0}}
check("one person: that person's folder", L.person_folder([1], persons) == "Anna")
check("several persons, one main person: main person's folder", L.person_folder([1, 2, 3], persons) == "Ben")
several = render(L.person_folder([1, 3], persons))
check("several persons without main person: 'Mehrere Personen' / 'Several persons'", several in ("Mehrere Personen", "Several persons"), several)
check("unnamed persons only: no person folder", L.person_folder([4], persons) == "")
check("no persons: no person folder", L.person_folder([], persons) == "")
persons[3]["main"] = 1
check("two main persons in one picture: 'several persons' (never two folders)",
      render(L.person_folder([2, 3], persons)) in ("Mehrere Personen", "Several persons"))
failed = results.count(False)
print(f"\n{len(results) - failed}/{len(results)} checks passed")
sys.exit(1 if failed else 0)
