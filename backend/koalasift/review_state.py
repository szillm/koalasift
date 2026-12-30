# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Review state ("Reviewed") separate from the keep mark ("Keep").

* 'reviewed' = already looked at in the click-through; such images do not come up again
  when "only not reviewed" is on. Nothing else depends on it.
* 'keep' = protected from removal (suggestions, duplicates, persons, cleanup folder).

Both are rows in st.file_flags. This module lists reviewed images, and resets the review
for a scope (all, folder selection, folder, person, suggestion category, single images),
optionally also the keep marks. A reset never touches files, the cleanup folder or the
shared basket. It is journaled as one action (kind 'reset'); the removed flag rows are kept
in st.flag_backup so the action can be undone.
"""
from __future__ import annotations

import datetime as dt
import time

from . import actions, bins, faces, suggest
from .catalog import get_catalog, public
from .db import get_con, tx
from .i18n import M, render, tr
from .paths import norm_rel

KINDS = ("all", "selection", "folder", "person", "category", "ids")

def _in_folder(f: dict, folder: str) -> bool:
    return f["folder"] == folder or f["folder"].startswith(folder + "/")


def _category_ids(folder: str | None, shas: set[str] | None, cat: str, sub: str = "") -> set[int]:
    r = suggest.compute(folder or None, shas, include_all=True)
    if cat == "whatsapp":
        return {i["id"] for i in r["whatsapp"] if not sub or i["sub"] == sub}
    return {i["id"] for i in r["items"] if cat == "any" or i["category"] == cat}


def scope_paths(con, scope: dict) -> set[str] | None:
    """Library paths a scope covers; None = everything (also outside the folder selection)."""
    kind = scope.get("kind", "selection")
    if kind not in KINDS:
        raise ValueError(tr("review_state.unknown_scope"))
    if kind == "all":
        return None
    files = get_catalog().files
    if kind == "ids":
        return {files[int(i)]["path"] for i in scope.get("ids") or [] if int(i) in files}
    folder = norm_rel(scope["folder"]) if scope.get("folder") else ""
    shas = faces.person_shas(con, int(scope["person"])) if scope.get("person") else None
    if kind == "folder" and not folder:
        raise ValueError(tr("review_state.no_folder"))
    if kind == "person" and shas is None:
        raise ValueError(tr("review_state.no_person"))
    if kind == "category":
        if not scope.get("cat"):
            raise ValueError(tr("review_state.no_category"))
        ids = _category_ids(folder, shas, scope["cat"], scope.get("sub", ""))
        return {files[i]["path"] for i in ids if i in files}
    return {f["path"] for f in files.values()
            if (not folder or _in_folder(f, folder)) and (shas is None or f["sha256"] in shas)}


def _rows(con, paths: set[str] | None, include_keep: bool) -> list[tuple]:
    flags = ("reviewed", "keep") if include_keep else ("reviewed",)
    rows = con.execute(f"SELECT path, sha256, flag, at FROM st.file_flags WHERE flag IN "
                       f"({','.join('?' * len(flags))})", flags).fetchall()
    return [tuple(r) for r in rows if paths is None or r[0] in paths]


def _summary(con, rows, paths) -> dict:
    basket = bins.paths(con)
    return {"reviewed": sum(1 for r in rows if r[2] == "reviewed"),
            "keep": sum(1 for r in rows if r[2] == "keep"),
            "images": len({r[0] for r in rows}),
            # untouched by a reset: still count as seen while they lie in the basket
            "in_basket": sum(1 for p in basket if paths is None or p in paths)}


def label(scope: dict) -> str:
    """Description of a scope; stored as the reset action's src, so it is an i18n marker."""
    kind = scope.get("kind", "selection")
    if kind == "all":
        return M("review_state.scope_all")
    if kind == "ids":
        return M("review_state.scope_ids", n=len(scope.get('ids') or []))
    out = [M(f"review_state.scope_{kind}")]
    if scope.get("folder"):
        out.append(norm_rel(scope["folder"]))
    if scope.get("person"):
        name = get_con().execute("SELECT name FROM st.persons WHERE id=?", (int(scope["person"]),)).fetchone()
        out.append((name[0] if name and name[0] else M("review_state.unnamed")) + f" (#{scope['person']})")
    if scope.get("cat"):
        out.append(scope["cat"] + (f"/{scope['sub']}" if scope.get("sub") else ""))
    return " · ".join(out)


