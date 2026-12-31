# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Repair capture dates.

Finds pictures and videos whose capture date is missing, in the future, before 1990 or far
from the date in the file name, and proposes the date from the file name (patterns of
WhatsApp, Signal, Telegram, screenshots, Android, iPhone exports, Dropbox ...). A selection
can also be shifted (camera clock wrong by an hour) or set by hand.

Where a correction lives:
  * always in the database (st.date_fixes, keyed by the content hash): the catalog shows the
    corrected date everywhere (review, events, albums, file names on export);
  * optionally, only for sources in the mode "Aufräumen" (cleanup): the modification time of the
    original is set to the corrected date - journal entry "redate", undo in the log and here.
    The EXIF data of originals is never rewritten: that would change the content (and the hash
    that albums, basket and exports use). Exported copies get the corrected date.
Sources in the mode "Bewahren & Sortieren" (preserve) are never written. The dry run applies.
"""
from __future__ import annotations

import datetime as dt
import os
import re
import time

from .db import get_con, tx
from .i18n import M

MIN_YEAR = 1990
MISMATCH_HOURS = 24.0           # EXIF and file name further apart than this: "mismatch"
NOON = "12:00:00"               # time for names that only carry a day (WhatsApp)

_D = r"(?P<y>(?:19|20)\d\d)"
_M = r"(?P<mo>[01]\d)"
_DD = r"(?P<d>[0-3]\d)"
_T = r"(?P<h>[0-2]\d)"
_MI = r"(?P<mi>[0-5]\d)"
_S = r"(?P<s>[0-5]\d)"

# (id, regex) - most specific first; the id is shown in the UI ("dates.pattern.<id>")
PATTERNS: list[tuple[str, re.Pattern]] = [(k, re.compile(v, re.I)) for k, v in (
    ("whatsapp", rf"^(?:IMG|VID|AUD|PTT|STK|DOC)-{_D}{_M}{_DD}-WA\d+"),
    ("signal", rf"^signal-{_D}-{_M}-{_DD}-{_T}-?{_MI}-?{_S}"),
    ("telegram", rf"^(?:photo|video|IMG|VID)_{_D}-{_M}-{_DD}_{_T}-{_MI}-{_S}"),
    ("screenshot", rf"^(?:Screenshot|Bildschirmfoto|Capture d.cran|Schermafbeelding|Captura de pantalla)"
                   rf"[ _-]{_D}-{_M}-{_DD}(?: (?:at|um|à|om|a las)|[ _-]) ?{_T}[.\-:]{_MI}[.\-:]{_S}"),
    ("screenshot", rf"^Screenshot[_-]{_D}{_M}{_DD}[-_]{_T}{_MI}{_S}"),
    ("android", rf"^PXL_{_D}{_M}{_DD}_{_T}{_MI}{_S}"),
    ("android", rf"^(?:IMG|VID|PANO|BURST\d*|MVIMG|DSC)_{_D}{_M}{_DD}_{_T}{_MI}{_S}"),
    ("android", rf"^{_D}{_M}{_DD}_{_T}{_MI}{_S}"),                      # Samsung
    ("dropbox", rf"^{_D}-{_M}-{_DD} {_T}\.{_MI}\.{_S}"),                # Dropbox camera upload
    ("iphone", rf"^{_D}-{_M}-{_DD}[ _]{_T}[-.]{_MI}[-.]{_S}"),          # iPhone / Photos exports
    ("iphone", rf"^IMG_{_D}{_M}{_DD}_{_T}{_MI}{_S}"),
    ("generic", rf"(?<!\d){_D}-?{_M}-?{_DD}[ _T-]{_T}[-.:]?{_MI}[-.:]?{_S}(?!\d)"),
    ("generic_day", rf"(?<!\d){_D}-{_M}-{_DD}(?!\d)"),
)]

KINDS = ("missing", "future", "old", "mismatch")


def parse_name(name: str, now: dt.datetime | None = None) -> dict | None:
    """{"date": "YYYY-MM-DDTHH:MM:SS", "pattern": id, "day_only": bool} or None."""
    now = now or dt.datetime.now()
    for pid, rx in PATTERNS:
        m = rx.search(name)
        if not m:
            continue
        g = m.groupdict()
        day_only = g.get("h") is None
        try:
            d = dt.datetime(int(g["y"]), int(g["mo"]), int(g["d"]),
                            int(g.get("h") or 12), int(g.get("mi") or 0), int(g.get("s") or 0))
        except ValueError:
            continue
        if d.year < MIN_YEAR or d > now + dt.timedelta(days=1):
            continue
        return {"date": d.strftime("%Y-%m-%dT%H:%M:%S"), "pattern": pid, "day_only": day_only}
    return None


def to_dt(v: str | None) -> dt.datetime | None:
    if not v:
        return None
    try:
        return dt.datetime.fromisoformat(v.replace(" ", "T")[:19])
    except ValueError:
        return None


def issues(f: dict, now: dt.datetime | None = None) -> tuple[list[str], dict | None]:
    """Problems of a file's capture date and the date found in its name."""
    now = now or dt.datetime.now()
    out: list[str] = []
    nd = parse_name(f["name"], now)
    t = to_dt(f.get("taken_at"))
    if t is None:
        out.append("missing")
    else:
        if t > now + dt.timedelta(days=1):
            out.append("future")
        if t.year < MIN_YEAR:
            out.append("old")
        if nd and not out:
            n = to_dt(nd["date"])
            if nd["day_only"]:
                bad = abs((t.date() - n.date()).days) > 1
            else:
                bad = abs((t - n).total_seconds()) > MISMATCH_HOURS * 3600
            if bad:
                out.append("mismatch")
    return out, nd


