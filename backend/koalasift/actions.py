# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""File actions: move to cleanup, replace broken file, undo, purge.

Safety rules:
  * Nothing is deleted directly. "Remove" moves into <library>/<cleanup folder>/<date>/<relative path>.
  * Every action is journaled as 'planned' BEFORE touching the file system and
    updated to 'done'/'failed' afterwards (state.db + JSONL file).
  * Every target path goes through paths.guard_write().
  * The process runs as the library owner (see docker/entrypoint.py), so new files
    and folders automatically get the right owner. Modes are copied where the file
    system supports it (NTFS/exFAT mounts ignore or refuse chmod; that is fine).
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import posixpath
import shutil
import threading
import time
from typing import Any

from .config import settings
from .db import get_con, get_prefs, tx
from .i18n import M, render
from .paths import (I18nError, PathError, PreservedError, abs_path, allow_preserved, cleanup_root, guard_write,
                    is_in_cleanup, is_preserved, library_of, norm_rel, raw_message, rel_in_library)
from .scope import included_folders
from . import sources

_lock = threading.Lock()  # serialize all file system actions


class ActionError(I18nError):
    """Messages are i18n markers (M()): str() translates, raw_message() keeps the marker."""


class Preserved(ActionError):
    """Refused because the file's source is an archive (mode "preserve")."""


def _err(f: dict, e: Exception) -> dict:
    """Error entry of a refused file; archive refusals are marked so callers can count them."""
    d = {"id": f["id"], "path": f["path"], "error": str(e)}
    if isinstance(e, (Preserved, PreservedError)):
        d["preserved"] = True
    return d


# backups of broken originals replaced in archive (preserve) sources: nothing may be created in
# such a source, so the replaced bytes are kept in the data folder (journal + undo)
BACKUP_DIR = "replaced"


def _backup_abs(rel: str):
    return settings.data_dir / BACKUP_DIR / rel


