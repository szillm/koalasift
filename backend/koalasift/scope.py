# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Folder selection (include/exclude) and roles (original/backup).

Rules live in st.folders. The effective value of a folder is the rule of the
nearest ancestor (or itself) that sets it. The derived table ``scope`` holds the
effective values for every known folder and is used in SQL joins.
"""
from __future__ import annotations

import json
import os
import posixpath
import sqlite3

from .config import settings
from .db import get_con, tx
from .paths import is_in_cleanup, norm_rel


def _ancestors(path: str):
    p = path
    while True:
        yield p
        if not p:
            return
        p = posixpath.dirname(p)


def load_rules(con: sqlite3.Connection) -> tuple[dict[str, str], dict[str, str]]:
    modes, roles = {}, {}
    for r in con.execute("SELECT path, mode, role FROM st.folders"):
        if r["mode"]:
            modes[r["path"]] = r["mode"]
        if r["role"]:
            roles[r["path"]] = r["role"]
    return modes, roles


def effective(path: str, modes: dict[str, str], roles: dict[str, str]) -> tuple[bool, str]:
    inc, role = None, None
    for a in _ancestors(path):
        if inc is None and a in modes:
            inc = modes[a] == "include"
        if role is None and a in roles:
            role = roles[a]
        if inc is not None and role is not None:
            break
    if is_in_cleanup(path):
        inc = False
    return bool(inc), role or "original"


def recompute_scope(con: sqlite3.Connection | None = None) -> None:
    con = con or get_con()
    modes, roles = load_rules(con)
    folders = {r[0] for r in con.execute("SELECT path FROM folder_stats")}
    folders |= {r[0] for r in con.execute("SELECT DISTINCT folder FROM files")}
    rows = []
    for f in folders:
        inc, role = effective(f, modes, roles)
        rows.append((f, 1 if inc else 0, role))
    with tx(con):
        con.execute("DELETE FROM scope")
        con.executemany("INSERT INTO scope(folder, included, role) VALUES(?,?,?)", rows)


def set_rule(path: str, mode: str | None = "keep", role: str | None = "keep") -> None:
    """mode/role: a value, None (= inherit) or 'keep' (unchanged)."""
    con = get_con()
    path = norm_rel(path)
    with tx(con):
        cur = con.execute("SELECT mode, role FROM st.folders WHERE path=?", (path,)).fetchone()
        m = cur["mode"] if cur else None
        r = cur["role"] if cur else None
        if mode != "keep":
            m = mode
        if role != "keep":
            r = role
        if m is None and r is None:
            con.execute("DELETE FROM st.folders WHERE path=?", (path,))
        else:
            con.execute(
                "INSERT INTO st.folders(path, mode, role) VALUES(?,?,?) "
                "ON CONFLICT(path) DO UPDATE SET mode=excluded.mode, role=excluded.role",
                (path, m, r),
            )
    recompute_scope(con)


def set_mode_subtree(path: str, mode: str | None) -> None:
    """Set mode on path and clear explicit modes below it (select/deselect all)."""
    con = get_con()
    path = norm_rel(path)
    with tx(con):
        if path:
            con.execute(
                "UPDATE st.folders SET mode=NULL WHERE path LIKE ? ESCAPE '\\'",
                (_like_prefix(path) + "/%",),
            )
        else:
            con.execute("UPDATE st.folders SET mode=NULL")
        con.execute("DELETE FROM st.folders WHERE mode IS NULL AND role IS NULL")
    set_rule(path, mode=mode)


def _like_prefix(p: str) -> str:
    return p.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def included_folders(con: sqlite3.Connection | None = None) -> set[str]:
    con = con or get_con()
    return {r[0] for r in con.execute("SELECT folder FROM scope WHERE included=1")}


def _already_set_up(con) -> bool:
    """An installation that was used before (prefs, decisions, batches or folder rules exist)."""
    for table in ("st.folders", "st.prefs", "st.batches", "st.file_flags", "st.review_bin"):
        if con.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone():
            return True
    return False


def import_preselection() -> None:
    """Import an optional preselection file AT MOST ONCE, on a fresh installation.

    Format: {"folders": [{"path": "...", "mode": "exclude", "role": "backup"}, ...]}

    The import is remembered in the pref preselect_imported and the file is renamed to
    <name>.imported. An installation that was already used (see _already_set_up) never imports,
    so clearing the folder selection does not bring an old preselection back on the next start.
    """
    import time
    from .db import get_prefs, set_prefs
    f = os.environ.get("KS_PRESELECT_FILE") or str(settings.state_dir / "preselect.json")
    con = get_con()
    if not os.path.exists(f):
        return
    if get_prefs(con).get("preselect_imported"):
        return
    if _already_set_up(con):
        set_prefs({"preselect_imported": time.time()}, con)
        return
    try:
        data = json.load(open(f, encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return
    with tx(con):
        for e in data.get("folders", []):
            con.execute(
                "INSERT OR REPLACE INTO st.folders(path, mode, role) VALUES(?,?,?)",
                (norm_rel(e["path"]), e.get("mode"), e.get("role")),
            )
    set_prefs({"preselect_imported": time.time()}, con)
    try:
        os.replace(f, f + ".imported")
    except OSError:
        pass                                  # read-only file: the pref alone prevents a second import
