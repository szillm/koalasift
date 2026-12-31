# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""In-memory snapshot of scanned files in the current scope.

Rebuilt lazily whenever the index, the scope or the action log changes.
Used by module A (broken images) and module B (duplicates).
"""
from __future__ import annotations

import posixpath
import re
import threading

import numpy as np

from .db import get_con, i64_to_u64
from .i18n import render

SCOPED_SQL = """
SELECT f.*, s.role FROM files f JOIN scope s ON s.folder=f.folder AND s.included=1
WHERE f.status='present' AND f.scanned_at IS NOT NULL AND f.sha256 IS NOT NULL
"""

_DATE_PATTERNS = [
    re.compile(r"(?<!\d)(20\d\d|19\d\d)(\d\d)(\d\d)[_-](\d\d)(\d\d)(\d\d)(?!\d)"),     # 20160729_105016
    re.compile(r"(?<!\d)(20\d\d|19\d\d)-(\d\d)-(\d\d)[ _](\d\d)\.(\d\d)\.(\d\d)(?!\d)"),  # 2016-10-31 19.39.42
    re.compile(r"(?<!\d)(20\d\d|19\d\d)-(\d\d)-(\d\d)[ _-](\d\d)-(\d\d)-(\d\d)(?!\d)"),
]
_COPY_SUFFIX = re.compile(r"(\s*\(\d+\)|[\s_-]+(copy|kopie|bearbeitet|edited)(\s*\d+)?|~\d+)$", re.I)


def filename_ts(name: str) -> str | None:
    for p in _DATE_PATTERNS:
        m = p.search(name)
        if m:
            y, mo, d, h, mi, s = m.groups()
            if 1 <= int(mo) <= 12 and 1 <= int(d) <= 31 and int(h) < 24:
                return f"{y}-{mo}-{d}T{h}:{mi}:{s}"
    return None


def norm_stem(name: str) -> str:
    stem = posixpath.splitext(name)[0].lower().strip()
    prev = None
    while prev != stem:
        prev = stem
        stem = _COPY_SUFFIX.sub("", stem).strip()
    return stem


def has_camera(f: dict) -> bool:
    return bool(f.get("make") or f.get("model"))


def severity_of(f: dict) -> str | None:
    """certain | suspect | None. Files analysed before the two-level checks: grey areas
    count as suspect until the next scan re-checks them."""
    if f.get("integrity") in (None, "ok"):
        return None
    if f.get("severity"):
        return f["severity"]
    return "suspect" if f.get("integrity") == "gray_area" else "certain"


class Row(dict):
    """A catalog entry. Empty (NULL) columns are not stored - f["x"] and f.get("x") still give
    None - and repeated texts (folder, format, camera, ...) are shared: with 100,000 pictures
    this saves about 40 % of the catalog's memory."""
    __slots__ = ()

    def __missing__(self, key):
        return None


_SHARED = ("folder", "ext", "format", "make", "model", "software", "integrity", "severity", "media", "codec",
           "role", "status", "taken_at", "integrity_detail")


def compact_rows(cursor) -> list[Row]:
    pool: dict = {}
    out = []
    for r in cursor:
        d = Row((k, r[k]) for k in r.keys() if r[k] is not None)
        for k in _SHARED:
            v = d.get(k)
            if v is not None:
                d[k] = pool.setdefault(v, v)
        out.append(d)
    return out


class Catalog:
    def __init__(self, rows: list[dict]):
        self.files = {r["id"]: r for r in rows}
        self.ids = np.array(list(self.files), dtype=np.int64)
        get = lambda k: np.array([i64_to_u64(self.files[i][k] or 0) for i in self.ids], dtype=np.uint64)
        self.rh = {25: get("rh25"), 50: get("rh50"), 75: get("rh75")}
        self.by_stem: dict[str, list[int]] = {}
        self.by_time: dict[str, list[int]] = {}
        self.by_sha: dict[str, list[int]] = {}
        for i, f in self.files.items():
            self.by_sha.setdefault(f["sha256"], []).append(i)
            f["_stem"] = norm_stem(f["name"])
            f["_fts"] = filename_ts(f["name"])
            self.by_stem.setdefault(f["_stem"], []).append(i)
            for t in {f.get("taken_at"), f["_fts"]}:
                if t:
                    self.by_time.setdefault(t, []).append(i)


_cache: dict = {"sig": None, "cat": None}
_lock = threading.Lock()


def _signature(con) -> tuple:
    a = con.execute("SELECT COUNT(*), MAX(scanned_at), SUM(status='present'), "
                    "SUM(IFNULL(analysis_ver, 0)) FROM files").fetchone()
    b = con.execute("SELECT COUNT(*), SUM(included) FROM scope").fetchone()
    c = con.execute("SELECT MAX(id), COUNT(*) FROM st.actions").fetchone()
    d = con.execute("SELECT group_concat(path || ':' || IFNULL(mode,'') || ':' || IFNULL(role,''), '|') "
                    "FROM st.folders").fetchone()
    e = con.execute("SELECT COUNT(*), MAX(at), SUM(LENGTH(new)) FROM st.date_fixes").fetchone()
    return tuple(a) + tuple(b) + tuple(c) + tuple(d) + tuple(e)


def get_catalog() -> Catalog:
    con = get_con()
    sig = _signature(con)
    with _lock:
        if _cache["sig"] != sig:
            rows = compact_rows(con.execute(SCOPED_SQL))
            from .dates import apply_to_rows
            apply_to_rows(con, rows)             # corrected capture dates (dates.py)
            for k in [k for k in _cache if k not in ("sig", "cat")]:
                del _cache[k]                # every cache slot lives as long as this catalog
            _cache["cat"] = Catalog(rows)
            _cache["sig"] = sig
            _cache["groups"] = {}
        return _cache["cat"]


def cache_slot(name: str) -> dict:
    get_catalog()
    return _cache.setdefault(name, {})


def public(f: dict) -> dict:
    """Fields sent to the UI."""
    w, h = f.get("width"), f.get("height")
    if f.get("orientation") in (5, 6, 7, 8) and w and h:
        w, h = h, w
    return {
        "id": f["id"], "path": f["path"], "folder": f["folder"], "name": f["name"],
        "size": f["size"], "width": w, "height": h, "format": f.get("format"),
        "taken_at": f.get("taken_at"), "make": f.get("make"), "model": f.get("model"),
        "date_fixed": f.get("date_fixed"),
        "software": f.get("software"), "has_gps": bool(f.get("has_gps")),
        "integrity": f.get("integrity"), "integrity_detail": render(f.get("integrity_detail")),
        "severity": severity_of(f), "intact_fraction": f.get("intact_fraction"),
        "orientation": f.get("orientation"),
        "gray_fraction": f.get("gray_fraction"), "sharpness": f.get("sharpness"),
        "jpeg_quality": f.get("jpeg_quality"), "role": f.get("role"),
        "thumb": f.get("thumb"), "sha256": f.get("sha256"), "mtime": f.get("mtime"),
        "companion": f.get("companion"), "status": f.get("status"),
        "media": f.get("media") or "image", "duration": f.get("duration"), "fps": f.get("fps"),
        "codec": f.get("codec"),
    }
