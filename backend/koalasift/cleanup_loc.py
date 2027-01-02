# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Where the cleanup folder (the trash) of a source lies.

Default, unchanged: on the source itself, ``<source>/_KoalaSift-Cleanup/<date>/<path>``.
Alternative: a fixed folder inside KS_ALLOWED_ROOTS (e.g. one central trash) with a subfolder per
source: ``<folder>/<source>/<date>/<path>``. Global default in the settings (pref cleanup_dir),
per source a different value (st.sources.cleanup_dir: NULL = default, '' = on the source, a path).

Stored paths do not change: a picture in the cleanup folder keeps its index-style path
``<prefix>/_KoalaSift-Cleanup/<date>/<path>`` in the action log and the journal, and
paths.abs_path() maps it to the central folder when the source uses one. Undo, the cleanup view,
restore and delete therefore work the same for both places, also after the drive came back under
another mount path. Moves across drives copy, verify the SHA-256 and only then remove the original
(actions._move). The central folder must not lie inside a source, the data folder, a library or an
album export target, so it is never scanned.
"""
from __future__ import annotations

import errno
import logging
import os
import shutil
import time
from pathlib import Path

from .config import Library, settings
from .db import get_con, get_prefs, set_prefs, tx
from .i18n import M, tr

log = logging.getLogger("koalasift.cleanup_loc")

_cache: dict = {"t": 0.0, "map": {}}
TTL = 3.0


def invalidate() -> None:
    _cache["t"] = 0.0


def _slug(lib: Library) -> str:
    return lib.prefix.lstrip(":").replace("/", "-") or f"source-{lib.sid}"


def _raw(con=None) -> tuple[str, dict]:
    con = con or get_con()
    glob = (get_prefs(con).get("cleanup_dir") or "").strip()
    own = {}
    try:
        for r in con.execute("SELECT id, cleanup_dir FROM st.sources"):
            own[r[0]] = r[1]
    except Exception:
        pass
    return glob, own


def effective_dir(lib: Library, con=None) -> str:
    """'' = on the source, else the central folder (without the source's subfolder)."""
    if lib is None or lib.kind == "webdav":          # a cloud keeps its own trash
        return ""
    now = time.time()
    if now - _cache["t"] > TTL:
        glob, own = _raw(con)
        _cache.update(t=now, glob=glob, own=own)
    v = _cache["own"].get(lib.sid)
    return (_cache["glob"] if v is None else v) or ""


def central_root(lib: Library, con=None) -> Path | None:
    """Folder that stands for ``<source>/_KoalaSift-Cleanup`` when the source uses a central one."""
    d = effective_dir(lib, con)
    return Path(d) / _slug(lib) if d else None


def public(lib: Library, con=None) -> dict:
    con = con or get_con()
    glob, own = _raw(con)
    v = own.get(lib.sid)
    eff = effective_dir(lib, con)
    return {"cleanup_dir": eff, "cleanup_own": v is not None and (v or "") != glob,
            "cleanup_setting": v, "cleanup_same_drive": same_drive(lib, eff)}


def same_drive(lib: Library, d: str) -> bool:
    if not d:
        return True
    try:
        return os.stat(d).st_dev == os.stat(lib.root).st_dev
    except OSError:
        return False


def _real_inside(p: str, root: str) -> bool:
    return p == root or p.startswith(root.rstrip("/") + "/")


def validate_dir(path: str, what: str = "cleanup") -> str:
    """Shared check for KoalaSift's own folders outside the sources (central cleanup folder,
    folder for replaced originals): inside KS_ALLOWED_ROOTS, existing, writable, not inside a
    source (or a parent of one), the data folder, a library or an album export target."""
    from . import sources
    path = (path or "").strip()
    if not path:
        return ""
    rp = sources.check_allowed(path)                  # SourceError outside KS_ALLOWED_ROOTS
    if not os.path.isdir(rp):
        raise sources.SourceError(tr("sources.folder_not_found", path=path))
    data = os.path.realpath(str(settings.data_dir))
    if _real_inside(rp, data):
        raise sources.SourceError(tr("cleanup_loc.in_data"))
    for lib in sources.libraries():
        root = os.path.realpath(lib.root) if lib.kind != "webdav" else None
        if root and (_real_inside(rp, root) or _real_inside(root, rp)):
            raise sources.SourceError(tr("cleanup_loc.in_source", name=lib.name))
    con = get_con()
    targets = []
    try:
        targets += [(r[0], r[1]) for r in con.execute("SELECT name, path FROM st.libraries")]
        targets += [(r[0], r[1]) for r in con.execute("SELECT name, export_dir FROM st.albums WHERE export_dir IS NOT NULL")]
    except Exception:
        pass
    ap = get_prefs(con).get("album_export_path") or ""
    if ap:
        targets.append((tr("cleanup_loc.album_export"), ap))
    for name, t in targets:
        if not t:
            continue
        rt = os.path.realpath(t)
        if _real_inside(rp, rt) or _real_inside(rt, rp):
            raise sources.SourceError(tr("cleanup_loc.in_target", name=name))
    try:
        ro = bool(os.statvfs(rp).f_flag & os.ST_RDONLY)
    except OSError:
        ro = False
    from .replaced import can_write
    if ro or not can_write(rp):
        raise sources.SourceError(tr("replaced.store_unwritable", path=rp))
    return rp


# ---------------------------------------------------------------- moving files (same / other drive)
def _sha(p) -> str:
    import hashlib
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def move_file(src: Path, dst: Path) -> str:
    """rename on the same drive; else copy, fsync, verify the SHA-256, then remove the original.
    Returns 'rename' or 'copy'."""
    if os.path.lexists(dst):
        raise FileExistsError(str(dst))
    try:
        os.rename(src, dst)
        return "rename"
    except OSError as e:
        if e.errno != errno.EXDEV:
            raise
    sha = _sha(src)
    part = dst.with_name(dst.name + ".koalasift-part")
    try:
        shutil.copyfile(src, part)
        try:
            shutil.copystat(src, part)
        except OSError:
            pass
        with open(part, "rb") as fh:
            os.fsync(fh.fileno())
        if _sha(part) != sha:
            raise OSError(errno.EIO, "checksum of the copy differs")
        os.rename(part, dst)
    except Exception:
        if os.path.lexists(part):
            os.unlink(part)
        raise
    os.unlink(src)
    return "copy"


def _files(root: Path) -> list[Path]:
    out = []
    if root and root.is_dir():
        for dp, _dn, fn in os.walk(root):
            out += [Path(dp) / n for n in fn if not os.path.islink(os.path.join(dp, n))]
    return out


def _current_root(lib: Library) -> Path:
    from .paths import abs_path, cleanup_root
    return abs_path(cleanup_root(lib))


def _root_for(lib: Library, d: str) -> Path:
    from .paths import cleanup_name
    return Path(d) / _slug(lib) if d else Path(lib.root) / cleanup_name(lib, on_source=True)


def change(sid: int | None, new_dir: str | None, move: bool, preview: bool) -> dict:
    """Change the cleanup location of one source (sid; new_dir None = follow the default) or the
    global default (sid None). Existing contents stay or move (same copy / verify rules); the
    stored paths stay valid because they are location independent. The dry run applies: with
    files to move nothing happens while it is on."""
    from . import sources
    con = get_con()
    new = validate_dir(new_dir) if new_dir else ""
    glob, own = _raw(con)
    if sid is not None:
        lib = sources.by_id(sid)
        if not lib:
            raise sources.SourceError(tr("sources.not_found"))
        if lib.kind == "webdav":
            raise sources.SourceError(tr("cleanup_loc.webdav"))
        libs = [lib]
        target = {lib.sid: (glob if new_dir is None else new)}
    else:
        libs = [lib for lib in sources.libraries() if lib.kind != "webdav" and own.get(lib.sid) is None]
        target = {lib.sid: new for lib in libs}
    plan = []
    for lib in libs:
        old_root = _current_root(lib)
        new_root = _root_for(lib, target[lib.sid])
        if os.path.realpath(old_root) == os.path.realpath(new_root):
            continue
        fs = _files(old_root)
        plan.append({"source": lib.name, "sid": lib.sid, "from": str(old_root), "to": str(new_root),
                     "files": len(fs), "bytes": sum(p.stat().st_size for p in fs),
                     "same_drive": same_drive(lib, target[lib.sid]) if target[lib.sid] else True,
                     "online": sources.online(lib),
                     "foreign_hint": bool(target[lib.sid]) and lib.kind == "folder",
                     "nextcloud_hint": bool(target[lib.sid]) and lib.kind == "nextcloud"})
    need_move = move and any(p["files"] for p in plan)
    if preview or (need_move and get_prefs(con).get("dry_run")):
        return {"dry_run": not preview, "preview": True, "plan": plan}
    moved, errors = 0, []
    if need_move:
        for p in plan:
            if not p["files"]:
                continue
            if not p["online"]:
                errors.append({"source": p["source"], "error": tr("replaced.offline", name=p["source"])})
                continue
            old_root, new_root = Path(p["from"]), Path(p["to"])
            for f in _files(old_root):
                dst = new_root / f.relative_to(old_root)
                try:
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    move_file(f, dst)
                    moved += 1
                except Exception as e:
                    errors.append({"source": p["source"], "file": str(f.relative_to(old_root)), "error": str(e)[:200]})
            _prune_tree(old_root)
        if errors:                              # setting unchanged: everything is still found where it was
            return {"dry_run": False, "moved": moved, "errors": errors, "plan": plan, "changed": False}
    if sid is not None:
        with tx(con):
            con.execute("UPDATE st.sources SET cleanup_dir=? WHERE id=?", (None if new_dir is None else new, sid))
    else:
        set_prefs({"cleanup_dir": new}, con)
    invalidate()
    _clear_name_cache()
    return {"dry_run": False, "moved": moved, "errors": [], "plan": plan, "changed": True}


def _clear_name_cache() -> None:
    from . import paths
    paths._cleanup_cache.clear()


def _prune_tree(root: Path) -> None:
    """Remove empty folders below root, and root itself when it became empty."""
    if not root.is_dir():
        return
    for dp, _dn, _fn in sorted(os.walk(root), key=lambda x: -len(x[0])):
        try:
            os.rmdir(dp)
        except OSError:
            pass


# ---------------------------------------------------------------- automatic emptying
def expire(con=None, now: float | None = None) -> int:
    """pref cleanup_keep_days (0 = off): delete pictures that have been in a cleanup folder for
    more than N days - only files KoalaSift moved there (action log), never while the dry run is
    on, never in archive or cloud sources. Returns the number of files deleted."""
    from . import actions
    from .paths import abs_path, is_in_cleanup, is_preserved, library_of
    con = con or get_con()
    prefs = get_prefs(con)
    days = int(prefs.get("cleanup_keep_days") or 0)
    if days <= 0 or prefs.get("dry_run"):
        return 0
    limit = (now or time.time()) - days * 86400
    paths = []
    for r in con.execute("SELECT dst FROM st.actions WHERE kind='move' AND status='done' AND ts < ? AND dst IS NOT NULL", (limit,)):
        p = r[0]
        lib = library_of(p)
        if lib is None or lib.kind == "webdav" or is_preserved(lib) or not is_in_cleanup(p):
            continue
        try:
            a = abs_path(p)
        except Exception:
            continue
        if a.is_file() and not a.is_symlink():
            paths.append(p)
    if not paths:
        return 0
    n = 0
    for i in range(0, len(paths), 200):
        try:
            r = actions.purge(paths[i:i + 200], "DELETE", False, reason=M("cleanup_loc.reason_expired", days=days))
            n += len(r.get("purged") or [])
        except Exception:
            log.exception("automatic emptying of the cleanup folders failed")
            break
    return n


def sizes(con=None) -> list[dict]:
    """Files and bytes in the cleanup folder of every source (Cleanup view)."""
    from . import sources
    out = []
    for lib in sources.libraries():
        if lib.kind == "webdav":
            continue
        root = _current_root(lib)
        fs = _files(root) if sources.online(lib) or central_root(lib) else []
        out.append({"sid": lib.sid, "name": lib.name, "files": len(fs), "bytes": sum(p.stat().st_size for p in fs),
                    "central": bool(central_root(lib)), "where": str(root)})
    return out
