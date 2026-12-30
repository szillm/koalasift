#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Both languages complete: the English and German dictionaries (web interface and server)
have exactly the same keys and the same {placeholders}, no text is empty, and every key the
code uses literally exists. No running instance needed:

  python3 tests/test_i18n.py
"""
import json
import os
import re
import sys

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
PAIRS = {
    "web interface": "frontend/src/lib/locales/{}.json",
    "server": "backend/koalasift/locales/{}.json",
}
results = []


def check(name, cond, detail=""):
    results.append(bool(cond))
    print(("PASS " if cond else "FAIL ") + name + (f"  [{detail}]" if detail else ""))


def ph(s):
    return set(re.findall(r"\{(\w+)\}", s))


def used_keys(dirs, exts, rx):
    keys = set()
    for d in dirs:
        for dp, dn, fn in os.walk(os.path.join(ROOT, d)):
            dn[:] = [x for x in dn if x not in ("node_modules", "dist", "locales")]
            for f in fn:
                if os.path.splitext(f)[1] in exts:
                    keys |= set(re.findall(rx, open(os.path.join(dp, f), encoding="utf-8").read()))
    return keys


def main():
    dicts = {}
    for label, pattern in PAIRS.items():
        en = json.load(open(os.path.join(ROOT, pattern.format("en")), encoding="utf-8"))
        de = json.load(open(os.path.join(ROOT, pattern.format("de")), encoding="utf-8"))
        dicts[label] = en
        check(f"{label}: no key missing in English", not set(de) - set(en), sorted(set(de) - set(en))[:10])
        check(f"{label}: no key missing in German", not set(en) - set(de), sorted(set(en) - set(de))[:10])
        bad = [k for k in set(en) & set(de) if ph(en[k]) != ph(de[k])]
        check(f"{label}: same placeholders in both languages", not bad, bad[:10])
        # a text may be empty on purpose, but then in both languages
        empty = [k for k in en if bool(str(en[k]).strip()) != bool(str(de.get(k, "")).strip())]
        check(f"{label}: no text empty in only one language", not empty, empty[:10])
        same = [k for k in en if en[k] == de.get(k) and re.search(r"[äöüÄÖÜß]", en[k])]
        check(f"{label}: no German text in the English file", not same, same[:10])
        print(f"     {label}: {len(en)} keys")
    web = used_keys(["frontend/src"], {".svelte", ".js"}, r"""\bt\(\s*['"]([a-z][\w]*\.[\w.]+)['"]""")
    web = {k for k in web if not k.endswith((".", "_"))}       # prefixes completed at runtime
    missing = sorted(k for k in web if k not in dicts["web interface"])
    check("web interface: every key used in the code exists", not missing, missing[:15])
    srv = used_keys(["backend/koalasift"], {".py"}, r"""\b(?:tr|M)\(\s*["']([a-z][\w]*\.[\w.]+)["']""")
    missing = sorted(k for k in srv if k not in dicts["server"])
    check("server: every key used in the code exists", not missing, missing[:15])
    failed = results.count(False)
    print(f"\n{len(results) - failed}/{len(results)} checks passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
