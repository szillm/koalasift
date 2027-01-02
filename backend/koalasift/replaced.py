# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Replaced originals: where a broken picture goes when "Ersetzen" puts an intact copy in its place.

The broken original stays on the SOURCE, in a hidden folder at its root:

    <source root>/.koalasift/replaced/<date>/<id>/<path inside the source>

so an external drive takes its replaced originals along when it is unplugged, and they lie on the
same drive as the picture (hardlink / rename, no copy). A source may instead name its own folder
(inside KS_ALLOWED_ROOTS, never inside a source); on another drive that means copy + verify.
Nothing is ever put into the data folder: without a usable place the replace is refused.

The action stores the source id and the key (path below the store), never an absolute path, so
undo works when the drive comes back under another mount path. ``.koalasift`` is never scanned
(see worker._walk_scope / _list_lib) and so never reaches duplicates, library or export.
Replaces from 0.17 previews kept the original in data/replaced: migrate() moves those into their
source (verified) and empties data/replaced only when every file arrived.
"""
from __future__ import annotations

import datetime as dt
import errno
import json
import logging
import os
import posixpath
import shutil
import time
from pathlib import Path

from .config import Library, settings
from .db import get_con, get_prefs, tx
from .i18n import M, render, tr

log = logging.getLogger("koalasift.replaced")

STORE = ".koalasift"                    # hidden folder of KoalaSift at the root of a source
SUB = "replaced"
LEGACY = "replaced"                     # data/replaced (0.17 previews only)


class ReplacedError(Exception):
    """Message is an i18n marker (M())."""


def is_hidden_dir(name: str) -> bool:
    """Folder names that are never scanned (at any depth)."""
    return name == STORE


# ---------------------------------------------------------------- where
def custom_dir(sid: int | None, con=None) -> str:
    if not sid:
        return ""
    con = con or get_con()
    try:
        r = con.execute("SELECT replaced_dir FROM st.sources WHERE id=?", (sid,)).fetchone()
    except Exception:
        return ""
    return (r[0] or "") if r else ""


def _slug(lib: Library) -> str:
    return (lib.prefix.lstrip(":").replace("/", "-") or f"source-{lib.sid}")


def store_root(lib: Library, con=None) -> Path:
    """Folder that holds the replaced originals of a source (it may not exist yet)."""
    c = custom_dir(lib.sid, con)
    if c:
        return Path(c) / _slug(lib)
    return Path(lib.root) / STORE / SUB


def store_rel(lib: Library, key: str, con=None) -> str | None:
    """Index-style path (prefix/...) of a kept original that lies in its own source, else None."""
    if custom_dir(lib.sid, con):
        return None
    return posixpath.join(lib.prefix, STORE, SUB, key) if lib.prefix else posixpath.join(STORE, SUB, key)


def same_drive(lib: Library, con=None) -> bool:
    c = custom_dir(lib.sid, con)
    if not c:
        return True
    try:
        return os.stat(c).st_dev == os.stat(lib.root).st_dev
    except OSError:
        return False


def _read_only_fs(path: str) -> bool:
    try:
        return bool(os.statvfs(path).f_flag & os.ST_RDONLY)
    except OSError:
        return False


def can_write(path: str) -> bool:
    """Write access of THIS process: effective ids and capabilities (KoalaSift drops root but keeps
    the right to override file permissions; a plain os.access() checks the real uid instead)."""
    if os.access in os.supports_effective_ids:
        return os.access(path, os.W_OK, effective_ids=True)
    return True


def block_reason(lib: Library | None, con=None) -> str:
    """'' if originals of this source can be replaced, else the reason (translated)."""
    if lib is None:
        return ""
    if lib.kind == "webdav":
        return tr("actions.replace_webdav")
    if not lib.writable or _read_only_fs(lib.root) or not can_write(lib.root):
        return tr("replaced.read_only", name=lib.name)
    c = custom_dir(lib.sid, con)
    if c:
        if not os.path.isdir(c):
            return tr("replaced.store_missing", path=c)
        if _read_only_fs(c) or not can_write(c):
            return tr("replaced.store_unwritable", path=c)
    return ""


def validate_dir(path: str, sid: int) -> str:
    """Own folder for the replaced originals of a source: '' = on the source itself."""
    from . import cleanup_loc
    return cleanup_loc.validate_dir(path)         # same rules as a central cleanup folder


def public(lib: Library, con=None) -> dict:
    """Fields for the source list / edit dialog."""
    return {"replaced_dir": custom_dir(lib.sid, con), "replaced_same_drive": same_drive(lib, con),
            "replace_block": block_reason(lib, con) if lib.kind != "webdav" else ""}


# ---------------------------------------------------------------- file helpers
def sha256(path) -> str:
    import hashlib
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _fsync_dir(path) -> None:
    try:
        fd = os.open(path, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    except OSError:
        pass


def _mkdirs(d: Path, lib: Library | None) -> None:
    """Create d with its parents, mode and owner like the nearest existing parent."""
    from . import sources
    p, missing = d, []
    while not p.exists():
        missing.append(p)
        p = p.parent
    mode = p.stat().st_mode & 0o777
    for m in reversed(missing):
        os.mkdir(m, mode)
        try:
            os.chmod(m, mode)
        except OSError:
            pass
        sources.chown_new(m, lib, m.parent)


def _copy(src, dst, sha: str) -> None:
    """Copy bytes + times, flush to disk, verify against sha (else the copy is removed)."""
    shutil.copyfile(src, dst)
    try:
        shutil.copystat(src, dst)
    except OSError:
        st = os.stat(src)
        os.utime(dst, ns=(st.st_atime_ns, st.st_mtime_ns))
    with open(dst, "rb") as fh:
        os.fsync(fh.fileno())
    if sha256(dst) != sha:
        os.unlink(dst)
        raise ReplacedError(M("replaced.copy_mismatch"))


def _inside(p: Path, root: Path) -> bool:
    try:
        rp, rr = os.path.realpath(p), os.path.realpath(root)
    except OSError:
        return False
    return rp.startswith(rr.rstrip("/") + "/")


def keep_original(lib: Library, src_abs: Path, rel_in_lib: str, file_id: int, sha: str, con=None) -> dict:
    """Put the broken original (still at src_abs) into the store of its source WITHOUT removing
    it from its place: hardlink on the same drive (the replace then swaps the path atomically),
    else copy + verify (exFAT / NTFS / another drive). Returns the 'kept' record for the action."""
    root = store_root(lib, con)
    c = custom_dir(lib.sid, con)
    if c and not os.path.isdir(c):
        raise ReplacedError(M("replaced.store_missing", path=c))
    key = posixpath.join(f"{dt.date.today():%Y-%m-%d}", f"{int(time.time() * 1000)}-{file_id}", rel_in_lib)
    dst = root / key
    _mkdirs(dst.parent, None if c else lib)
    if not _inside(dst.parent / "x", root) or os.path.islink(dst.parent):
        raise ReplacedError(M("replaced.store_unwritable", path=str(root)))
    if os.path.lexists(dst):
        raise ReplacedError(M("actions.target_exists", path=key))
    how = "link"
    try:
        os.link(src_abs, dst)
    except OSError as e:
        if e.errno not in (errno.EXDEV, errno.EPERM, errno.EOPNOTSUPP, errno.ENOTSUP, errno.EMLINK, errno.EACCES):
            raise
        how = "copy"
        _copy(src_abs, dst, sha)
    if how == "link" and sha256(dst) != sha:        # same inode: cheap insurance against surprises
        os.unlink(dst)
        raise ReplacedError(M("replaced.copy_mismatch"))
    _fsync_dir(dst.parent)
    return {"sid": lib.sid, "key": key, "custom": c or None, "how": how}


def kept_path(kept: dict, con=None) -> tuple[Path | None, Library | None]:
    """Where a kept original is now (via the CURRENT root of its source); None if the source is
    gone or offline."""
    from . import sources
    lib = sources.by_id(kept.get("sid") or 0)
    if lib is None:
        return None, None
    if not kept.get("custom") and not sources.online(lib):
        return None, lib
    root = Path(kept["custom"]) / _slug(lib) if kept.get("custom") else Path(lib.root) / STORE / SUB
    p = root / kept["key"]
    if not _inside(p, root):
        return None, lib
    return p, lib


def prune_empty(d: Path, lib: Library | None, custom: str | None) -> None:
    """Remove folders of the store that became empty. On a source the whole .koalasift goes when
    empty (nothing stays behind in an archive); only in Nextcloud the store root stays, so
    files:scan can be pointed at it instead of the whole user folder. Own folder: up to
    <own folder> (not including it)."""
    if custom:
        stop = Path(os.path.realpath(custom))
    elif lib and lib.kind == "nextcloud":
        stop = Path(os.path.realpath(Path(lib.root) / STORE / SUB))
    elif lib:
        stop = Path(os.path.realpath(lib.root))
    else:
        return
    d = Path(os.path.realpath(d))
    while d != stop and stop in d.parents:
        try:
            d.rmdir()
        except OSError:
            return
        d = d.parent


def restore_original(kept: dict, target: Path, sha_broken: str, con=None) -> None:
    """Undo: the kept original goes back to target (rename on the same drive, else copy)."""
    p, lib = kept_path(kept, con)
    if lib is None:
        raise ReplacedError(M("actions.backup_missing"))
    if p is None:
        raise ReplacedError(M("replaced.offline", name=lib.name))
    if not p.is_file():
        raise ReplacedError(M("replaced.kept_missing"))
    if sha_broken and sha256(p) != sha_broken:
        raise ReplacedError(M("replaced.copy_mismatch"))
    st_c = target.stat()
    try:
        same = os.stat(p).st_dev == st_c.st_dev
    except OSError:
        same = False
    if same:
        os.replace(p, target)                        # atomic, the original inode comes back
    else:
        tmp = target.parent / f".koalasift-tmp-{os.getpid()}-{int(time.time() * 1000)}"
        try:
            _copy(p, tmp, sha_broken or sha256(p))
            try:
                os.chmod(tmp, st_c.st_mode & 0o777)
                os.chown(tmp, st_c.st_uid, st_c.st_gid)
            except OSError:
                pass
            os.replace(tmp, target)
        except Exception:
            if os.path.lexists(tmp):
                os.unlink(tmp)
            raise
        p.unlink()
    _fsync_dir(target.parent)
    prune_empty(p.parent, lib, kept.get("custom"))


# ---------------------------------------------------------------- list / delete / retention
def _actions(con):
    for r in con.execute("SELECT * FROM st.actions WHERE kind='replace' AND status='done' ORDER BY id DESC"):
        extra = json.loads(r["extra"] or "{}")
        if extra.get("kept_deleted") or extra.get("backup_deleted"):
            continue
        if extra.get("kept") or (extra.get("archive") and extra.get("backup")):
            yield r, extra


def _legacy_abs(backup: str) -> Path:
    return settings.data_dir / LEGACY / backup


def list_kept(con=None) -> dict:
    """All replaced originals that can still be restored, grouped by source."""
    from . import sources
    con = con or get_con()
    groups: dict = {}
    for r, extra in _actions(con):
        item = {"action_id": r["id"], "path": r["src"], "ts": r["ts"], "reason": render(r["reason"]),
                "copy_from": extra.get("copy_from"), "file_id": extra.get("file_id"), "bytes": 0,
                "present": False, "online": True, "legacy": False, "how": None}
        if extra.get("kept"):
            k = extra["kept"]
            p, lib = kept_path(k, con)
            gid = k.get("sid") or 0
            name = lib.name if lib else tr("replaced.source_gone")
            online = p is not None
            item.update(online=online, how=k.get("how"),
                        where=(k.get("custom") or posixpath.join(STORE, SUB)) + "/" + k["key"])
            if online and p.is_file():
                item.update(present=True, bytes=p.stat().st_size)
            elif not online:
                item["bytes"] = int((extra.get("orig") or {}).get("size") or 0)
        else:                                           # not yet moved out of data/replaced
            lib = sources.library_of(r["src"]) if r["src"] else None
            gid = lib.sid if lib else 0
            name = lib.name if lib else tr("replaced.source_gone")
            online = True
            p = _legacy_abs(extra["backup"])
            item.update(legacy=True, where=f"{LEGACY}/{extra['backup']}")
            if p.is_file():
                item.update(present=True, bytes=p.stat().st_size)
        g = groups.setdefault(gid, {"source_id": gid, "name": name, "online": online, "items": [], "bytes": 0})
        g["online"] = g["online"] and online
        g["items"].append(item)
        g["bytes"] += item["bytes"]
    out = sorted(groups.values(), key=lambda g: g["name"].lower())
    return {"groups": out, "total_bytes": sum(g["bytes"] for g in out),
            "count": sum(len(g["items"]) for g in out),
            "keep_days": int(get_prefs(con).get("replaced_keep_days") or 0),
            "legacy_left": legacy_left()}


def delete_kept(action_ids: list[int], dry_run: bool, reason: str | None = None, con=None) -> dict:
    """Delete replaced originals for good (only the kept file, each one journaled). The replace
    can no longer be undone afterwards; the intact copy stays in the source."""
    from . import actions
    con = con or get_con()
    known = {r["id"]: (r, extra) for r, extra in _actions(con)}
    if not action_ids or any(i not in known for i in action_ids):
        raise ReplacedError(M("actions.backup_unknown"))
    plan, targets = [], []
    for i in dict.fromkeys(action_ids):
        r, extra = known[i]
        if extra.get("kept"):
            p, lib = kept_path(extra["kept"], con)
            if p is None:
                raise ReplacedError(M("replaced.offline", name=lib.name if lib else "?"))
            where = (extra["kept"].get("custom") or posixpath.join(STORE, SUB)) + "/" + extra["kept"]["key"]
        else:
            p, lib = _legacy_abs(extra["backup"]), None
            where = f"{LEGACY}/{extra['backup']}"
        size = p.stat().st_size if p.is_file() else 0
        plan.append({"path": where, "files": 1, "bytes": size, "of": r["src"]})
        targets.append((r, extra, p, lib, size))
    if dry_run:
        return {"dry_run": True, "plan": plan}
    done = []
    with actions._lock:
        batch = actions._new_batch(con, M("actions.batch_backup_delete", n=len(targets)), "purge")
        for (r, extra, p, lib, size), pl in zip(targets, plan):
            aid = actions._plan(con, batch, "purge", pl["path"], None, reason or M("actions.reason_backup_deleted"),
                                {"backup_of": r["id"], "path": r["src"], "bytes": size,
                                 "sid": (extra.get("kept") or {}).get("sid")})
            try:
                if p.is_file():
                    p.unlink()
                if extra.get("kept"):
                    prune_empty(p.parent, lib, extra["kept"].get("custom"))
                    extra["kept_deleted"] = time.time()
                else:
                    _prune_legacy(p.parent)
                    extra["backup_deleted"] = time.time()
                with tx(con):
                    con.execute("UPDATE st.actions SET extra=? WHERE id=?", (json.dumps(extra, ensure_ascii=False), r["id"]))
                actions._finish(con, aid, "done")
                if extra.get("kept") and not extra["kept"].get("custom") and lib is not None:
                    actions._occ_add(con, store_rel(lib, extra["kept"]["key"], con) or "")
                done.append(r["id"])
            except Exception as e:
                actions._finish(con, aid, "failed", str(e))
                raise ReplacedError(str(e)) from None
    return {"dry_run": False, "batch_id": batch, "deleted": done, "bytes": sum(t[4] for t in targets)}


def expire(con=None, now: float | None = None) -> int:
    """Retention (pref replaced_keep_days, 0 = keep forever): delete originals older than N days
    on connected sources. Skipped while the dry run is on."""
    con = con or get_con()
    prefs = get_prefs(con)
    days = int(prefs.get("replaced_keep_days") or 0)
    if days <= 0 or prefs.get("dry_run"):
        return 0
    limit = (now or time.time()) - days * 86400
    old = [i["action_id"] for g in list_kept(con)["groups"] for i in g["items"]
           if i["ts"] < limit and i["online"]]
    if not old:
        return 0
    return len(delete_kept(old, False, M("actions.reason_backup_expired", days=days), con)["deleted"])


def total_bytes(con=None) -> dict:
    d = list_kept(con)
    return {"files": d["count"], "bytes": d["total_bytes"]}


# ---------------------------------------------------------------- migration of data/replaced
def _prune_legacy(d: Path) -> None:
    root = Path(os.path.realpath(settings.data_dir / LEGACY))
    d = Path(os.path.realpath(d))
    while d != root and root in d.parents:
        try:
            d.rmdir()
        except OSError:
            return
        d = d.parent


def legacy_left() -> int:
    root = settings.data_dir / LEGACY
    if not root.is_dir():
        return 0
    return sum(len(fs) for _, _, fs in os.walk(root))


def migrate(con=None) -> dict:
    """Move originals kept in data/replaced (0.17 previews) into their source. Each one is copied
    into the source store, verified (SHA-256), the action updated, the journal told, and only then
    removed from data/replaced. data/replaced itself goes only when it is empty; anything that
    could not be moved (source offline, read-only, unknown file) stays and is counted."""
    from . import actions, sources
    con = con or get_con()
    root = settings.data_dir / LEGACY
    out = {"moved": 0, "left": 0, "errors": []}
    if not root.is_dir():
        return out
    for r, extra in list(_actions(con)):
        if extra.get("kept") or not extra.get("backup"):
            continue
        src = _legacy_abs(extra["backup"])
        lib = sources.library_of(r["src"]) if r["src"] else None
        if not src.is_file() or lib is None or not sources.online(lib) or block_reason(lib, con):
            continue
        from .paths import rel_in_library
        try:
            sha = extra.get("sha_broken_file") or sha256(src)
            if sha256(src) != sha:
                raise ReplacedError("checksum of the kept original differs")
            kept = keep_original(lib, src, rel_in_library(r["src"], lib), int(extra.get("file_id") or 0), sha, con)
            p, _ = kept_path(kept, con)
            if p is None or sha256(p) != sha:
                raise ReplacedError("checksum after the move differs")
            kept["how"] = "migrated"
            old = extra.pop("backup")
            extra.pop("archive", None)
            extra["kept"] = kept
            extra["sha_broken_file"] = sha
            extra["migrated_from"] = f"{LEGACY}/{old}"
            with tx(con):
                con.execute("UPDATE st.actions SET dst=?, extra=? WHERE id=?",
                            (store_rel(lib, kept["key"], con), json.dumps(extra, ensure_ascii=False), r["id"]))
            actions._journal({"id": r["id"], "ts": time.time(), "migrated": f"{LEGACY}/{old}",
                              "kept": {"sid": kept["sid"], "key": kept["key"], "custom": kept["custom"]}})
            src.unlink()
            _prune_legacy(src.parent)
            if not kept.get("custom"):
                actions._occ_add(con, store_rel(lib, kept["key"], con) or "")
            out["moved"] += 1
        except Exception as e:
            out["errors"].append({"action_id": r["id"], "error": str(e)[:200]})
    out["left"] = legacy_left()
    if out["left"] == 0:
        try:
            for dp, dn, fs in sorted(os.walk(root), key=lambda x: -len(x[0])):
                if not fs:
                    os.rmdir(dp)
        except OSError:
            pass
    if out["moved"] or out["errors"]:
        log.info("replaced originals moved from data/replaced into their sources: %s", out)
    return out
