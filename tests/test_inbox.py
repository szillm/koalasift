#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Plain checks (no server): scheduled scan timing, version comparison, encrypted credentials,
failed-shot levels.

  python3 tests/test_inbox.py
"""
import os
import sys
import tempfile
import time

os.environ.setdefault("KS_SECRET_KEY", "test-secret-" + "x" * 20)
os.environ.setdefault("KS_DATA_DIR", tempfile.mkdtemp(prefix="ks-test-"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))

from koalasift import failed as failed_shots, inbox, secretbox, updates  # noqa: E402

results = []


def check(name, cond, detail=""):
    results.append((name, bool(cond)))
    print(("PASS " if cond else "FAIL ") + name + (f"  ({detail})" if detail and not cond else ""), flush=True)


def at(h, m, day=12):
    return time.mktime((2026, 5, day, h, m, 0, 0, 0, -1))


P = {"auto_scan": True, "auto_scan_time": "03:30", "auto_scan_last": ""}
check("time parsed", inbox.parse_time("03:30") == (3, 30) and inbox.parse_time("7:05") == (7, 5))
check("bad times refused", inbox.parse_time("25:00") is None and inbox.parse_time("x") is None and inbox.parse_time("") is None)
check("not due before the time", not inbox.due(P, at(3, 29)))
check("due at the time", inbox.due(P, at(3, 30)))
check("due later the same day (worker was busy)", inbox.due(P, at(14, 0)))
check("not twice a day", not inbox.due({**P, "auto_scan_last": "2026-05-12"}, at(14, 0)))
check("again the next day", inbox.due({**P, "auto_scan_last": "2026-05-12"}, at(3, 31, day=13)))
check("off: never due", not inbox.due({**P, "auto_scan": False}, at(4, 0)))
check("arm: switched on after the time -> today counts as done", inbox.arm(P, at(16, 0)) == {"auto_scan_last": "2026-05-12"})
check("arm: time still ahead -> runs today", inbox.arm({**P, "auto_scan_last": "2026-05-12"}, at(2, 0)) == {"auto_scan_last": ""})
check("arm: off -> nothing", inbox.arm({**P, "auto_scan": False}, at(16, 0)) == {})
check("bad time: never due", not inbox.due({**P, "auto_scan_time": "nope"}, at(4, 0)))

check("version compare", updates.newer("0.14.1", "0.14.0") and updates.newer("1.0.0", "0.99.9")
      and not updates.newer("0.14.0", "0.14.0") and not updates.newer("0.13.9", "0.14.0"))
check("version with v and suffix", updates.vtuple("v0.15.0") == (0, 15, 0) and updates.vtuple("0.15.0-rc1") == (0, 15, 0))
check("empty latest is not newer", not updates.newer("", "0.14.0"))

blob = secretbox.encrypt("app-pass wörd 123")
check("encrypted, not readable", blob.startswith("ks1:") and "app-pass" not in blob and "123" not in blob)
check("decrypts again", secretbox.decrypt(blob) == "app-pass wörd 123")
check("random nonce: same text, other blob", secretbox.encrypt("same") != secretbox.encrypt("same"))
tampered = blob[:-6] + ("A" if blob[-6] != "A" else "B") + blob[-5:]
check("tampered blob refused", secretbox.decrypt(tampered) == "")
check("empty stays empty", secretbox.encrypt("") == "" and secretbox.decrypt("") == "" and secretbox.decrypt("plain") == "")

TH = failed_shots.thresholds({})
NORMAL = {"media": "image", "sharpness": 150.0, "q_luma": 120.0, "q_dark": 0.02, "q_bright": 0.01, "q_contrast": 50.0, "q_edge": 0.05}
J = failed_shots.judge
check("normal photo: no failed shot", J(NORMAL, TH) is None)
check("video: never judged", J({**NORMAL, "media": "video", "sharpness": 0.1}, TH) is None)
check("very blurred: certain", (J({**NORMAL, "sharpness": 2.0}, TH) or ("",))[0] == "certain")
check("slightly blurred: suspect", (J({**NORMAL, "sharpness": 9.0}, TH) or ("",))[0] == "suspect")
check("almost black: certain", (J({**NORMAL, "q_dark": 0.97, "q_luma": 6.0, "q_contrast": 3.0}, TH) or ("",))[0] == "certain")
check("dark: suspect", (J({**NORMAL, "q_dark": 0.8, "q_luma": 45.0}, TH) or ("",))[0] == "suspect")
check("burnt out: certain", (J({**NORMAL, "q_bright": 0.9}, TH) or ("",))[0] == "certain")
check("finger border, sharp: suspect", (J({**NORMAL, "q_edge": 0.45}, TH) or ("",))[0] == "suspect")
check("not analysed (-1): only sharpness counts", J({**NORMAL, "q_luma": -1, "q_dark": -1}, TH) is None)
check("thresholds from settings", J({**NORMAL, "sharpness": 9.0}, failed_shots.thresholds({"fail_blur_suspect": 5})) is None)
check("bad threshold falls back", failed_shots.thresholds({"fail_flat": "x"})["fail_flat"] == failed_shots.DEFAULTS["fail_flat"])

failed = [r for r in results if not r[1]]
print(f"\n{len(results) - len(failed)}/{len(results)} checks passed")
sys.exit(1 if failed else 0)