# ---------------------------------------------------------------- corrections (database)
def fixes(con=None) -> dict[str, dict]:
    con = con or get_con()
    return {r["sha"]: dict(r) for r in con.execute("SELECT * FROM st.date_fixes")}


def apply_to_rows(con, rows) -> None:
    """Catalog hook: corrected dates replace the read ones (the read one stays in taken_orig)."""
    fx = {r[0]: (r[1], r[2]) for r in con.execute("SELECT sha, new, how FROM st.date_fixes")}
    if not fx:
        return
    for f in rows:
        x = fx.get(f.get("sha256"))
        if x:
            f["taken_orig"] = f.get("taken_at")
            f["taken_at"] = x[0]
            f["date_fixed"] = x[1]


def plan(files: list[dict], op: str, delta_s: float = 0.0, value: str = "") -> tuple[list[dict], list[dict]]:
    """Before/after for a selection. op: name | shift | set. Returns (changes, skipped)."""
    changes, skipped = [], []
    now = dt.datetime.now()
    target = to_dt(value) if op == "set" else None
    if op == "set" and (target is None or target.year < MIN_YEAR or target > now + dt.timedelta(days=1)):
        raise ValueError(M("dates.bad_value"))
    for f in files:
        before = f.get("taken_at")
        after, note = None, ""
        if op == "name":
            nd = parse_name(f["name"], now)
            if not nd:
                skipped.append({"id": f["id"], "path": f["path"], "why": M("dates.no_name_date")})
                continue
            after, note = nd["date"], nd["pattern"]
            bt = to_dt(before)
            if nd["day_only"] and bt and bt.date() == to_dt(after).date():
                skipped.append({"id": f["id"], "path": f["path"], "why": M("dates.same")})
                continue
            if nd["day_only"] and bt:                 # keep the read time of day
                after = after[:11] + bt.strftime("%H:%M:%S")
        elif op == "shift":
            bt = to_dt(before)
            if bt is None:
                skipped.append({"id": f["id"], "path": f["path"], "why": M("dates.no_date_to_shift")})
                continue
            after = (bt + dt.timedelta(seconds=delta_s)).strftime("%Y-%m-%dT%H:%M:%S")
        elif op == "set":
            after = target.strftime("%Y-%m-%dT%H:%M:%S")
        else:
            raise ValueError(M("dates.bad_op"))
        if after == before:
            skipped.append({"id": f["id"], "path": f["path"], "why": M("dates.same")})
            continue
        changes.append({"id": f["id"], "path": f["path"], "name": f["name"], "sha256": f["sha256"],
                        "before": before, "after": after, "pattern": note, "media": f.get("media") or "image",
                        "thumb": f.get("thumb")})
    return changes, skipped


def save(con, changes: list[dict], how: str) -> int:
    now = time.time()
    with tx(con):
        for c in changes:
            row = con.execute("SELECT old FROM st.date_fixes WHERE sha=?", (c["sha256"],)).fetchone()
            old = row[0] if row else c["before"]               # the first read value stays
            con.execute("INSERT OR REPLACE INTO st.date_fixes(sha, path, old, new, how, at, action_id) "
                        "VALUES(?,?,?,?,?,?,NULL)", (c["sha256"], c["path"], old, c["after"], how, now))
    return len(changes)


def epoch(v: str) -> float:
    return time.mktime(to_dt(v).timetuple())


def write_mtime(con, f: dict, new_date: str, batch_id: int, reason: str) -> int:
    """Set the modification time of an original (cleanup sources only, see guard_write)."""
    from . import actions
    from .paths import guard_write
    from .scope import included_folders
    p = guard_write(f["path"], included_folders(con))
    st = p.stat()
    new = epoch(new_date)
    aid = actions._plan(con, batch_id, "redate", f["path"], None, reason,
                        {"file_id": f["id"], "sha": f["sha256"], "old_mtime": st.st_mtime, "new_mtime": new,
                         "date": new_date})
    try:
        os.utime(p, (st.st_atime, new))
        with tx(con):        # the index follows: no re-analysis because of our own change
            con.execute("UPDATE files SET mtime=? WHERE id=?", (os.stat(p).st_mtime, f["id"]))
            con.execute("UPDATE st.date_fixes SET action_id=? WHERE sha=?", (aid, f["sha256"]))
    except Exception as e:
        actions._finish(con, aid, "failed", str(e))
        raise
    actions._finish(con, aid, "done")
    return aid


def undo_mtime(con, a: dict, extra: dict) -> None:
    """Undo of a "redate" action: the old modification time comes back, if nobody changed it."""
    from .paths import abs_path
    p = abs_path(a["src"])
    st = p.stat()
    if abs(st.st_mtime - extra["new_mtime"]) > 2:
        raise ValueError(M("dates.mtime_changed"))
    os.utime(p, (st.st_atime, extra["old_mtime"]))
    with tx(con):
        con.execute("UPDATE files SET mtime=? WHERE path=?", (os.stat(p).st_mtime, a["src"]))
        con.execute("UPDATE st.date_fixes SET action_id=NULL WHERE action_id=?", (a["id"],))