# ---------------------------------------------------------------- journal
def _journal(entry: dict) -> None:
    settings.journal_dir.mkdir(parents=True, exist_ok=True)
    f = settings.journal_dir / f"{dt.date.today():%Y-%m}.jsonl"
    with open(f, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
        fh.flush()
        os.fsync(fh.fileno())


def _new_batch(con, label: str, kind: str) -> int:
    with tx(con):
        cur = con.execute("INSERT INTO st.batches(ts, label, kind) VALUES(?,?,?)",
                          (time.time(), label, kind))
        return cur.lastrowid


def _plan(con, batch_id, kind, src, dst, reason, extra, undo_of=None) -> int:
    with tx(con):
        cur = con.execute(
            "INSERT INTO st.actions(batch_id, ts, kind, src, dst, reason, extra, status, undo_of) "
            "VALUES(?,?,?,?,?,?,?,'planned',?)",
            (batch_id, time.time(), kind, src, dst, reason, json.dumps(extra, ensure_ascii=False),
             undo_of))
        aid = cur.lastrowid
    _journal({"id": aid, "batch": batch_id, "ts": time.time(), "kind": kind, "src": src,
              "dst": dst, "reason": reason, "extra": extra, "status": "planned"})
    return aid


def _finish(con, aid: int, status: str, error: str | None = None, extra: dict | None = None) -> None:
    with tx(con):
        if extra is not None:
            con.execute("UPDATE st.actions SET status=?, error=?, extra=? WHERE id=?",
                        (status, error, json.dumps(extra, ensure_ascii=False), aid))
        else:
            con.execute("UPDATE st.actions SET status=?, error=? WHERE id=?", (status, error, aid))
    _journal({"id": aid, "ts": time.time(), "status": status, "error": error})


def _occ_add(con, *rels: str) -> None:
    """Remember folders for 'occ files:scan' - only those of Nextcloud sources."""
    rels = tuple(r for r in rels if r and (library_of(r) is not None and library_of(r).kind == "nextcloud"))
    if not rels:
        return
    with tx(con):
        for r in rels:
            if r:
                con.execute("INSERT OR IGNORE INTO st.occ_pending(path, added_at) VALUES(?,?)",
                            (posixpath.dirname(norm_rel(r)), time.time()))


# ---------------------------------------------------------------- fs helpers
def _chmod(path, mode: int) -> None:
    """chmod that tolerates file systems without Unix modes (NTFS, exFAT, SMB)."""
    try:
        os.chmod(path, mode)
    except OSError:
        pass


def _mkdirs(rel_dir: str) -> None:
    """Create missing directories with the mode of the existing parent."""
    p = abs_path(rel_dir)
    missing = []
    while not p.exists():
        missing.append(p)
        p = p.parent
    parent_mode = p.stat().st_mode & 0o777
    lib = library_of(rel_dir)
    for d in reversed(missing):
        os.mkdir(d, parent_mode)
        _chmod(d, parent_mode)
        sources.chown_new(d, lib, d.parent)     # Nextcloud 33:0, else the owner of the parent


def _fsync_dir(path) -> None:
    try:
        fd = os.open(path, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    except OSError:
        pass


def _free_target(rel: str) -> str:
    """Return rel, or 'name (2).ext' etc. if it already exists."""
    if not os.path.lexists(abs_path(rel)):
        return rel
    stem, ext = posixpath.splitext(rel)
    i = 2
    while os.path.lexists(abs_path(f"{stem} ({i}){ext}")):
        i += 1
    return f"{stem} ({i}){ext}"


def _sha256(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def cleanup_target(src_rel: str, day: str | None = None) -> str:
    lib = library_of(src_rel)
    if lib is None:
        raise PathError(f"outside of libraries: {src_rel}")
    day = day or f"{dt.date.today():%Y-%m-%d}"
    return posixpath.join(cleanup_root(lib), day, rel_in_library(src_rel, lib))


def _companion_rel(src_rel: str, companion: str | None) -> str | None:
    if not companion:
        return None
    c = posixpath.join(posixpath.dirname(src_rel), companion)
    return c if os.path.lexists(abs_path(c)) else None


def _move(src_rel: str, dst_rel: str, allowed: set[str]) -> None:
    src = guard_write(src_rel, allowed)
    dst = guard_write(dst_rel, allowed)
    if not src.is_file() or src.is_symlink():
        raise ActionError(M("actions.source_missing", path=src_rel))
    if os.path.lexists(dst):
        raise ActionError(M("actions.target_exists", path=dst_rel))
    lib = library_of(src_rel)
    if lib is not None and lib.kind == "webdav":   # on the server first, then the same in the mirror
        from . import webdav
        try:
            webdav.remote_move(lib, src_rel, dst_rel)
        except webdav.DavError as e:
            raise ActionError(raw_message(e)) from None
    _mkdirs(posixpath.dirname(dst_rel))
    os.rename(src, dst)  # same file system: atomic, keeps owner, mode, mtime
    _fsync_dir(dst.parent)
    _fsync_dir(src.parent)


# ---------------------------------------------------------------- file lookup
def _load_files(con, ids: list[int]) -> list[dict]:
    if not ids:
        return []
    q = ",".join("?" * len(ids))
    rows = con.execute(
        f"SELECT f.*, s.included, s.role FROM files f LEFT JOIN scope s ON s.folder=f.folder "
        f"WHERE f.id IN ({q})", ids).fetchall()
    return [dict(r) for r in rows]


def kept_paths(con=None) -> set[str]:
    """Paths marked "Keep" (flag 'keep'): never moved to the cleanup folder."""
    con = con or get_con()
    return {r[0] for r in con.execute("SELECT path FROM st.file_flags WHERE flag='keep'")}


def _check_actionable(f: dict, kept: set[str] | None = None, replace: bool = False) -> None:
    """replace=True: the only change an archive (preserve) source allows - replacing a broken
    picture by a verified intact copy."""
    if not replace:
        lib = library_of(f["path"])
        if is_preserved(lib):
            raise Preserved(M("actions.source_preserved", name=lib.name))
    if kept is not None and f["path"] in kept:
        raise ActionError(M("actions.kept"))
    if f["status"] != "present" or not f.get("scanned_at"):
        raise ActionError(M("actions.not_in_index_path", path=f['path']))
    if not f.get("included"):
        raise ActionError(M("actions.folder_not_selected", folder=f['folder']))
    if is_in_cleanup(f["path"]):
        raise ActionError(M("actions.already_in_cleanup"))
    _source_usable(f["path"])


def _source_usable(rel: str, what: str = "") -> None:
    """Actions need the file's source to be mounted (and writable unless it is only read)."""
    from . import sources
    lib = library_of(rel)
    if lib is None:
        raise ActionError(M("actions.no_source", path=rel))
    ok, why = sources.check(lib)
    if not ok:
        raise ActionError(what + M("actions.source_offline", name=lib.name, why=why))
    if not what and not lib.writable:
        raise ActionError(M("actions.source_read_only", name=lib.name))


# ---------------------------------------------------------------- remove
SOURCES = ("review", "suggestion", "person", "dupes", "broken", "manual")


def _record_dry(con, rows: list[dict]) -> None:
    """Remember what a dry run would move, for the "would be moved" list."""
    with tx(con):
        con.executemany(
            "INSERT OR REPLACE INTO st.dry_plans(src, ts, dst, kind, source, reason, file_id, copy_from, size) "
            "VALUES(:src, :ts, :dst, :kind, :source, :reason, :file_id, :copy_from, :size)",
            [{"ts": time.time(), "copy_from": None, "size": None, **r} for r in rows])


def remove_files(ids: list[int], reason: str, label: str, dry_run: bool,
                 source: str | dict | None = None) -> dict:
    """source: where the decision came from (SOURCES), one for all or {file id: source}."""
    con = get_con()
    src_of = (lambda i: source.get(i)) if isinstance(source, dict) else (lambda i: source)  # noqa: E731
    files = _load_files(con, ids)
    allowed = included_folders(con)
    day = f"{dt.date.today():%Y-%m-%d}"
    plan, errors = [], []
    reserved: set[str] = set()
    kept = kept_paths(con)
    for f in files:
        try:
            _check_actionable(f, kept)
            dst = cleanup_target(f["path"], day)
            if dst in reserved or os.path.lexists(abs_path(dst)):
                base = dst
                stem, ext = posixpath.splitext(base)
                i = 2
                while dst in reserved or os.path.lexists(abs_path(dst)):
                    dst = f"{stem} ({i}){ext}"
                    i += 1
            reserved.add(dst)
            comp = _companion_rel(f["path"], f.get("companion"))
            comp_dst = None
            if comp:
                cstem = posixpath.splitext(dst)[0]
                comp_dst = cstem + posixpath.splitext(comp)[1]
            plan.append({"id": f["id"], "src": f["path"], "dst": dst, "size": f["size"],
                         "companion": comp, "companion_dst": comp_dst})
        except (ActionError, PathError) as e:
            errors.append(_err(f, e))
    preserved = sum(1 for e in errors if e.get("preserved"))
    if dry_run:
        _record_dry(con, [{"src": p["src"], "dst": p["dst"], "kind": "move", "source": src_of(p["id"]),
                           "reason": reason, "file_id": p["id"], "size": p["size"]} for p in plan])
        return {"dry_run": True, "plan": plan, "errors": errors, "preserved": preserved}

    if preserved:
        # archive (preserve) sources: the decision is kept as "Skip" (remove column of the
        # review basket) instead of moving the file
        from . import bins
        pres = [e["id"] for e in errors if e.get("preserved")]
        for sid_ in {src_of(i) for i in pres}:
            bins.put([i for i in pres if src_of(i) == sid_], "remove", source=sid_)
    done = []
    with _lock:
        batch = _new_batch(con, label, "remove")
        for p in plan:
            extra = {"file_id": p["id"], "size": p["size"], "source": src_of(p["id"])}
            if p["companion"]:
                extra.update(companion_src=p["companion"], companion_dst=p["companion_dst"])
            aid = _plan(con, batch, "move", p["src"], p["dst"], reason, extra)
            try:
                _move(p["src"], p["dst"], allowed)
                if p["companion"]:
                    try:
                        _move(p["companion"], p["companion_dst"], allowed)
                    except Exception as e:  # keep image + mov together
                        _move(p["dst"], p["src"], allowed | {posixpath.dirname(p["src"])})
                        raise ActionError(M("actions.live_video_failed", error=raw_message(e)))
                with tx(con):
                    con.execute("UPDATE files SET status='moved' WHERE id=?", (p["id"],))
                    con.execute("DELETE FROM st.dry_plans WHERE src=?", (p["src"],))
                _finish(con, aid, "done")
                _occ_add(con, p["src"], p["dst"])
                done.append(p)
            except Exception as e:
                _finish(con, aid, "failed", raw_message(e))
                errors.append({"id": p["id"], "path": p["src"], "error": str(e)})
    return {"dry_run": False, "batch_id": batch, "done": done, "errors": errors, "preserved": preserved}


# ---------------------------------------------------------------- replace
_ANALYSIS_COLS = ["sha256", "format", "width", "height", "phash", "dhash", "rh25", "rh50", "rh75",
                  "make", "model", "taken_at", "software", "has_gps", "orientation", "integrity",
                  "severity", "analysis_ver", "integrity_detail", "gray_fraction", "intact_fraction",
                  "sharpness", "jpeg_quality", "bpp", "thumb", "duration", "fps", "codec", "vhash", "vhash_ver", "lat", "lon"]


def _restore_analysis(con, file_id: int, values: dict, path) -> None:
    """Write known analysis values for a file whose content changed by an action."""
    st = path.stat()
    with tx(con):
        con.execute(
            f"UPDATE files SET {', '.join(k + '=?' for k in _ANALYSIS_COLS)}, size=?, mtime=?, "
            f"status='present', sim_at=NULL WHERE id=?",
            (*[values.get(k) for k in _ANALYSIS_COLS], st.st_size, st.st_mtime, file_id))
        con.execute("DELETE FROM sim_pairs WHERE a=? OR b=?", (file_id, file_id))
    try:  # refresh similarity pairs for this file right away
        from .worker import compute_similar
        compute_similar(con)
    except Exception:
        pass
def _refresh_caches(con, file_id: int, *old_shas: str | None) -> None:
    """The content at a path changed (replace / undo): drop the cached previews of the old and
    the new content and write the grid thumbnail again from the file now on disk. The UI
    addresses both by content hash, so it gets new URLs and never shows the stale picture."""
    from . import imaging
    r = con.execute("SELECT path, sha256, orientation FROM files WHERE id=?", (file_id,)).fetchone()
    if not r:
        return
    for sha in {*old_shas, r["sha256"]}:
        if sha:
            try:
                (settings.previews_dir / sha[:2] / f"{sha}.webp").unlink(missing_ok=True)
            except OSError:
                pass
    if r["sha256"]:
        try:
            rel = imaging.write_thumb(str(abs_path(r["path"])), str(settings.thumbs_dir), r["sha256"], r["orientation"])
            with tx(con):
                con.execute("UPDATE files SET thumb=? WHERE id=?", (rel, file_id))
        except Exception:
            pass   # undecodable (broken original): the UI shows a placeholder


def rebuild_file(con, file_id: int) -> dict:
    """Make index entry, thumbnail and preview of one file match the file on disk again.

    Unchanged content (same SHA-256): thumbnail rewritten, preview dropped. Changed content:
    full analysis of the original (hashes, integrity, EXIF), then the same. Faces and the
    classification are keyed by content and follow automatically (missing ones are done by
    the next run)."""
    from . import imaging
    r = con.execute("SELECT * FROM files WHERE id=?", (file_id,)).fetchone()
    if not r:
        raise ActionError(M("actions.not_in_index"))
    p = abs_path(r["path"])
    if not p.exists():
        raise ActionError(M("actions.file_not_found"))
    old_sha = r["sha256"]
    sha = _sha256(p)
    changed = sha != old_sha
    if changed:
        prefs = get_prefs(con)
        res = imaging.analyze(str(p), str(settings.thumbs_dir), prefs.get("gray_min_fraction", 0.04))
        from .db import u64_to_i64
        for k in ("phash", "dhash", "rh25", "rh50", "rh75"):
            if res.get(k) is not None:
                res[k] = u64_to_i64(res[k])
        _restore_analysis(con, file_id, {k: res.get(k, r[k]) for k in _ANALYSIS_COLS}, p)
    else:
        st = p.stat()
        if st.st_size != r["size"] or st.st_mtime != r["mtime"]:
            with tx(con):
                con.execute("UPDATE files SET size=?, mtime=? WHERE id=?", (st.st_size, st.st_mtime, file_id))
    _refresh_caches(con, file_id, old_sha)
    t = con.execute("SELECT thumb FROM files WHERE id=?", (file_id,)).fetchone()["thumb"]
    ok = bool(t) and imaging.thumb_ok(settings.thumbs_dir / t)
    return {"id": file_id, "changed": changed, "sha256": sha, "thumb_ok": ok}


def repair_replaced(con=None) -> dict:
    """One-time repair: rebuild index entry, thumbnail and preview of every file that was ever
    replaced (or whose replacement was undone), see the action log."""
    con = con or get_con()
    ids = set()
    for (extra,) in con.execute("SELECT extra FROM st.actions WHERE kind='replace'"):
        try:
            fid = json.loads(extra or "{}").get("file_id")
        except ValueError:
            fid = None
        if fid:
            ids.add(int(fid))
    out = {"files": len(ids), "changed": 0, "errors": []}
    for fid in sorted(ids):
        try:
            if rebuild_file(con, fid)["changed"]:
                out["changed"] += 1
        except Exception as e:
            out["errors"].append({"id": fid, "error": str(e)[:200]})
    return out


_FORMAT_FAMILY = {"JPEG": "jpeg", "MPO": "jpeg", "PNG": "png", "HEIF": "heif", "WEBP": "webp",
                  "GIF": "gif"}
_EXT_FAMILY = {".jpg": "jpeg", ".jpeg": "jpeg", ".png": "png", ".heic": "heif", ".heif": "heif",
               ".webp": "webp", ".gif": "gif"}


def _family(f: dict, unknown: str = "?") -> str:
    """Format family; a broken file whose format cannot be read counts by its extension."""
    if f.get("format"):
        return _FORMAT_FAMILY.get(f["format"], unknown)
    return _EXT_FAMILY.get(posixpath.splitext(f["path"])[1].lower(), unknown)


class NeedsConfirm(ActionError):
    """Replacement below the similarity threshold: allowed only after an explicit confirmation."""


def replace_file(broken_id: int, cand_id: int, reason: str, dry_run: bool, confirm_unsure: bool = False) -> dict:
    con = get_con()
    files = {f["id"]: f for f in _load_files(con, [broken_id, cand_id])}
    if broken_id not in files or cand_id not in files:
        raise ActionError(M("actions.file_not_found"))
    b, c = files[broken_id], files[cand_id]
    _check_actionable(b, replace=True)
    if getattr(library_of(b["path"]), "kind", "") == "webdav":
        raise ActionError(M("actions.replace_webdav"))
    archive = is_preserved(library_of(b["path"]))
    if c["status"] != "present" or not c.get("included"):
        raise ActionError(M("actions.replacement_unavailable"))
    if c["integrity"] != "ok":
        raise ActionError(M("actions.replacement_broken"))
    _source_usable(c["path"], M("actions.replacement_unreachable"))      # only read: may be a read-only source
    from .broken import visual_similarity
    from .catalog import get_catalog
    cat = get_catalog()
    if broken_id in cat.files and cand_id in cat.files:
        sim = visual_similarity(cat.files[broken_id], cat.files[cand_id])
        need = float(get_prefs(con).get("replace_min_similarity", 0.9))
        if (sim is None or sim < need) and not confirm_unsure:
            if sim is None:
                raise NeedsConfirm(M("actions.replace_unsure_unknown", need=round(need * 100)))
            raise NeedsConfirm(M("actions.replace_unsure", sim=round(sim * 100), need=round(need * 100)))
        if sim is not None and sim < need:
            reason = f"{reason} {M('actions.reason_unsure', sim=round(sim * 100))}"
        elif sim is None:
            reason = f"{reason} {M('actions.reason_unknown')}"
    if _family(b) != _family(c, "!"):
        raise ActionError(M("actions.format_mismatch", a=b['format'] or M("actions.unreadable"), b=c['format']))
    allowed = included_folders(con)
    if archive:
        return _replace_preserved(con, b, c, reason, dry_run, allowed)
    dst_broken = _free_target(cleanup_target(b["path"]))
    plan = {"broken": b["path"], "broken_to": dst_broken, "copy_from": c["path"],
            "copy_to": b["path"], "size_broken": b["size"], "size_copy": c["size"]}
    if dry_run:
        _record_dry(con, [{"src": b["path"], "dst": dst_broken, "kind": "replace", "source": "broken",
                           "reason": reason, "file_id": b["id"], "copy_from": c["path"], "size": b["size"]}])
        return {"dry_run": True, "plan": plan}

    with _lock:
        batch = _new_batch(con, M("actions.batch_replace", name=posixpath.basename(b['path'])), "replace")
        extra = {"file_id": b["id"], "cand_id": c["id"], "broken_to": dst_broken,
                 "copy_from": c["path"], "sha_copy": c["sha256"], "sha_broken": b["sha256"],
                 "orig": {k: b[k] for k in _ANALYSIS_COLS}}
        aid = _plan(con, batch, "replace", b["path"], dst_broken, reason, extra)
        src_abs = guard_write(b["path"], allowed)
        tmp_rel = posixpath.join(posixpath.dirname(b["path"]),
                                 f".koalasift-tmp-{os.getpid()}-{int(time.time() * 1000)}")
        tmp_abs = guard_write(tmp_rel, allowed | {posixpath.dirname(tmp_rel)})
        try:
            mode = src_abs.stat().st_mode & 0o777
            cand_abs = abs_path(c["path"])
            shutil.copyfile(cand_abs, tmp_abs)
            try:
                shutil.copystat(cand_abs, tmp_abs)  # keeps mtime of the healthy copy
            except OSError:
                st = os.stat(cand_abs)
                os.utime(tmp_abs, ns=(st.st_atime_ns, st.st_mtime_ns))
            _chmod(tmp_abs, mode)
            try:                                  # the copy belongs to whom the replaced file belonged
                st_b = src_abs.stat()
                os.chown(tmp_abs, st_b.st_uid, st_b.st_gid)
            except OSError:
                pass                              # NTFS / exFAT: no owners
            with open(tmp_abs, "rb") as fh:
                os.fsync(fh.fileno())
            if _sha256(tmp_abs) != c["sha256"]:
                raise ActionError(M("actions.copy_mismatch"))
            _move(b["path"], dst_broken, allowed)
            try:
                if os.path.lexists(src_abs):
                    raise ActionError(M("actions.orig_occupied"))
                os.rename(tmp_abs, src_abs)
                _fsync_dir(src_abs.parent)
            except Exception:
                _move(dst_broken, b["path"], allowed | {posixpath.dirname(b["path"])})
                raise
            _restore_analysis(con, b["id"], {k: c[k] for k in _ANALYSIS_COLS}, src_abs)
            _refresh_caches(con, b["id"], b["sha256"])
            with tx(con):
                con.execute("DELETE FROM st.dry_plans WHERE src=?", (b["path"],))
            _finish(con, aid, "done")
            _occ_add(con, b["path"], dst_broken)
        except Exception as e:
            if os.path.lexists(tmp_abs):
                os.unlink(tmp_abs)  # our own temporary copy
            _finish(con, aid, "failed", raw_message(e))
            raise ActionError(raw_message(e))
    return {"dry_run": False, "batch_id": batch, "plan": plan}


def _copy_verified(src, dst, sha: str | None = None) -> str:
    """Copy src to dst (bytes, mtime, mode), flush to disk and return the SHA-256 of the copy;
    with ``sha`` the copy must match it."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dst)
    try:
        shutil.copystat(src, dst)
    except OSError:
        st = os.stat(src)
        os.utime(dst, ns=(st.st_atime_ns, st.st_mtime_ns))
    with open(dst, "rb") as fh:
        os.fsync(fh.fileno())
    got = _sha256(dst)
    if sha is not None and got != sha:
        raise ActionError(M("actions.copy_mismatch"))
    return got


def _replace_preserved(con, b: dict, c: dict, reason: str, dry_run: bool, allowed: set[str]) -> dict:
    """Replace in an archive (preserve) source: the broken original is not moved anywhere in the
    source. Its bytes go to a backup in the data folder (verified), then the intact copy takes
    its place in one atomic rename. Undo writes the backup back."""
    day = f"{dt.date.today():%Y-%m-%d}"
    lib = library_of(b["path"])
    backup_rel = posixpath.join(day, f"{int(time.time() * 1000)}-{b['id']}",
                                (lib.prefix.lstrip(":") or "source"), rel_in_library(b["path"], lib))
    plan = {"broken": b["path"], "broken_to": None, "backup": True, "copy_from": c["path"],
            "copy_to": b["path"], "size_broken": b["size"], "size_copy": c["size"]}
    if dry_run:
        _record_dry(con, [{"src": b["path"], "dst": "", "kind": "replace", "source": "broken",
                           "reason": reason, "file_id": b["id"], "copy_from": c["path"], "size": b["size"]}])
        return {"dry_run": True, "plan": plan}
    with _lock, allow_preserved():
        batch = _new_batch(con, M("actions.batch_replace", name=posixpath.basename(b['path'])), "replace")
        extra = {"file_id": b["id"], "cand_id": c["id"], "backup": backup_rel, "archive": True,
                 "copy_from": c["path"], "sha_copy": c["sha256"], "sha_broken": b["sha256"],
                 "orig": {k: b[k] for k in _ANALYSIS_COLS}}
        aid = _plan(con, batch, "replace", b["path"], None, reason, extra)
        src_abs = guard_write(b["path"], allowed)
        tmp_rel = posixpath.join(posixpath.dirname(b["path"]),
                                 f".koalasift-tmp-{os.getpid()}-{int(time.time() * 1000)}")
        tmp_abs = guard_write(tmp_rel, allowed | {posixpath.dirname(tmp_rel)})
        bak = _backup_abs(backup_rel)
        try:
            st_b = src_abs.stat()
            extra["sha_broken_file"] = _copy_verified(src_abs, bak)   # exact bytes of the original
            _copy_verified(abs_path(c["path"]), tmp_abs, c["sha256"])
            _chmod(tmp_abs, st_b.st_mode & 0o777)
            try:
                os.chown(tmp_abs, st_b.st_uid, st_b.st_gid)
            except OSError:
                pass
            os.replace(tmp_abs, src_abs)          # atomic: the path is never empty
            _fsync_dir(src_abs.parent)
            _restore_analysis(con, b["id"], {k: c[k] for k in _ANALYSIS_COLS}, src_abs)
            _refresh_caches(con, b["id"], b["sha256"])
            with tx(con):
                con.execute("DELETE FROM st.dry_plans WHERE src=?", (b["path"],))
            _finish(con, aid, "done", extra=extra)
            _occ_add(con, b["path"])
        except Exception as e:
            if os.path.lexists(tmp_abs):
                os.unlink(tmp_abs)
            _finish(con, aid, "failed", raw_message(e))
            raise ActionError(raw_message(e))
    return {"dry_run": False, "batch_id": batch, "plan": plan}


def list_archive_backups() -> list[dict]:
    """Originals kept in the data folder after a replace in an archive source (still undoable)."""
    con = get_con()
    out = []
    for r in con.execute("SELECT * FROM st.actions WHERE kind='replace' AND status='done' ORDER BY id DESC"):
        extra = json.loads(r["extra"] or "{}")
        if not extra.get("archive") or not extra.get("backup"):
            continue
        bak = _backup_abs(extra["backup"])
        out.append({"action_id": r["id"], "path": r["src"], "ts": r["ts"], "reason": r["reason"],
                    "copy_from": extra.get("copy_from"), "backup": f"{BACKUP_DIR}/{extra['backup']}",
                    "bytes": bak.stat().st_size if bak.is_file() else 0, "present": bak.is_file()})
    return out


# ---------------------------------------------------------------- organize (folder structure)
def _relocate_row(con, file_id: int, old: str, new: str) -> None:
    """The file at ``old`` now lives at ``new``: move its index entry and the decisions stored
    by path. A stale entry at the new path (e.g. a file that was there and is gone) is dropped."""
    with tx(con):
        con.execute("DELETE FROM files WHERE path=? AND id != ? AND status != 'present'", (new, file_id))
        con.execute("UPDATE files SET path=?, folder=?, name=? WHERE id=?",
                    (new, posixpath.dirname(new), posixpath.basename(new), file_id))
        for table in ("st.file_flags", "st.review_bin"):
            con.execute(f"UPDATE OR REPLACE {table} SET path=? WHERE path=?", (new, old))


def organize_files(moves: list[dict], allowed_new: set[str], label: str) -> dict:
    """Carry out the moves of a folder structure plan (organize.plan) as one batch.

    allowed_new: target folders below the selected base folder (checked by the caller); they
    are writable in addition to the selected folders."""
    from .scope import recompute_scope
    con = get_con()
    allowed = included_folders(con) | allowed_new
    done, errors = [], []
    with _lock:
        batch = _new_batch(con, label, "organize")
        for m in moves:
            extra = {"file_id": m["file_id"]}
            if m.get("companion"):
                extra.update(companion_src=m["companion"], companion_dst=m["companion_dst"])
            aid = _plan(con, batch, "organize", m["src"], m["dst"], M("actions.reason_organized"), extra)
            try:
                f = _load_files(con, [m["file_id"]])
                if not f or f[0]["path"] != m["src"] or f[0]["status"] != "present":
                    raise ActionError(M("actions.not_in_index_path", path=m["src"]))
                lib = library_of(m["src"])
                if is_preserved(lib):
                    raise Preserved(M("actions.source_preserved", name=lib.name))
                _move(m["src"], m["dst"], allowed)
                if m.get("companion"):
                    try:
                        _move(m["companion"], m["companion_dst"], allowed)
                    except Exception as e:      # keep picture and video together
                        _move(m["dst"], m["src"], allowed | {posixpath.dirname(m["src"])})
                        raise ActionError(M("actions.live_video_failed", error=raw_message(e)))
                _relocate_row(con, m["file_id"], m["src"], m["dst"])
                _finish(con, aid, "done")
                _occ_add(con, m["src"], m["dst"])
                done.append(m)
            except Exception as e:
                _finish(con, aid, "failed", raw_message(e))
                errors.append({"id": m["file_id"], "path": m["src"], "error": str(e)})
        recompute_scope(con)
    return {"dry_run": False, "batch_id": batch, "done": done, "errors": errors}


# ---------------------------------------------------------------- undo
def undo_action(action_id: int) -> dict:
    """Undo puts things back as they were; in an archive (preserve) source that is allowed too
    (it never removes anything there)."""
    con = get_con()
    with _lock, allow_preserved():
        a = con.execute("SELECT * FROM st.actions WHERE id=?", (action_id,)).fetchone()
        if not a:
            raise ActionError(M("actions.action_not_found"))
        if a["status"] != "done" or a["kind"] not in ("move", "replace", "reset", "organize", "redate"):
            raise ActionError(M("actions.cannot_undo"))
        extra = json.loads(a["extra"] or "{}")
        if a["kind"] == "redate":  # capture date: the old modification time comes back
            from . import dates
            uid = _plan(con, a["batch_id"], "undo", a["src"], None,
                        M("actions.undo_reason", id=str(action_id)), {"undo_of": action_id}, undo_of=action_id)
            try:
                guard_write(a["src"], None)
                dates.undo_mtime(con, dict(a), extra)
            except Exception as e:
                _finish(con, uid, "failed", raw_message(e))
                raise ActionError(raw_message(e))
            with tx(con):
                con.execute("UPDATE st.actions SET status='undone' WHERE id=?", (action_id,))
            _finish(con, uid, "done")
            return {"ok": True}
        if a["kind"] == "reset":   # review reset: only flags, no files
            from . import review_state
            uid = _plan(con, a["batch_id"], "undo", a["src"], None,
                        M("actions.undo_reason", id=str(action_id)), {"undo_of": action_id}, undo_of=action_id)
            n = review_state.undo_reset(con, a)
            with tx(con):
                con.execute("UPDATE st.actions SET status='undone' WHERE id=?", (action_id,))
            _finish(con, uid, "done", extra={"undo_of": action_id, "restored": n})
            return {"ok": True, "restored": n}
        allowed = included_folders(con) | {posixpath.dirname(a["src"])}
        uid = _plan(con, a["batch_id"], "undo", a["dst"], a["src"],
                    M("actions.undo_reason", id=str(action_id)), {"undo_of": action_id}, undo_of=action_id)
        try:
            if a["kind"] == "organize":       # back to the old folder, index entry with it
                if os.path.lexists(abs_path(a["src"])):
                    raise ActionError(M("actions.orig_taken", path=a['src']))
                _move(a["dst"], a["src"], allowed | {posixpath.dirname(a["dst"])})
                if extra.get("companion_dst"):
                    try:
                        _move(extra["companion_dst"], extra["companion_src"], allowed | {posixpath.dirname(a["dst"])})
                    except Exception as e:
                        _finish(con, uid, "done", M("actions.undo_video_failed", error=raw_message(e)))
                if extra.get("file_id"):
                    _relocate_row(con, extra["file_id"], a["dst"], a["src"])
                from .scope import recompute_scope
                recompute_scope(con)
            elif a["kind"] == "move":
                if os.path.lexists(abs_path(a["src"])):
                    raise ActionError(M("actions.orig_taken", path=a['src']))
                _move(a["dst"], a["src"], allowed)
                if extra.get("companion_dst"):
                    try:
                        _move(extra["companion_dst"], extra["companion_src"], allowed)
                    except Exception as e:
                        _finish(con, uid, "done", M("actions.undo_video_failed", error=raw_message(e)))
                with tx(con):
                    con.execute("UPDATE files SET status='present' WHERE id=?",
                                (extra.get("file_id"),))
            elif extra.get("backup"):  # replace in an archive: write the backed-up original back
                cur = guard_write(a["src"], allowed)
                if not cur.exists():
                    raise ActionError(M("actions.replaced_missing"))
                if _sha256(cur) != extra.get("sha_copy"):
                    raise ActionError(M("actions.orig_changed"))
                bak = _backup_abs(extra["backup"])
                if not bak.is_file():
                    raise ActionError(M("actions.backup_missing"))
                tmp_rel = posixpath.join(posixpath.dirname(a["src"]),
                                         f".koalasift-tmp-{os.getpid()}-{int(time.time() * 1000)}")
                tmp_abs = guard_write(tmp_rel, allowed)
                st_c = cur.stat()
                try:
                    _copy_verified(bak, tmp_abs, extra.get("sha_broken_file"))
                    _chmod(tmp_abs, st_c.st_mode & 0o777)
                    try:
                        os.chown(tmp_abs, st_c.st_uid, st_c.st_gid)
                    except OSError:
                        pass
                    os.replace(tmp_abs, cur)
                    _fsync_dir(cur.parent)
                except Exception:
                    if os.path.lexists(tmp_abs):
                        os.unlink(tmp_abs)
                    raise
                bak.unlink()                        # the original is back in place
                if extra.get("orig"):
                    _restore_analysis(con, extra["file_id"], extra["orig"], cur)
                _refresh_caches(con, extra["file_id"], extra.get("sha_copy"), extra.get("sha_broken"))
            else:  # replace
                cur = abs_path(a["src"])
                if not cur.exists():
                    raise ActionError(M("actions.replaced_missing"))
                if _sha256(cur) != extra.get("sha_copy"):
                    raise ActionError(M("actions.orig_changed"))
                guard_write(a["src"], allowed)
                guard_write(a["dst"], allowed)
                # our own copy of the healthy file: the backup still exists, so removing it is safe
                os.unlink(cur)
                _move(a["dst"], a["src"], allowed)
                if extra.get("orig"):
                    _restore_analysis(con, extra["file_id"], extra["orig"], abs_path(a["src"]))
                else:
                    with tx(con):
                        con.execute("UPDATE files SET scanned_at=NULL, sim_at=NULL WHERE id=?",
                                    (extra.get("file_id"),))
                _refresh_caches(con, extra["file_id"], extra.get("sha_copy"), extra.get("sha_broken"))
            with tx(con):
                con.execute("UPDATE st.actions SET status='undone' WHERE id=?", (action_id,))
            _finish(con, uid, "done")
            _occ_add(con, a["src"], a["dst"])
            return {"ok": True}
        except Exception as e:
            _finish(con, uid, "failed", raw_message(e))
            raise ActionError(raw_message(e))


def undo_batch(batch_id: int) -> dict:
    con = get_con()
    ids = [r[0] for r in con.execute(
        "SELECT id FROM st.actions WHERE batch_id=? AND status='done' AND kind IN ('move','replace','reset','organize','redate') "
        "ORDER BY id DESC", (batch_id,))]
    ok, errors = 0, []
    for i in ids:
        try:
            undo_action(i)
            ok += 1
        except ActionError as e:
            errors.append({"id": i, "error": str(e)})
    return {"undone": ok, "errors": errors}


# ---------------------------------------------------------------- flags
def set_flag(ids: list[int], flag: str, on: bool = True) -> int:
    con = get_con()
    files = _load_files(con, ids)
    with tx(con):
        for f in files:
            if on:
                con.execute("INSERT OR REPLACE INTO st.file_flags(path, sha256, flag, at) "
                            "VALUES(?,?,?,?)", (f["path"], f["sha256"] or "", flag, time.time()))
            else:
                con.execute("DELETE FROM st.file_flags WHERE path=? AND flag=?", (f["path"], flag))
    return len(files)


# ---------------------------------------------------------------- cleanup area
def list_cleanup() -> list[dict]:
    out = []
    for lib in settings.libraries:
        root_rel = cleanup_root(lib)
        root = abs_path(root_rel)
        if not root.is_dir():
            continue
        for d in sorted(os.scandir(root), key=lambda e: e.name, reverse=True):
            if not d.is_dir(follow_symlinks=False):
                continue
            n = b = 0
            for dp, _dn, fn in os.walk(d.path):
                for name in fn:
                    try:
                        b += os.lstat(os.path.join(dp, name)).st_size
                        n += 1
                    except OSError:
                        pass
            out.append({"path": posixpath.join(root_rel, d.name), "library": lib.name,
                        "name": d.name, "files": n, "bytes": b})
    return out


def purge(paths: list[str], confirm: str, dry_run: bool) -> dict:
    if confirm not in ("DELETE", "LÖSCHEN"):         # the word the UI asks for (EN / DE)
        raise ActionError(M("actions.confirm_missing"))
    con = get_con()
    valid = {e["path"]: e for e in list_cleanup()}
    targets = []
    for p in paths:
        p = norm_rel(p)
        if p in valid:
            targets.append(valid[p])
            continue
        # a single file inside a date folder (page "Cleanup")
        a = abs_path(p)
        parent = posixpath.dirname(p)
        if not (is_in_cleanup(p) and any(parent == v or parent.startswith(v + "/") for v in valid)
                and a.is_file() and not a.is_symlink()):
            raise ActionError(M("actions.not_cleanup_target", path=p))
        targets.append({"path": p, "name": posixpath.basename(p), "files": 1, "bytes": a.stat().st_size,
                        "file": True})
    for t in targets:
        lib = library_of(t["path"])
        if lib is not None and lib.kind == "webdav":   # deleting in a cloud: done there, not by KoalaSift
            raise ActionError(M("actions.purge_webdav", name=lib.name))
        if is_preserved(lib):                 # archive: nothing is ever deleted there
            raise Preserved(M("actions.purge_preserved", name=lib.name))
    if dry_run:
        return {"dry_run": True, "plan": targets}
    with _lock:
        batch = _new_batch(con, M("actions.batch_purge"), "purge")
        for t in targets:
            guard_write(t["path"], None)
            aid = _plan(con, batch, "purge", t["path"], None, M("actions.reason_purged"),
                        {"files": t["files"], "bytes": t["bytes"]})
            try:
                if t.get("file"):
                    os.unlink(abs_path(t["path"]))
                    _finish(con, aid, "done")
                    _occ_add(con, t["path"])
                    with tx(con):
                        con.execute("UPDATE st.actions SET status='purged' WHERE kind IN ('move','replace') "
                                    "AND status='done' AND dst=?", (t["path"],))
                    continue
                shutil.rmtree(abs_path(t["path"]))
                _finish(con, aid, "done")
                _occ_add(con, t["path"])        # rescan the parent: the date folder is gone
                with tx(con):
                    con.execute(
                        "UPDATE st.actions SET status='purged' WHERE kind IN ('move','replace') "
                        "AND status='done' AND (dst LIKE ? ESCAPE '\\')",
                        (t["path"].replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
                         + "/%",))
            except Exception as e:
                _finish(con, aid, "failed", raw_message(e))
                raise ActionError(raw_message(e))
    return {"dry_run": False, "batch_id": batch, "purged": targets}


def actions_list(limit: int = 200, offset: int = 0) -> list[dict[str, Any]]:
    con = get_con()
    rows = con.execute(
        "SELECT a.*, b.label AS batch_label FROM st.actions a LEFT JOIN st.batches b "
        "ON b.id=a.batch_id ORDER BY a.id DESC LIMIT ? OFFSET ?", (limit, offset)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["extra"] = json.loads(d["extra"] or "{}")
        for k in ("src", "reason", "error", "batch_label"):     # stored i18n markers
            d[k] = render(d.get(k))
        out.append(d)
    return out
