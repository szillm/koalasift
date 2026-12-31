# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Notice about new versions.

Pref update_check: "" = not asked yet (the setup assistant asks on a new installation, an
existing one shows a one-time question on the overview), "on" or "off". When on, the latest
release is looked up at most once a day (GitHub releases API, plain GET without any data about
the installation; KS_UPDATE_URL replaces the address, e.g. for tests or a fork). Pre-releases and
drafts are not offered (the "latest" endpoint only returns normal releases).
"""
from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
import urllib.request

from .db import get_prefs, set_prefs
from .version import VERSION

log = logging.getLogger("koalasift.updates")
DEFAULT_URL = "https://api.github.com/repos/szillm/koalasift/releases/latest"
DAY = 86400
_lock = threading.Lock()


def url() -> str:
    return os.environ.get("KS_UPDATE_URL", "").strip() or DEFAULT_URL


def vtuple(v: str) -> tuple[int, ...]:
    nums = re.findall(r"\d+", (v or "").split("-")[0].split("+")[0])
    return tuple(int(x) for x in nums[:3]) if nums else (0,)


def newer(latest: str, current: str = VERSION) -> bool:
    return bool(latest) and vtuple(latest) > vtuple(current)


def fetch() -> dict:
    """One request to the releases endpoint: {"version", "url"}."""
    req = urllib.request.Request(url(), headers={"Accept": "application/vnd.github+json", "User-Agent": "KoalaSift"})
    with urllib.request.urlopen(req, timeout=8) as r:
        data = json.loads(r.read(200_000) or b"{}")
    if data.get("draft") or data.get("prerelease"):
        return {"version": "", "url": ""}
    tag = str(data.get("tag_name") or data.get("name") or "").lstrip("vV")
    return {"version": tag, "url": str(data.get("html_url") or "")}


def check(force: bool = False) -> None:
    """Look up the latest release if it is on and the last check is older than a day."""
    p = get_prefs()
    if p.get("update_check") != "on":
        return
    if not force and time.time() - float(p.get("update_last") or 0) < DAY:
        return
    # forced (button): if a check is just running (switching on starts one), wait for it and
    # use its answer instead of asking twice
    if not _lock.acquire(blocking=False):
        if force and _lock.acquire(timeout=15):
            _lock.release()
        return
    try:
        set_prefs({"update_last": time.time()})          # also on failure: at most one try a day
        r = fetch()
        set_prefs({"update_latest": r["version"], "update_notes": r["url"], "update_error": ""})
    except Exception as e:                                # offline, rate limit: try again tomorrow
        log.info("version check failed: %s", e.__class__.__name__)
        set_prefs({"update_error": e.__class__.__name__})
    finally:
        _lock.release()


def status(background: bool = True) -> dict:
    p = get_prefs()
    if p.get("update_check") == "on" and time.time() - float(p.get("update_last") or 0) >= DAY:
        if background:
            threading.Thread(target=check, daemon=True).start()
        else:
            check()
            p = get_prefs()
    latest = p.get("update_latest") or ""
    on = p.get("update_check") == "on"
    return {"check": p.get("update_check") or "", "asked": bool(p.get("update_check")), "current": VERSION,
            "latest": latest if on else "", "newer": on and newer(latest), "notes": (p.get("update_notes") or "") if on else "",
            "checked_at": p.get("update_last") or None, "error": p.get("update_error") or "",
            "command": "docker compose pull && docker compose up -d"}
