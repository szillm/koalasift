# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Keeping the index in step with files that were moved or removed outside KoalaSift.

* Moved files: a file found at a new path whose content (SHA-256) equals an entry whose file is
  gone takes over that entry (id, decisions, albums, persons, inbox date) instead of showing up
  as a new picture next to a "missing" one. Called by the scan after the analysis.
* Vanished files: entries whose file no longer exists, also when its whole folder is gone
  (vanished()). A file that cannot be read (missing rights, unplugged drive) is not "gone".
* Orphans: entries still marked present whose file does not exist (statistics, "Clean up"
  marks them as missing - nothing is deleted from the index).
* Resetting the index (settings): a backup first, then the index is emptied; what
  depends on the content (decisions, albums, persons) is kept on request.
"""
from __future__ import annotations

import logging
import os
import posixpath
import time

from .db import get_con, tx
from .i18n import M

log = logging.getLogger("koalasift.reconcile")


def _gone(path_rel: str) -> bool:
    """True only when the file certainly does not exist (FileNotFoundError / NotADirectory) in an
    online source; missing rights or an offline source count as 'not gone'."""
    from . import sources
    from .paths import abs_path
    try:
        lib = sources.library_of(path_rel)
        if lib is None or not sources.online(lib):
            return False
        os.stat(abs_path(path_rel))
        return False
    except (FileNotFoundError, NotADirectoryError):
        return True
    except Exception:
        return False


def vanished(existing: dict, seen_paths: set[str], seen_folders: set[str]) -> list[int]:
    """Ids of present entries not found by this scan whose file is gone. In folders that still
    had files the scan result is enough; otherwise (folder removed or emptied, or excluded) the
    file is checked on disk, so files in excluded folders stay as they are."""
    out = []
    for path, r in existing.items():
        if r["status"] != "present" or path in seen_paths:
            continue
        if r["folder"] in seen_folders or _gone(path):
            out.append(r["id"])
    return out


def relink_moved(con, new_ids: list[int]) -> int:
    """New entries whose content equals an entry that is gone: the old entry moves to the new
    path (keeps its id and everything stored by path), the new one is dropped. Returns the
    number of moved entries."""
    if not new_ids:
        return 0
    moved = 0
    with tx(con):
        for nid in new_ids:
            new = con.execute("SELECT * FROM files WHERE id=?", (nid,)).fetchone()
            if not new or not new["sha256"] or new["status"] != "present":
                continue
            olds = con.execute("SELECT * FROM files WHERE sha256=? AND id != ? AND status='missing' ORDER BY (name=?) DESC, id",
                               (new["sha256"], nid, new["name"])).fetchall()
            if not olds:
                continue
            old = olds[0]
            con.execute("DELETE FROM sim_pairs WHERE a=? OR b=?", (nid, nid))
            con.execute("DELETE FROM files WHERE id=?", (nid,))
            con.execute("UPDATE files SET path=?, folder=?, name=?, ext=?, size=?, mtime=?, companion=?, status='present', "
                        "scanned_at=?, thumb=COALESCE(thumb, ?), sim_at=NULL WHERE id=?",
                        (new["path"], new["folder"], new["name"], new["ext"], new["size"], new["mtime"], new["companion"],
                         new["scanned_at"], new["thumb"], old["id"]))
            for table in ("st.file_flags", "st.review_bin"):
                con.execute(f"UPDATE OR IGNORE {table} SET path=? WHERE path=?", (new["path"], old["path"]))
                con.execute(f"DELETE FROM {table} WHERE path=?", (old["path"],))
            con.execute("DELETE FROM st.dry_plans WHERE src=?", (old["path"],))
            moved += 1
    if moved:
        log.info("%d moved files found (entries moved to the new path)", moved)
    return moved


# ---------------------------------------------------------------- orphans
def orphans(con=None, limit_s: float = 120.0) -> dict:
    """Present entries whose file does not exist, per source (checked on disk, only online
    sources). complete=False when the check stopped after limit_s seconds."""
    from . import sources
    con = con or get_con()
    t0 = time.time()
    per: dict[str, int] = {}
    ids: list[int] = []
    complete = True
    rows = con.execute("SELECT id, path FROM files WHERE status='present'").fetchall()
    for r in rows:
        if time.time() - t0 > limit_s:
            complete = False
            break
        if _gone(r["path"]):
            ids.append(r["id"])
            lib = sources.library_of(r["path"])
            key = lib.name if lib else "?"
            per[key] = per.get(key, 0) + 1
    return {"n": len(ids), "per_source": per, "checked": len(rows) if complete else None, "complete": complete,
            "ids": ids, "at": time.time()}


def clean_orphans(con=None) -> dict:
    """Mark orphans as missing (nothing is deleted; a file that comes back is present again
    after the next scan)."""
    con = con or get_con()
    o = orphans(con, limit_s=600.0)
    with tx(con):
        for i in o["ids"]:
            con.execute("UPDATE files SET status='missing' WHERE id=? AND status='present'", (i,))
    from .scope import recompute_scope
    recompute_scope(con)
    return {"marked": len(o["ids"]), "per_source": o["per_source"], "complete": o["complete"]}


def counts(con=None) -> dict:
    con = con or get_con()
    r = {k: v for k, v in con.execute("SELECT status, COUNT(*) FROM files GROUP BY status")}
    return {"present": r.get("present", 0), "missing": r.get("missing", 0), "moved": r.get("moved", 0)}


# ---------------------------------------------------------------- reset
KEEP = ("decisions", "albums", "persons")
INDEX_TABLES = ("files", "sim_pairs", "cand_sim", "repl_search", "events", "event_files", "event_suggest")
# folder_stats and scope stay: they hold the folder list the selection is based on (without them
# the next scan would find no selected folder)
DECISION_TABLES = ("st.file_flags", "st.review_bin", "st.dry_plans", "st.flag_backup", "st.date_fixes",
                   "st.learn_examples", "st.learn_models", "st.tag_removed")
ALBUM_TABLES = ("st.albums", "st.album_items", "st.album_export_items")
PERSON_TABLES = ("st.persons", "st.face_person")


class ResetError(ValueError):
    pass


def reset_preview(con=None) -> dict:
    con = con or get_con()

    def n(sql):
        try:
            return con.execute(sql).fetchone()[0]
        except Exception:
            return 0
    return {"files": n("SELECT COUNT(*) FROM files"), "decisions": n("SELECT COUNT(*) FROM st.review_bin") + n("SELECT COUNT(*) FROM st.file_flags"),
            "albums": n("SELECT COUNT(*) FROM st.albums"), "album_items": n("SELECT COUNT(*) FROM st.album_items"),
            "persons": n("SELECT COUNT(*) FROM st.persons"), "journal": n("SELECT COUNT(*) FROM st.actions")}


def reset(keep: list[str], confirm: str, expected: str, con=None) -> dict:
    """Empty the index (after a backup). keep: subset of KEEP. The journal (actions, batches,
    journal files), sources, settings and content caches (faces, CLIP, thumbnails) always stay.
    No scan is started - the user starts it."""
    from . import selfbackup
    con = con or get_con()
    if (confirm or "").strip().lower() != expected.lower():
        raise ResetError(M("reconcile.confirm_wrong", word=expected))
    if con.execute("SELECT 1 FROM jobs WHERE status IN ('queued','running','paused') LIMIT 1").fetchone():
        raise ResetError(M("reconcile.job_running"))
    keep = [k for k in keep if k in KEEP]
    before = reset_preview(con)
    bk = selfbackup.create(con, label="pre-reset")
    to_empty = list(INDEX_TABLES)
    if "decisions" not in keep:
        to_empty += DECISION_TABLES
    if "albums" not in keep:
        to_empty += ALBUM_TABLES
    if "persons" not in keep:
        to_empty += PERSON_TABLES
    with tx(con):
        for t in to_empty:
            try:
                con.execute(f"DELETE FROM {t}")
            except Exception as e:                  # a table of an older version may be missing
                log.warning("reset: %s not emptied: %s", t, e)
        con.execute("UPDATE jobs SET status='interrupted' WHERE status IN ('queued','running','paused')")
    from . import catalog
    catalog._cache["sig"] = None                    # the next request reads the (empty) index
    log.info("index reset (kept: %s), backup %s", ",".join(keep) or "-", bk.get("name"))
    return {"backup": bk.get("name"), "kept": keep, "before": before, "emptied": len(to_empty)}


def folder_of(path: str) -> str:
    return posixpath.dirname(path)