def preview(scope: dict, include_keep: bool = False) -> dict:
    con = get_con()
    paths = scope_paths(con, scope)
    return {**_summary(con, _rows(con, paths, include_keep), paths), "label": render(label(scope))}


def reset(scope: dict, include_keep: bool = False) -> dict:
    """Remove the 'reviewed' (and optionally 'keep') flags of a scope; journaled and undoable."""
    con = get_con()
    paths = scope_paths(con, scope)
    rows = _rows(con, paths, include_keep)
    summary = _summary(con, rows, paths)
    if not rows:
        return {**summary, "ok": True, "action_id": None, "batch_id": None}
    extra = {"scope": scope, "include_keep": include_keep, "reviewed": summary["reviewed"],
             "keep": summary["keep"], "images": summary["images"]}
    with actions._lock:
        batch = actions._new_batch(con, M("review_state.batch_reset"), "reset")
        aid = actions._plan(con, batch, "reset", label(scope), None,
                            M("review_state.reason_reset_keep" if include_keep else "review_state.reason_reset",
                              reviewed=summary['reviewed'], keep=summary['keep']), extra)
        with tx(con):
            con.executemany("INSERT INTO st.flag_backup(action_id, path, sha256, flag, at) VALUES(?,?,?,?,?)",
                            [(aid, *r) for r in rows])
            con.executemany("DELETE FROM st.file_flags WHERE path=? AND flag=?", [(r[0], r[2]) for r in rows])
        actions._finish(con, aid, "done")
    return {**summary, "ok": True, "action_id": aid, "batch_id": batch}


def undo_reset(con, a) -> int:
    """Restore the flags of a reset action; marks set again since then stay as they are."""
    with tx(con):
        n = con.execute("INSERT OR IGNORE INTO st.file_flags(path, sha256, flag, at) "
                        "SELECT path, sha256, flag, at FROM st.flag_backup WHERE action_id=?",
                        (a["id"],)).rowcount
    return n


def _day_ts(day: str, end: bool) -> float:
    d = dt.datetime.strptime(day, "%Y-%m-%d")
    if end:
        d += dt.timedelta(days=1)
    return d.timestamp()


def listing(folder: str = "", person: int | None = None, cat: str = "", sub: str = "",
            since: str = "", until: str = "") -> dict:
    """Images marked 'reviewed' in the current folder selection, newest decision first."""
    con = get_con()
    files = get_catalog().files
    by_path = {f["path"]: f for f in files.values()}
    folder = norm_rel(folder) if folder else ""
    shas = faces.person_shas(con, person) if person else None
    ids = _category_ids(folder, shas, cat, sub) if cat else None
    lo = _day_ts(since, False) if since else None
    hi = _day_ts(until, True) if until else None
    kept = {r[0] for r in con.execute("SELECT path FROM st.file_flags WHERE flag='keep'")}
    items, hidden, total_all = [], 0, 0
    for path, at in con.execute("SELECT path, at FROM st.file_flags WHERE flag='reviewed' ORDER BY at DESC"):
        f = by_path.get(path)
        if f is None:
            hidden += 1
            continue
        total_all += 1
        if folder and not _in_folder(f, folder):
            continue
        if shas is not None and f["sha256"] not in shas:
            continue
        if ids is not None and f["id"] not in ids:
            continue
        if (lo is not None and at < lo) or (hi is not None and at >= hi):
            continue
        items.append({**public(f), "reviewed_at": at, "kept": path in kept})
    return {"items": items, "total": len(items), "total_all": total_all, "hidden": hidden,
            "in_basket": sum(bins.counts(con).values()), "now": time.time()}
