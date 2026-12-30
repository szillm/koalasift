# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Rename an old cleanup folder (_Aufräumen) to the language-neutral _KoalaSift-Cleanup.

Older installations named the cleanup folder "_Aufräumen"; KoalaSift still uses such a folder
until it is renamed. This tool renames it in every source (same file system, one rename) and
updates every stored path (index, decisions, action log for undo), so nothing is lost.

  docker compose exec <app service> python -m koalasift.cleanup_migrate           # show what would change
  docker compose exec <app service> python -m koalasift.cleanup_migrate --apply   # do it

Run it only while no scan or other job is running. Not possible with KS_CLEANUP_DIRNAME set.
"""
from __future__ import annotations

import os
import posixpath
import sys
import time

from .config import LEGACY_CLEANUP_DIRNAMES, settings
from .db import get_con, tx

# every column that holds a stored path (or text containing one, like the action details)
COLUMNS = [
    ("files", "path"), ("files", "folder"), ("folder_stats", "path"), ("folder_stats", "parent"),
    ("scope", "folder"), ("st.folders", "path"), ("st.file_flags", "path"), ("st.dry_plans", "src"),
    ("st.dry_plans", "dst"), ("st.flag_backup", "path"), ("st.actions", "src"), ("st.actions", "dst"),
    ("st.review_bin", "path"), ("st.access_issues", "path"), ("st.occ_pending", "path"),
]
TEXT_COLUMNS = [("st.actions", "extra")]


def plan() -> list[dict]:
    """One entry per source that still has a folder with an old cleanup folder name."""
    from . import sources
    out = []
    for lib in sources.libraries():
        if getattr(lib, "mode", "cleanup") == "preserve":     # archive: nothing is renamed there
            continue
        for name in LEGACY_CLEANUP_DIRNAMES:
            old_abs = os.path.join(lib.root, name)
            if not os.path.isdir(old_abs):
                continue
            old_rel = posixpath.join(lib.prefix, name) if lib.prefix else name
            new_rel = posixpath.join(lib.prefix, settings.cleanup_dirname) if lib.prefix else settings.cleanup_dirname
            new_abs = os.path.join(lib.root, settings.cleanup_dirname)
            con = get_con()
            rows = 0
            for t, c in COLUMNS:
                rows += con.execute(f"SELECT COUNT(*) FROM {t} WHERE {c} = ? OR substr({c}, 1, ?) = ?",
                                    (old_rel, len(old_rel) + 1, old_rel + "/")).fetchone()[0]
            out.append({"source": lib.name, "kind": lib.kind, "online": sources.online(lib), "writable": lib.writable,
                        "old": old_abs, "new": new_abs, "old_rel": old_rel, "new_rel": new_rel,
                        "new_exists": os.path.exists(new_abs), "conflicts": _conflicts(old_abs, new_abs),
                        "rows": rows})
    return out


def _files(root: str) -> list[str]:
    out = []
    for dp, _dn, fn in os.walk(root):
        out += [os.path.relpath(os.path.join(dp, f), root) for f in fn]
    return sorted(out)


def _conflicts(old_abs: str, new_abs: str) -> list[str]:
    """Files that exist below both folders (a merge would overwrite them)."""
    if not os.path.isdir(new_abs):
        return []
    return [f for f in _files(old_abs) if os.path.lexists(os.path.join(new_abs, f))]


def _move_tree(src: str, dst: str) -> list[tuple[str, str]]:
    """Rename src to dst; if dst exists, move file by file into it. Returns the moves done."""
    if not os.path.exists(dst):
        os.rename(src, dst)
        return [(src, dst)]
    done = []
    try:
        for f in _files(src):
            a, b = os.path.join(src, f), os.path.join(dst, f)
            os.makedirs(os.path.dirname(b), exist_ok=True)
            os.rename(a, b)
            done.append((a, b))
    except OSError:
        _undo(done)
        raise
    for dp, _dn, _fn in sorted(os.walk(src), key=lambda x: -len(x[0])):
        try:
            os.rmdir(dp)                      # only empty folders are left
        except OSError:
            pass
    return done


def _undo(done: list[tuple[str, str]]) -> None:
    for a, b in reversed(done):
        os.makedirs(os.path.dirname(a), exist_ok=True)
        os.rename(b, a)


def apply(item: dict) -> None:
    con = get_con()
    busy = con.execute("SELECT COUNT(*) FROM jobs WHERE status IN ('queued','running','paused')").fetchone()[0]
    if busy:
        raise RuntimeError("a job is running - try again when it has finished")
    if item["conflicts"]:
        raise RuntimeError(f"{len(item['conflicts'])} files exist in both folders, e.g. {item['conflicts'][0]}")
    if not (item["online"] and item["writable"]):
        raise RuntimeError(f"source {item['source']} is offline or read-only")
    old, new = item["old_rel"], item["new_rel"]
    done = _move_tree(item["old"], item["new"])
    try:
        with tx(con):
            for t, c in COLUMNS:
                # pending occ folders may already exist under the new name (merge): keep one row
                verb = "UPDATE OR IGNORE" if t.endswith("occ_pending") else "UPDATE"
                con.execute(f"{verb} {t} SET {c} = ? || substr({c}, ?) WHERE {c} = ? OR substr({c}, 1, ?) = ?",
                            (new, len(old) + 1, old, len(old) + 1, old + "/"))
                if t.endswith("occ_pending"):
                    con.execute(f"DELETE FROM {t} WHERE {c} = ? OR substr({c}, 1, ?) = ?", (old, len(old) + 1, old + "/"))
            for t, c in TEXT_COLUMNS:
                con.execute(f"UPDATE {t} SET {c} = replace({c}, ?, ?) WHERE instr({c}, ?) > 0",
                            (old + "/", new + "/", old + "/"))
    except Exception:
        _undo(done)                           # keep folder and database consistent
        raise
    from . import paths
    paths._cleanup_cache.clear()
    if item.get("kind") == "nextcloud":
        # Nextcloud learns about the renamed folder only through files:scan
        with tx(con):
            con.execute("INSERT OR IGNORE INTO st.occ_pending(path, added_at) VALUES(?,?)", (new, time.time()))


def main(argv: list[str]) -> int:
    if settings.cleanup_dirname_fixed:
        print("KS_CLEANUP_DIRNAME is set: remove it from .env first (the folder name then becomes "
              f"{settings.cleanup_dirname!r} after renaming).")
        return 1
    items = plan()
    if not items:
        print("Nothing to do: no source uses an old cleanup folder name.")
        return 0
    for it in items:
        state = "" if it["online"] and it["writable"] else "  (offline or read-only: skipped)"
        print(f"{it['source']}: {it['old']} -> {it['new']}  ({it['rows']} stored paths){state}")
        if it["conflicts"]:
            print(f"  {len(it['conflicts'])} files exist in both folders (e.g. {it['conflicts'][0]}): "
                  "move or delete them by hand first")
        elif it["new_exists"]:
            print("  the new folder exists already: the contents are merged into it")
    if "--apply" not in argv:
        print("\nDry run. Run again with --apply to rename.")
        return 0
    for it in items:
        if it["online"] and it["writable"] and not it["conflicts"]:
            apply(it)
            print(f"renamed: {it['old']} -> {it['new']}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
