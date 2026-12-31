# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Inbox "new since last time" and the scheduled incremental scan.

* Every file gets the time it was first found (files.added_at, set by the scan). The inbox
  lists the pictures and videos found after the inbox baseline (pref inbox_since) that were not
  reviewed yet (no "reviewed" mark, not in the basket). "Mark inbox as seen" moves the baseline
  to now. On the first start with this version the baseline is set to that moment, so an
  existing library does not appear as "new".
* The scheduled scan (pref auto_scan, time auto_scan_time, default 03:30) queues a normal scan
  job once a day in the worker. The scan only reads: new or changed files are analysed, nothing
  is moved or changed. New installations switch it on in the setup; existing ones keep it off
  until it is switched on in the settings.
"""
from __future__ import annotations

import json
import logging
import time

from .db import get_con, get_prefs, set_prefs, tx

log = logging.getLogger("koalasift.inbox")


def ensure_baseline(con=None) -> None:
    """First start with the inbox: everything already known counts as seen."""
    con = con or get_con()
    if not con.execute("SELECT 1 FROM st.prefs WHERE key='inbox_since'").fetchone():
        set_prefs({"inbox_since": time.time()}, con)


def _seen(con) -> set[str]:
    s = {p for (p,) in con.execute("SELECT path FROM st.file_flags WHERE flag='reviewed'")}
    return s | {p for (p,) in con.execute("SELECT path FROM st.review_bin")}


def new_files(con=None) -> list[dict]:
    """Catalog entries new since the baseline and not reviewed yet (newest first)."""
    from .catalog import get_catalog
    con = con or get_con()
    since = float(get_prefs(con).get("inbox_since") or 0)
    seen = _seen(con)
    out = [f for f in get_catalog().files.values()
           if (f.get("added_at") or 0) > since and f["path"] not in seen]
    out.sort(key=lambda f: (f.get("added_at") or 0, f.get("taken_at") or "", f["path"]), reverse=True)
    return out


def new_paths(con=None) -> set[str]:
    return {f["path"] for f in new_files(con)}


def count(con=None) -> int:
    return len(new_files(con))


def listing(con=None, limit: int | None = None) -> dict:
    """The inbox with a check against the library: a copy with the same content that is not new
    ("already in the library") or a similar picture that is not new."""
    con = con or get_con()
    from . import sources
    from .catalog import get_catalog, public
    items = [f for f in new_files(con) if sources.in_filter(f["path"])]
    mcounts = sources.media_counts(items)
    items = [f for f in items if sources.media_ok(f)]
    new_ids = {f["id"] for f in items}
    cat = get_catalog()
    by_sha: dict[str, list[dict]] = {}
    for f in cat.files.values():
        if f.get("sha256"):
            by_sha.setdefault(f["sha256"], []).append(f)
    page = items if limit is None else items[:limit]
    ids = [f["id"] for f in page]
    similar: dict[int, int] = {}
    if ids:
        q = ",".join("?" * len(ids))
        for a, b in con.execute(f"SELECT a, b FROM sim_pairs WHERE a IN ({q}) OR b IN ({q})", ids + ids):
            for x, y in ((a, b), (b, a)):
                if x in new_ids and y not in new_ids and y in cat.files:
                    similar.setdefault(x, y)
    out = []
    n_copy = n_sim = 0
    for f in page:
        d = public(f)
        twin = next((g for g in by_sha.get(f.get("sha256") or "", []) if g["id"] not in new_ids), None)
        if twin:
            d["inbox_dupe"] = {"kind": "copy", "id": twin["id"], "path": twin["path"]}
            n_copy += 1
        elif f["id"] in similar:
            g = cat.files[similar[f["id"]]]
            d["inbox_dupe"] = {"kind": "similar", "id": g["id"], "path": g["path"]}
            n_sim += 1
        out.append(d)
    p = get_prefs(con)
    return {"items": out, "total": len(items), "media_counts": mcounts, "copies": n_copy, "similar": n_sim,
            "since": p.get("inbox_since"), "auto_scan": p.get("auto_scan"), "auto_scan_time": p.get("auto_scan_time"),
            "last_scan": _last_scan(con)}


def _last_scan(con) -> dict | None:
    r = con.execute("SELECT id, status, params, finished_at FROM jobs WHERE kind='scan' AND finished_at IS NOT NULL "
                    "ORDER BY id DESC LIMIT 1").fetchone()
    if not r:
        return None
    try:
        sched = bool(json.loads(r["params"] or "{}").get("scheduled"))
    except json.JSONDecodeError:
        sched = False
    return {"id": r["id"], "status": r["status"], "finished_at": r["finished_at"], "scheduled": sched}


def mark_seen(con=None) -> float:
    con = con or get_con()
    now = time.time()
    set_prefs({"inbox_since": now}, con)
    return now


# ---------------------------------------------------------------- scheduled scan
def parse_time(v: str) -> tuple[int, int] | None:
    try:
        h, m = str(v).strip().split(":")
        h, m = int(h), int(m)
    except (ValueError, AttributeError):
        return None
    return (h, m) if 0 <= h < 24 and 0 <= m < 60 else None


def due(prefs: dict, now: float | None = None) -> bool:
    """The scheduled scan is due: switched on, the time of day has passed and it did not run today."""
    if not prefs.get("auto_scan"):
        return False
    hm = parse_time(prefs.get("auto_scan_time") or "")
    if not hm:
        return False
    lt = time.localtime(now if now is not None else time.time())
    today = time.strftime("%Y-%m-%d", lt)
    if prefs.get("auto_scan_last") == today:
        return False
    return (lt.tm_hour, lt.tm_min) >= hm


def arm(prefs: dict, now: float | None = None) -> dict:
    """Prefs to save when the schedule is switched on or its time changes: if today's time has
    already passed, today counts as done - the first run is at the next scheduled time, never
    right away (a new installation in the afternoon does not start a scan by itself); a time
    still ahead today runs today."""
    hm = parse_time(prefs.get("auto_scan_time") or "")
    lt = time.localtime(now if now is not None else time.time())
    if not prefs.get("auto_scan") or not hm:
        return {}
    return {"auto_scan_last": time.strftime("%Y-%m-%d", lt) if (lt.tm_hour, lt.tm_min) >= hm else ""}


def maybe_queue(con) -> int | None:
    """Called by the idle worker: queue the scheduled scan when it is due (not while another job
    runs, not without a folder selection). Returns the job id."""
    prefs = get_prefs(con)
    if not due(prefs):
        return None
    today = time.strftime("%Y-%m-%d")
    with tx(con):
        busy = con.execute("SELECT 1 FROM jobs WHERE status IN ('queued','running','paused') LIMIT 1").fetchone()
        if busy:
            return None
        con.execute("INSERT INTO st.prefs(key, value) VALUES('auto_scan_last', ?) "
                    "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (json.dumps(today),))
        if not con.execute("SELECT 1 FROM scope WHERE included=1 LIMIT 1").fetchone():
            return None
        now = time.time()
        cur = con.execute("INSERT INTO jobs(kind, status, params, created_at, updated_at) VALUES('scan', 'queued', ?, ?, ?)",
                          (json.dumps({"scheduled": True}), now, now))
    log.info("scheduled scan queued (job %s)", cur.lastrowid)
    return cur.lastrowid
