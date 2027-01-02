# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Path helpers and the write guard.

All paths stored in the database are relative to the library root and use
forward slashes. ``abs_path`` turns them into container paths. ``guard_write``
is the single gate every file system modification goes through.
"""
from __future__ import annotations

import contextlib
import contextvars
import os
import posixpath
import time
from pathlib import Path

from .config import LEGACY_CLEANUP_DIRNAMES, Library, settings
from .i18n import M, render


class I18nError(Exception):
    """Error whose message may be an i18n marker (``M()``): ``str()`` shows it in the language
    of the current reader, ``raw`` keeps the marker for storing (journal, database)."""

    def __str__(self) -> str:
        return render(Exception.__str__(self))

    @property
    def raw(self) -> str:
        return Exception.__str__(self)


def raw_message(e: BaseException) -> str:
    """Message of an exception for storing: the untranslated marker where there is one."""
    return e.raw if isinstance(e, I18nError) else str(e)


class PathError(I18nError):
    pass


class PreservedError(PathError):
    """The file lies in a source in "preserve" (archive) mode: nothing there may be moved,
    removed or deleted."""


# set only while replacing a broken picture by a verified copy, or while undoing/restoring:
# the two kinds of writes an archive (preserve) source allows
_preserve_ok: contextvars.ContextVar[bool] = contextvars.ContextVar("preserve_ok", default=False)


@contextlib.contextmanager
def allow_preserved():
    tok = _preserve_ok.set(True)
    try:
        yield
    finally:
        _preserve_ok.reset(tok)


def is_preserved(lib: Library | None) -> bool:
    return bool(lib) and getattr(lib, "mode", "cleanup") == "preserve"


def norm_rel(rel: str) -> str:
    rel = rel.replace("\\", "/").strip("/")
    n = posixpath.normpath(rel) if rel else ""
    if n in (".", ""):
        return ""
    if n.startswith("../") or n == ".." or n.startswith("/"):
        raise PathError(M("paths.invalid_path", path=rel))
    return n


def abs_path(rel: str) -> Path:
    """Container path of a stored path: the root of its source plus the rest."""
    rel = norm_rel(rel)
    lib = library_of(rel)
    if lib is None:
        return settings.library_root / rel
    rest = rel_in_library(rel, lib)
    if rest:
        central = _central(lib)
        if central is not None:               # cleanup folder in a central place (cleanup_loc.py)
            name = cleanup_name(lib)
            if rest == name:
                return central
            if rest.startswith(name + "/"):
                return central / rest[len(name) + 1:]
    return Path(lib.root) / rest if rest else Path(lib.root)


def _central(lib: Library):
    try:
        from . import cleanup_loc
        return cleanup_loc.central_root(lib)
    except Exception:
        return None


def library_of(rel: str) -> Library | None:
    from . import sources
    return sources.library_of(norm_rel(rel))


def rel_in_library(rel: str, lib: Library) -> str:
    """Path relative to the library base (e.g. without '<user>/files/')."""
    rel = norm_rel(rel)
    if lib.prefix == "":
        return rel
    return rel[len(lib.prefix) + 1 :] if rel != lib.prefix else ""


_cleanup_cache: dict[str, tuple[float, str]] = {}


def _has_files(path: str) -> bool:
    """True if the folder exists and holds at least one file (empty date folders do not count)."""
    for _dp, _dn, fn in os.walk(path):
        if fn:
            return True
    return False


def cleanup_name(lib: Library, on_source: bool = False) -> str:
    """Name of the cleanup folder of a source: KS_CLEANUP_DIRNAME if set, else _KoalaSift-Cleanup -
    unless the source still has a folder with an older name (_Aufräumen) and the new one holds no
    files: then the old one is used until it is renamed (see cleanup_migrate.py)."""
    if settings.cleanup_dirname_fixed:
        return settings.cleanup_dirname
    if not on_source and _central(lib) is not None:   # central folder: always the current name
        return settings.cleanup_dirname
    now = time.time()
    c = _cleanup_cache.get(lib.root)
    if c and now - c[0] < 30:
        return c[1]
    name = settings.cleanup_dirname
    try:
        if not _has_files(os.path.join(lib.root, name)):
            for old in LEGACY_CLEANUP_DIRNAMES:
                if os.path.isdir(os.path.join(lib.root, old)):
                    name = old
                    break
    except OSError:
        pass
    _cleanup_cache[lib.root] = (now, name)
    return name


def cleanup_names() -> set[str]:
    """Every name a cleanup folder may have (skipped when folders are read)."""
    return {settings.cleanup_dirname, *LEGACY_CLEANUP_DIRNAMES}


def cleanup_root(lib: Library) -> str:
    name = cleanup_name(lib)
    return posixpath.join(lib.prefix, name) if lib.prefix else name


def is_in_cleanup(rel: str) -> bool:
    lib = library_of(rel)
    if not lib:
        return False
    c = cleanup_root(lib)
    rel = norm_rel(rel)
    return rel == c or rel.startswith(c + "/")


def _has_symlink(rel: str) -> bool:
    """True if any existing component of rel (below its source root) is a symlink."""
    lib = library_of(rel)
    if lib is None:
        return True
    cur = Path(lib.root)
    rest = rel_in_library(rel, lib)
    central = _central(lib) if is_in_cleanup(rel) else None
    if central is not None:                   # walk the central folder instead
        name = cleanup_name(lib)
        cur, rest = central, rest[len(name) + 1:] if rest.startswith(name + "/") else ""
        if cur.is_symlink():
            return True
    for part in rest.split("/"):
        if not part:
            continue
        cur = cur / part
        if cur.is_symlink():
            return True
        if not cur.exists():
            break
    return False


class SourceOffline(PathError):
    pass


def guard_write(rel: str, allowed_folders: set[str] | None = None) -> Path:
    """Validate that ``rel`` may be modified and return its absolute path.

    Rules: must be inside a configured source that is online and writable, must not
    traverse symlinks, and must be either inside the cleanup folder or inside one of
    ``allowed_folders`` (scanned + included folders).
    """
    from . import sources
    if settings.read_only:
        raise PathError(M("paths.process_read_only"))
    rel = norm_rel(rel)
    lib = library_of(rel)
    if lib is None or rel == lib.prefix:
        raise PathError(M("paths.outside_sources", path=rel))
    if not lib.writable:
        raise PathError(M("paths.source_read_only", name=lib.name))
    if is_preserved(lib) and not _preserve_ok.get():
        raise PreservedError(M("paths.source_preserved", name=lib.name))
    ok, why = sources.check(lib)
    if not ok:
        raise SourceOffline(M("paths.source_offline", name=lib.name, why=why))
    if _has_symlink(rel):
        raise PathError(M("paths.symlink", path=rel))
    if not is_in_cleanup(rel) and allowed_folders is not None:
        folder = posixpath.dirname(rel)
        if folder not in allowed_folders:
            raise PathError(M("paths.folder_not_selected", folder=folder))
    p = abs_path(rel)
    central = _central(lib) if is_in_cleanup(rel) else None
    real_root = os.path.realpath(central if central is not None else lib.root)
    real_parent = os.path.realpath(p.parent) if p.parent.exists() else None
    if real_parent and not (real_parent == real_root or real_parent.startswith(real_root + os.sep)):
        raise PathError(M("paths.escapes_root", path=rel))
    return p
