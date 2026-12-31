# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Album export: the virtual albums as real folders, e.g. for a TV, a USB stick or a
shared folder.

- Target: a folder below KS_ALLOWED_ROOTS, never inside a source that is scanned (an export
  inside a Nextcloud source is allowed: it is excluded from the scan, and only its folder is
  queued for "occ files:scan"), never inside an archive, the library or a folder that contains
  a source.
- One folder per album (name cleaned for NTFS / exFAT / TVs), optionally with subfolders per
  year or event; optionally the file names start with the album order (001_, 002_, ...).
- Same copy logic as the library: real copies (no links) under a temporary name, fsync,
  checked by SHA-256, then renamed; time stamps and EXIF stay (the bytes are not changed),
  owner like the target folder (PUID:PGID). Incremental by content per album; copies are never
  deleted; copies the user changed are never overwritten; copies the user deleted are not
  written again; name conflicts get " (2)". The dry run switch applies.
An album that was exported keeps its folder name, also after renaming the album, so a second
export adds to the same folder. A changed order does not rename copies already written.
"""
from __future__ import annotations

import os
import posixpath
import shutil
import threading
import time

from .db import get_con, get_prefs, set_prefs, tx
from .i18n import M
from .i18n import render as tr_render
from .library import LibraryError, _copy, _copy_state, _event_of, _journal, _owner_of, clean_name, render

SUBS = ("", "year", "event")
_lock = threading.Lock()


class ExportError(LibraryError):
    """Messages are i18n markers (M())."""


def config(con=None) -> dict:
    p = get_prefs(con or get_con())
    return {"path": p.get("album_export_path") or "", "sub": p.get("album_export_sub") or "",
            "prefix": bool(p.get("album_export_prefix"))}


def _source_of(path: str):
    from . import sources
    for lib in sources.libraries():
        root = lib.root.rstrip("/")
        if path == root or path.startswith(root + "/"):
            return lib
    return None


def validate_path(path: str) -> str:
    from . import library, sources
    p = posixpath.normpath("/" + (path or "").strip().lstrip("/"))
    if p in ("/", "/."):
        raise ExportError(M("export.path_missing"))
    roots = sources.allowed_roots()
    real = os.path.realpath(p)
    if not any(real == r or real.startswith(r.rstrip("/") + "/") for r in roots) or real in roots:
        raise ExportError(M("export.path_outside", roots=", ".join(roots)))
    src = _source_of(real)
    if src is not None and (src.mode == "preserve" or src.kind != "nextcloud"):
        raise ExportError(M("export.path_in_source", name=src.name))
    for lib in sources.libraries():
        if lib.root.startswith(real.rstrip("/") + "/"):
            raise ExportError(M("export.path_contains_source", name=lib.name))
    lb = library.get()
    if lb and (real == lb["path"] or real.startswith(lb["path"].rstrip("/") + "/") or lb["path"].startswith(real.rstrip("/") + "/")):
        raise ExportError(M("export.path_library"))
    return real


def save(data: dict) -> dict:
    con = get_con()
    cur = config(con)
    path = validate_path(data.get("path") if data.get("path") is not None else cur["path"])
    sub = data.get("sub", cur["sub"]) or ""
    if sub not in SUBS:
        raise ExportError(M("export.bad_sub"))
    try:
        os.makedirs(path, exist_ok=True)
    except OSError as e:
        raise ExportError(M("export.not_writable", path=path, error=str(e)[:120]))
    if not os.access(path, os.W_OK):
        raise ExportError(M("export.not_writable", path=path, error="no write permission"))
    set_prefs({"album_export_path": path, "album_export_sub": sub,
               "album_export_prefix": bool(data.get("prefix", cur["prefix"]))}, con)
    from .library import _exclude_from_scan
    _exclude_from_scan(con, path)         # inside a Nextcloud source: its copies are not scanned
    return config(con)


def _album_dir(con, aid: int, name: str, root: str, used: set[str]) -> str:
    """Folder of the album: the one of earlier copies (same target), else the cleaned name
    (made unique among the albums of this export)."""
    r = con.execute("SELECT rel FROM st.album_export_items WHERE album_id=? AND root=? ORDER BY id LIMIT 1",
                    (aid, root)).fetchone()
    if r:
        return r["rel"].split("/", 1)[0]
    base = clean_name(name) or f"Album {aid}"
    d, k = base, 2
    while d.lower() in used or (os.path.lexists(os.path.join(root, d)) and not _owned_dir(con, root, d)):
        d = f"{base} ({k})"
        k += 1
    return d


def _owned_dir(con, root: str, d: str) -> bool:
    """A folder of an earlier export (of another album that was deleted meanwhile, or the same)."""
    return con.execute("SELECT 1 FROM st.album_export_items WHERE root=? AND substr(rel, 1, ?) = ? LIMIT 1",
                       (root, len(d) + 1, d + "/")).fetchone() is not None


def plan(album_ids: list[int] | None = None, con=None, samples: int = 40) -> dict:
    """What an export would write. Nothing is written."""
    from .albums import ORDER, _file_of
    con = con or get_con()
    cfg = config(con)
    if not cfg["path"]:
        raise ExportError(M("export.not_set"))
    root = cfg["path"]
    albums = con.execute("SELECT id, name FROM st.albums ORDER BY name COLLATE NOCASE, id").fetchall()
    if album_ids:
        want = {int(a) for a in album_ids}
        albums = [a for a in albums if a["id"] in want]
    ev_of = _event_of(con) if cfg["sub"] == "event" else {}
    used: set[str] = set()
    taken = {r[0].lower() for r in con.execute("SELECT rel FROM st.album_export_items WHERE root=?", (root,))}
    new, deleted, modified, unchanged, per_album = [], [], [], 0, []
    for a in albums:
        d = _album_dir(con, a["id"], a["name"], root, used)
        used.add(d.lower())
        have = {r["sha"]: dict(r) for r in con.execute("SELECT * FROM st.album_export_items WHERE album_id=? AND root=?",
                                                         (a["id"], root))}
        shas = [r[0] for r in con.execute(f"SELECT sha FROM st.album_items WHERE album_id=? {ORDER}", (a["id"],))]
        files = [(sha, _file_of(sha)) for sha in shas]
        files = [(sha, f) for sha, f in files if f]
        width = max(3, len(str(len(files))))
        n_new = 0
        for n, (sha, f) in enumerate(files, start=1):
            row = have.get(sha)
            if row:
                state = row["state"] if row["state"] in ("deleted", "modified") else _copy_state(root, row)
                if state == "deleted":
                    deleted.append({"id": row["id"], "rel": row["rel"]})
                elif state == "modified":
                    modified.append({"id": row["id"], "rel": row["rel"]})
                else:
                    unchanged += 1
                continue
            when = (f.get("taken_at") or "")[:10]
            if cfg["sub"] == "year":
                sub = render("{year}", {"year": when[:4] or tr_render(M("library.no_date"))})
            elif cfg["sub"] == "event":
                ev = ev_of.get(sha)
                sub = render("{event}", {"event": tr_render(ev.get("folder_name")) if ev else ""})
            else:
                sub = ""
            name = clean_name(f["name"])
            if cfg["prefix"]:
                name = f"{n:0{width}d}_{name}"
            rel = posixpath.join(*[x for x in (d, sub, name) if x])
            stem, ext = os.path.splitext(rel)
            k = 2
            while rel.lower() in taken or os.path.lexists(os.path.join(root, rel)):
                rel = f"{stem} ({k}){ext}"
                k += 1
            taken.add(rel.lower())
            new.append({"album_id": a["id"], "file_id": f["id"], "src": f["path"], "sha": sha, "rel": rel,
                        "size": f.get("size") or 0})
            n_new += 1
        per_album.append({"id": a["id"], "name": a["name"], "folder": d, "pictures": len(files), "new": n_new})
    try:
        probe = root
        while not os.path.exists(probe) and probe != "/":
            probe = os.path.dirname(probe)
        free = shutil.disk_usage(probe).free
    except OSError:
        free = None
    need = sum(n["size"] for n in new)
    return {"config": cfg, "new": new, "deleted": deleted, "modified": modified, "albums": per_album,
            "counts": {"new": len(new), "unchanged": unchanged, "deleted": len(deleted), "modified": len(modified),
                       "albums": len(per_album)},
            "bytes": need, "free": free, "enough_space": free is None or free > need * 1.05 + 50 * 1024 * 1024,
            "sample": [n["rel"] for n in new[:samples]]}


def run(dry_run: bool, album_ids: list[int] | None = None) -> dict:
    from .paths import abs_path
    con = get_con()
    p = plan(album_ids, con)
    if dry_run:
        p["new"] = p["new"][:200]
        return {"dry_run": True, "plan": p}
    if not p["enough_space"]:
        raise ExportError(M("library.no_space"))
    if not _lock.acquire(blocking=False):
        raise ExportError(M("export.busy"))
    try:
        root = p["config"]["path"]
        owner = _owner_of(root)
        copied, errors, now = 0, [], time.time()
        for n in p["new"]:
            try:
                sha, size, mtime = _copy(str(abs_path(n["src"])), os.path.join(root, n["rel"]), n["sha"], owner)
                with tx(con):
                    con.execute("INSERT INTO st.album_export_items(album_id, sha, src_path, root, rel, copy_sha, size, mtime, "
                                "state, copied_at) VALUES(?,?,?,?,?,?,?,?,'ok',?)",
                                (n["album_id"], n["sha"], n["src"], root, n["rel"], sha, size, mtime, now))
                copied += 1
            except (OSError, FileExistsError) as e:
                errors.append({"src": n["src"], "error": str(e)[:200]})
        with tx(con):                       # remember what the user did in the export folder
            for d in p["deleted"]:
                con.execute("UPDATE st.album_export_items SET state='deleted' WHERE id=?", (d["id"],))
            for m in p["modified"]:
                con.execute("UPDATE st.album_export_items SET state='modified' WHERE id=?", (m["id"],))
        if copied:
            _journal(con, "album_export", None, root, M("export.reason", n=copied, a=p["counts"]["albums"]),
                     {"copied": copied, "errors": len(errors)})
            _occ(con, root)
        return {"dry_run": False, "copied": copied, "errors": errors, "counts": p["counts"]}
    finally:
        _lock.release()


def _occ(con, path: str) -> None:
    src = _source_of(path)
    if src is None or src.kind != "nextcloud":
        return
    rel = path[len(src.root.rstrip("/")):].strip("/")
    idx = posixpath.join(src.prefix, rel, "x") if src.prefix else posixpath.join(rel, "x")
    from .actions import _occ_add
    _occ_add(con, idx)              # only the export folder is scanned


def status(con=None) -> dict:
    con = con or get_con()
    cfg = config(con)
    r = con.execute("SELECT COUNT(*) n, MAX(copied_at) at FROM st.album_export_items WHERE root=? AND state='ok'",
                    (cfg["path"],)).fetchone()
    return {"config": cfg, "copies": r["n"], "exported_at": r["at"], "busy": _lock.locked()}
