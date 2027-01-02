# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Sources (formerly "libraries"): several image trees at once, e.g. the Nextcloud data folder and
external drives.

Every file keeps one path in the index, relative to a virtual root: ``<prefix>/<rest>``.
The prefix belongs to a source and maps to a real directory inside the container
(``root``). The first source is taken over from the earlier fixed configuration with the
same prefix ("<user>/files" in Nextcloud mode, "" in folder mode), so index and decisions
stay valid. New sources get a prefix ":<slug>" (a colon is not possible in Windows file
names, so it cannot clash with a real folder).

Safety: a source may only lie below one of the allowed areas (KS_ALLOWED_ROOTS, container
paths that compose mounts), never in system folders, never overlapping another source.
A source that is not mounted is "offline": its index entries and decisions stay, actions on
it are refused. A writable general folder gets a small id file (.koalasift-id) so it is
recognised again when it comes back under another mount path; without it the file system
id (f_fsid) of the drive is used.
"""
from __future__ import annotations

import contextvars
import json
import os
import posixpath
import re
import secrets
import threading
import time
import unicodedata
from pathlib import Path

from .config import Library, settings
from .db import get_con, tx
from .i18n import tr
from .paths import cleanup_name, cleanup_names

ID_FILE = ".koalasift-id"
ID_FILE_NEW = ".koalasift/id"   # also read (the folder that holds the replaced originals); written: ID_FILE
# never a source, never an allowed area (or a parent of one of them)
SYSTEM = ("/", "/app", "/bin", "/boot", "/data", "/dev", "/etc", "/home", "/lib", "/lib64", "/opt", "/proc",
          "/root", "/run", "/sbin", "/srv", "/sys", "/tmp", "/usr", "/var")
KINDS = ("nextcloud", "folder", "webdav")
ROLES = ("original", "backup")
MODES = ("cleanup", "preserve")

_lock = threading.Lock()
_cache: dict = {"t": 0.0, "libs": None}
_online: dict[int, tuple[float, bool, str]] = {}
TTL = 2.0
RELOCATE_EVERY = 15.0          # look for an unplugged source at most this often
MAX_DIRS = 3000                # and only this many folders per look
_reloc: dict[int, float] = {}


class SourceError(Exception):
    status = 400              # HTTP status for the API


class SourceForbidden(SourceError):
    """Path outside the allowed areas."""
    status = 403


# ---------------------------------------------------------------- allowed areas
def allowed_roots() -> list[str]:
    """KS_ALLOWED_ROOTS (comma separated container paths); the library mount is always allowed."""
    raw = os.environ.get("KS_ALLOWED_ROOTS", "")
    out = []
    for p in [str(settings.library_root)] + [x.strip() for x in raw.split(",") if x.strip()]:
        rp = os.path.realpath(p)
        if rp in SYSTEM or any(s != "/" and (s + "/").startswith(rp + "/") for s in ("/app", "/data", "/proc", "/sys", "/etc", "/usr")):
            continue                      # system folder or a parent of one: never
        if not os.path.isdir(rp):
            continue                      # not mounted (e.g. no /photos volume)
        if rp not in out:
            out.append(rp)
    return out


def _inside(path: str, root: str) -> bool:
    return path == root or path.startswith(root.rstrip("/") + "/")


def check_allowed(path: str) -> str:
    """Real path of ``path`` if it lies below an allowed area (symlinks resolved), else SourceError."""
    if not path or not path.startswith("/"):
        raise SourceError(tr("sources.absolute_path"))
    rp = os.path.realpath(path)
    if any(_inside(rp, r) for r in allowed_roots()) and rp not in SYSTEM:
        return rp
    raise SourceForbidden(tr("sources.outside_allowed", roots=", ".join(allowed_roots())))


def browse(path: str = "") -> dict:
    """Folder browser for choosing a source: the allowed areas, or the sub folders of one."""
    if not path:
        return {"path": "", "parent": None, "dirs": [{"name": r, "path": r, "exists": os.path.isdir(r)} for r in allowed_roots()]}
    rp = check_allowed(path)
    if not os.path.isdir(rp):
        raise SourceError(tr("sources.folder_not_found", path=path))
    dirs = []
    try:
        with os.scandir(rp) as it:
            for e in it:
                if e.name.startswith(".") or e.name in cleanup_names():
                    continue
                try:
                    if e.is_dir(follow_symlinks=False):
                        dirs.append({"name": e.name, "path": posixpath.join(rp, e.name)})
                except OSError:
                    continue
    except PermissionError:
        raise SourceError(tr("sources.no_read_access", path=path))
    dirs.sort(key=lambda d: d["name"].lower())
    roots = allowed_roots()
    parent = None if rp in roots else posixpath.dirname(rp)
    used = {lib.root: lib.name for lib in libraries()}
    for d in dirs:
        if d["path"] in used:
            d["source"] = used[d["path"]]
    return {"path": rp, "parent": parent, "dirs": dirs, "is_nextcloud": _looks_nextcloud(rp),
            "nc_users": _nc_users(rp)}


def _looks_nextcloud(p: str) -> bool:
    return any(os.path.isdir(os.path.join(p, u, "files")) for u in _nc_users(p)) if os.path.isdir(p) else False


def _nc_users(p: str) -> list[str]:
    try:
        return sorted(e.name for e in os.scandir(p) if e.is_dir() and not e.name.startswith((".", "appdata_"))
                      and os.path.isdir(os.path.join(p, e.name, "files")))
    except OSError:
        return []


# ---------------------------------------------------------------- list / cache
def _row_to_lib(r) -> Library:
    if r["kind"] == "webdav":               # the URL is the base, the mirror below the data folder the root
        from .webdav import mirror_root
        root = mirror_root(r["prefix"].lstrip(":") or f"source-{r['id']}")
    else:
        root = r["path"] if r["kind"] == "folder" else posixpath.join(r["path"], r["nc_user"] or "", "files")
    return Library(name=r["name"], prefix=r["prefix"], nc_user=r["nc_user"] if r["kind"] == "nextcloud" else None,
                   root=root, kind=r["kind"], role=r["role"], writable=bool(r["writable"]), sid=r["id"],
                   uid=r["uid"] or "", fsid=r["fsid"] or "", base=r["path"],
                   mode=(r["mode"] if "mode" in r.keys() else None) or "cleanup")


def invalidate() -> None:
    _cache["libs"] = None
    _online.clear()


def libraries(con=None) -> list[Library]:
    now = time.time()
    libs = _cache["libs"]
    if libs is not None and now - _cache["t"] < TTL:
        return libs
    con = con or get_con()
    rows = con.execute("SELECT * FROM st.sources ORDER BY id").fetchall()
    if not rows:
        _migrate(con)
        rows = con.execute("SELECT * FROM st.sources ORDER BY id").fetchall()
    libs = [_row_to_lib(r) for r in rows]
    _cache.update(t=now, libs=libs)
    return libs


def _legacy_install(con) -> bool:
    """An installation from before sources existed (index or folder rules present), or one
    configured for Nextcloud in .env: its library becomes the first source automatically.
    A new installation starts without a source; the setup assistant suggests one."""
    if settings.layout == "nextcloud" and settings.nc_users:
        return True
    for q in ("SELECT 1 FROM files LIMIT 1", "SELECT 1 FROM folder_stats LIMIT 1", "SELECT 1 FROM st.folders LIMIT 1"):
        if con.execute(q).fetchone():
            return True
    return False


def _migrate(con) -> None:
    """First start with sources: take over the fixed configuration (same prefixes = same index)."""
    with _lock, tx(con):
        if con.execute("SELECT COUNT(*) FROM st.sources").fetchone()[0]:
            return
        if not _legacy_install(con):
            return
        root = str(settings.library_root)
        if settings.layout == "nextcloud":
            for u in settings.nc_users:
                con.execute("INSERT INTO st.sources(prefix,name,kind,path,nc_user,role,writable,uid,fsid,created_at) "
                            "VALUES(?,?,?,?,?,?,?,?,?,?)", (f"{u}/files", u, "nextcloud", root, u, "original", 1, "", "", time.time()))
        else:
            con.execute("INSERT INTO st.sources(prefix,name,kind,path,nc_user,role,writable,uid,fsid,created_at) "
                        "VALUES(?,?,?,?,?,?,?,?,?,?)", ("", settings.library_name, "folder", root, None, "original", 1, "", "", time.time()))


def by_prefix(prefix: str) -> Library | None:
    return next((lib for lib in libraries() if lib.prefix == prefix), None)


def by_id(sid: int) -> Library | None:
    return next((lib for lib in libraries() if lib.sid == sid), None)


def library_of(rel: str) -> Library | None:
    """The source a stored path belongs to (longest matching prefix)."""
    best = None
    for lib in libraries():
        if lib.prefix == "" or rel == lib.prefix or rel.startswith(lib.prefix + "/"):
            if best is None or len(lib.prefix) > len(best.prefix):
                best = lib
    return best


# ---------------------------------------------------------------- filter "Quelle" in the views
# set per request from the query parameter ?src=<prefix> (see main.py)
SRC: contextvars.ContextVar[str | None] = contextvars.ContextVar("ks_src", default=None)
# media type filter of the list pages ("Alle / Fotos / Videos"): ?media=image|video. Live photo
# pairs (picture + .MOV) are one picture entry with a companion: they count as photos.
MEDIA: contextvars.ContextVar[str | None] = contextvars.ContextVar("ks_media", default=None)


def media_of(f: dict) -> str:
    return "video" if (f.get("media") or "image") == "video" else "image"


def media_ok(f: dict) -> bool:
    m = MEDIA.get()
    return m is None or media_of(f) == m


def media_counts(items) -> dict:
    v = sum(1 for f in items if media_of(f) == "video")
    return {"all": len(items), "image": len(items) - v, "video": v}


def in_filter(path: str) -> bool:
    """True when no source filter is set or the path belongs to the chosen source."""
    src = SRC.get()
    if src is None:
        return True
    lib = library_of(path)
    return lib is not None and lib.prefix == src


# ---------------------------------------------------------------- online / offline
def _fsid(p: str) -> str:
    try:
        return str(os.statvfs(p).f_fsid)
    except OSError:
        return ""


def _read_id(root: str) -> str:
    """Id of the drive: .koalasift-id at the root, else .koalasift/id (both are recognised; new
    sources still get .koalasift-id so older versions find them too)."""
    for name in (ID_FILE, ID_FILE_NEW):
        try:
            with open(os.path.join(root, name), encoding="utf-8") as f:
                uid = json.load(f).get("id", "")
            if uid:
                return uid
        except (OSError, ValueError, AttributeError):
            continue
    return ""


def check(lib: Library) -> tuple[bool, str]:
    """(online, reason). Cached for a moment; a source that is gone is looked for elsewhere."""
    now = time.time()
    c = _online.get(lib.sid)
    if c and now - c[0] < TTL:
        return c[1], _reason(c[2])
    ok, why = _check(lib)
    if not ok and (lib.uid or lib.fsid) and lib.kind == "folder" and now - _reloc.get(lib.sid, 0) > RELOCATE_EVERY:
        _reloc[lib.sid] = now
        new = relocate(lib)
        if new:
            invalidate()
            lib = by_id(lib.sid) or lib
            ok, why = _check(lib)
    _online[lib.sid] = (now, ok, why)
    return ok, _reason(why)


def _reason(code: str) -> str:
    """The offline reason in the language of the request (the cache keeps the key)."""
    return tr(code) if code else ""


def _check(lib: Library) -> tuple[bool, str]:
    if lib.kind == "webdav":                 # the mirror is there (the server is asked when scanning)
        return (True, "") if os.path.isdir(lib.root) else (False, "sources.not_mounted")
    if not os.path.isdir(lib.root):
        return False, "sources.not_mounted"
    if lib.uid and _read_id(lib.root) != lib.uid:
        return False, "sources.other_drive"
    try:
        os.listdir(lib.root)
    except OSError:
        return False, "sources.not_readable"
    return True, ""


def online(lib: Library) -> bool:
    return check(lib)[0]


def relocate(lib: Library) -> str | None:
    """Look for the source below the allowed areas (id file, else same drive by f_fsid plus the
    same folder name). On success the new path is stored and returned."""
    found = None
    skip = {o.root for o in libraries() if o.sid != lib.sid}
    for root in allowed_roots():
        for dp, dn, fn in _walk(root, 4, skip):
            if lib.uid and ID_FILE in fn and _read_id(dp) == lib.uid:
                found = dp
                break
            if not lib.uid and lib.fsid and posixpath.basename(dp) == posixpath.basename(lib.root) and _fsid(dp) == lib.fsid:
                found = dp
                break
        if found:
            break
    if not found or found == lib.root or any(o.sid != lib.sid and _overlap(found, o.root) for o in libraries()):
        return None
    con = get_con()
    with tx(con):
        con.execute("UPDATE st.sources SET path=? WHERE id=?", (found, lib.sid))
    return found


def _walk(root: str, depth: int, skip: set[str] = frozenset()):
    """Folders below root up to depth, without other sources, Nextcloud's appdata and hidden ones."""
    stack = [(root, 0)]
    seen = 0
    while stack and seen < MAX_DIRS:
        p, d = stack.pop()
        seen += 1
        if p in skip:
            continue
        try:
            with os.scandir(p) as it:
                entries = list(it)
        except OSError:
            continue
        dn = [e.name for e in entries if not e.name.startswith((".", "appdata_")) and _isdir(e)]
        fn = [ID_FILE] if any(e.name == ID_FILE for e in entries) or os.path.isfile(os.path.join(p, ID_FILE_NEW)) else []
        yield p, dn, fn
        if d < depth:
            stack.extend((os.path.join(p, n), d + 1) for n in dn if n not in cleanup_names())


def _isdir(e) -> bool:
    try:
        return e.is_dir(follow_symlinks=False)
    except OSError:
        return False


# ---------------------------------------------------------------- create / change / remove
def _overlap(a: str, b: str) -> bool:
    return _inside(a, b) or _inside(b, a)


def _slug(name: str) -> str:
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")[:30]
    return s or "quelle"


def public(lib: Library) -> dict:
    ok, why = check(lib)
    lib = by_id(lib.sid) or lib          # check() may have found the source under a new path
    con = get_con()
    w, args = in_sql(lib)
    n = con.execute(f"SELECT COUNT(*) FROM files WHERE status='present' AND {w}", args).fetchone()[0]
    return {"id": lib.sid, "name": lib.name, "prefix": lib.prefix, "kind": lib.kind, "path": lib.base,
            "root": lib.root, "nc_user": lib.nc_user, "role": lib.role, "writable": lib.writable, "mode": lib.mode,
            "online": ok, "offline_reason": why, "files": n, "id_file": bool(lib.uid),
            "cleanup_dirname": cleanup_name(lib), "differs": lib.mode != work_mode(con),
            **_replaced_public(lib, con),
            **(_webdav_public(con, lib) if lib.kind == "webdav" else {})}


def _replaced_public(lib: Library, con) -> dict:
    from . import cleanup_loc, replaced
    out = {}
    for mod in (replaced, cleanup_loc):
        try:
            out.update(mod.public(lib, con))
        except Exception:
            pass
    return out


def _webdav_public(con, lib: Library) -> dict:
    """URL, user, whether a password is stored and the last listing - never the password."""
    from . import webdav
    r = con.execute("SELECT user, blob FROM st.credentials WHERE key=?", (f"source:{lib.sid}",)).fetchone()
    return {"url": lib.base, "user": r["user"] if r else "", "has_password": bool(r and r["blob"]),
            "webdav": webdav.info(lib)}


# ---------------------------------------------------------------- work mode (header switch)
def work_mode(con=None) -> str:
    """Default mode for all sources ("cleanup" | "preserve"). A source may differ; it is then
    marked in the list. Existing installations keep "cleanup" (the default preference)."""
    from .db import get_prefs
    m = get_prefs(con or get_con()).get("work_mode") or "cleanup"
    return m if m in MODES else "cleanup"


def set_work_mode(mode: str, apply: bool = True) -> dict:
    """Switch the default mode. With apply, every source that follows the default gets the new
    mode; a source with a mode of its own keeps it, also when the switch goes back and forth
    (an archive never turns into "clean up" by switching the header). Nothing on disk changes
    here (modes only decide what later actions do)."""
    from .db import set_prefs
    if mode not in MODES:
        raise SourceError(tr("sources.unknown_mode"))
    con = get_con()
    old = work_mode(con)
    changed = []
    with _lock:
        with tx(con):
            for r in con.execute("SELECT id, name, mode, mode_own FROM st.sources").fetchall():
                own = r["mode_own"] if r["mode_own"] is not None else int(r["mode"] != old)
                if not apply:          # only the default changes: who matches it follows it from now on
                    own = int(r["mode"] != mode)
                elif not own and r["mode"] != mode:
                    con.execute("UPDATE st.sources SET mode=? WHERE id=?", (mode, r["id"]))
                    changed.append(r["name"])
                con.execute("UPDATE st.sources SET mode_own=? WHERE id=?", (own, r["id"]))
        set_prefs({"work_mode": mode}, con)
    invalidate()
    return {"mode": mode, "previous": old, "changed": changed,
            "differs": [lib.name for lib in libraries(con) if lib.mode != mode]}


def in_sql(lib: Library, col: str = "path") -> tuple[str, list]:
    """SQL condition 'column belongs to this source' (no LIKE: '_' would be a wildcard)."""
    if lib.prefix == "":
        others = [o.prefix for o in libraries() if o.prefix]
        if not others:
            return "1=1", []
        return " AND ".join(f"substr({col}, 1, ?) != ?" for _ in others), [x for o in others for x in (len(o) + 1, o + "/")]
    return f"({col} = ? OR substr({col}, 1, ?) = ?)", [lib.prefix, len(lib.prefix) + 1, lib.prefix + "/"]


def _validate(name: str, kind: str, path: str, nc_user: str | None, role: str, sid: int | None) -> tuple[str, str]:
    name = (name or "").strip()
    if not name:
        raise SourceError(tr("sources.name_required"))
    if kind not in KINDS:
        raise SourceError(tr("sources.unknown_kind"))
    if role not in ROLES:
        raise SourceError(tr("sources.unknown_role"))
    rp = check_allowed(path)
    if not os.path.isdir(rp):
        raise SourceError(tr("sources.folder_not_found", path=path))
    root = rp
    if kind == "nextcloud":
        if not nc_user or "/" in nc_user:
            raise SourceError(tr("sources.nc_user_required"))
        root = posixpath.join(rp, nc_user, "files")
        if not os.path.isdir(root):
            raise SourceError(tr("sources.nc_files_missing", user=nc_user))
    for o in libraries():
        if o.sid != sid and _overlap(root, o.root):
            raise SourceError(tr("sources.overlaps", name=o.name, root=o.root))
        if o.sid != sid and o.name.lower() == name.lower():
            raise SourceError(tr("sources.name_taken", name=name))
    return rp, root


def create_webdav(data: dict) -> dict:
    """WebDAV source: URL, user, app password (encrypted), connection test first. Default mode
    "Bewahren & Sortieren"; "Aufräumen" only when chosen (then cleanup = MOVE on the server)."""
    from . import webdav
    name = (data.get("name") or "").strip()
    if not name:
        raise SourceError(tr("sources.name_required"))
    if any(o.name.lower() == name.lower() for o in libraries()):
        raise SourceError(tr("sources.name_taken", name=name))
    role = data.get("role", "original")
    if role not in ROLES:
        raise SourceError(tr("sources.unknown_role"))
    mode = data.get("mode") or "preserve"
    if mode not in MODES:
        raise SourceError(tr("sources.unknown_mode"))
    try:
        url = webdav.check_url(data.get("url") or data.get("path") or "")
        webdav.Client(url, data.get("user") or "", data.get("password") or "").test()
    except webdav.DavError as e:
        raise SourceError(str(e)) from None
    con = get_con()
    taken = {lib.prefix for lib in libraries()}
    base = ":" + _slug(name)
    prefix, i = base, 2
    while prefix in taken:
        prefix, i = f"{base}-{i}", i + 1
    with tx(con):
        cur = con.execute("INSERT INTO st.sources(prefix,name,kind,path,nc_user,role,writable,uid,fsid,created_at,mode,mode_own) "
                          "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                          (prefix, name, "webdav", url, None, role, int(bool(data.get("writable", True))), "", "",
                           time.time(), mode, int(mode != work_mode(con))))
        sid = cur.lastrowid
    webdav.save_cred(webdav.source_key(sid), data.get("user") or "", data.get("password") or "")
    invalidate()
    lib = by_id(sid)
    try:
        webdav.mirror_tree(lib)              # folder tree + amount of data, nothing downloaded yet
    except webdav.DavError:
        os.makedirs(lib.root, exist_ok=True)
    _apply_role(prefix, role)
    return public(lib)


def create(data: dict) -> dict:
    if settings.read_only:
        raise SourceError("read-only process")
    kind = data.get("kind", "folder")
    if kind == "webdav":
        return create_webdav(data)
    role = data.get("role", "original")
    nc_user = data.get("nc_user") or None
    writable = bool(data.get("writable", True))
    mode = data.get("mode") or work_mode()
    if mode not in MODES:
        raise SourceError(tr("sources.unknown_mode"))
    rp, root = _validate(data.get("name", ""), kind, data.get("path", ""), nc_user, role, None)
    con = get_con()
    taken = {lib.prefix for lib in libraries()}
    base = ":" + _slug(data["name"])
    prefix, i = base, 2
    while prefix in taken:
        prefix, i = f"{base}-{i}", i + 1
    uid = ""
    # id file so the drive is found again under another path - never in an archive (preserve):
    # nothing is created there, the drive is recognised by its file system id instead
    if kind == "folder" and writable and mode == "cleanup":
        uid = secrets.token_hex(8)
        try:
            p = os.path.join(root, ID_FILE)
            with open(p, "w", encoding="utf-8") as f:
                json.dump({"id": uid, "name": data["name"].strip(), "app": "KoalaSift"}, f)
            _chown_like(p, root)
        except OSError:
            uid = ""                              # not writable after all: identify by drive id
    with tx(con):
        cur = con.execute("INSERT INTO st.sources(prefix,name,kind,path,nc_user,role,writable,uid,fsid,created_at,mode,mode_own) "
                          "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                          (prefix, data["name"].strip(), kind, rp, nc_user if kind == "nextcloud" else None, role,
                           int(writable), uid, _fsid(root), time.time(), mode, int(mode != work_mode(con))))
        sid = cur.lastrowid
    invalidate()
    _apply_role(prefix, role)
    return public(by_id(sid))


def update(sid: int, data: dict) -> dict:
    lib = by_id(sid)
    if not lib:
        raise SourceError(tr("sources.not_found"))
    name = data.get("name", lib.name)
    role = data.get("role", lib.role)
    writable = bool(data.get("writable", lib.writable))
    mode = data.get("mode", lib.mode)
    if mode not in MODES:
        raise SourceError(tr("sources.unknown_mode"))
    path = data.get("path", lib.base)
    if lib.kind == "webdav":                 # new login data; the URL stays (a new source for another one)
        path = lib.base
        if data.get("user") is not None or data.get("password"):
            from . import webdav
            webdav.save_cred(webdav.source_key(sid), data.get("user") or "", data.get("password") or None)
    if path != lib.base:
        rp, root = _validate(name, lib.kind, path, lib.nc_user, role, sid)
    else:
        if not (name or "").strip() or role not in ROLES:
            raise SourceError(tr("sources.name_role_invalid"))
        if any(o.sid != sid and o.name.lower() == name.strip().lower() for o in libraries()):
            raise SourceError(tr("sources.name_taken", name=name))
        rp = lib.base
    rdir = None
    if "replaced_dir" in data and lib.kind != "webdav":   # own folder for replaced originals ('' = on the source)
        from . import replaced
        rdir = replaced.validate_dir(data.get("replaced_dir") or "", sid)
    con = get_con()
    with tx(con):
        own = con.execute("SELECT mode_own FROM st.sources WHERE id=?", (sid,)).fetchone()[0]
        if "mode" in data or own is None:      # a mode chosen for the source: its own unless it is the default
            own = int(mode != work_mode(con))
        con.execute("UPDATE st.sources SET name=?, role=?, writable=?, path=?, mode=?, mode_own=? WHERE id=?",
                    (name.strip(), role, int(writable), rp, mode, own, sid))
        if rdir is not None:
            con.execute("UPDATE st.sources SET replaced_dir=? WHERE id=?", (rdir or None, sid))
    invalidate()
    if role != lib.role:
        _apply_role(lib.prefix, role)
    return public(by_id(sid))


def remove(sid: int) -> dict:
    """Remove a source with its index entries and open basket decisions. Files on disk, the
    journal, the cleanup folder and the marks (Reviewed / Keep, by path) stay."""
    lib = by_id(sid)
    if not lib:
        raise SourceError(tr("sources.not_found"))
    if len(libraries()) == 1:
        raise SourceError(tr("sources.last_source"))
    con = get_con()
    w, args = in_sql(lib)
    wb = w
    with tx(con):
        ids = [r[0] for r in con.execute(f"SELECT id FROM files WHERE {w}", args)]
        for chunk in range(0, len(ids), 500):
            q = ids[chunk:chunk + 500]
            marks = ",".join("?" * len(q))
            con.execute(f"DELETE FROM sim_pairs WHERE a IN ({marks}) OR b IN ({marks})", q + q)
            con.execute(f"DELETE FROM files WHERE id IN ({marks})", q)
        con.execute(f"DELETE FROM folder_stats WHERE {w}", args)
        con.execute(f"DELETE FROM st.folders WHERE {w}", args)
        con.execute(f"DELETE FROM st.access_issues WHERE {w}", args)
        con.execute(f"DELETE FROM st.review_bin WHERE {wb}", args)
        con.execute("DELETE FROM st.sources WHERE id=?", (sid,))
        if lib.kind == "webdav":
            con.execute("DELETE FROM st.credentials WHERE key=?", (f"source:{sid}",))
    if lib.kind == "webdav":                 # KoalaSift's own mirror; nothing on the server is touched
        from . import webdav
        webdav.drop_mirror(lib)
    invalidate()
    return {"removed": lib.name, "files": len(ids)}


def _apply_role(prefix: str, role: str) -> None:
    from .scope import set_rule          # late import: scope imports paths, paths imports sources
    set_rule(prefix, role=role)


# ---------------------------------------------------------------- owner of new files
def owner_for(lib: Library | None, near: str) -> tuple[int, int] | None:
    """Owner for a new file or folder: Nextcloud 33:0 (www-data:root) - or what the existing
    library uses -, general folders: the owner of the folder it is created in (the neighbours)."""
    if lib is not None and lib.kind == "nextcloud":
        try:
            st = os.stat(lib.root)
            return st.st_uid, st.st_gid
        except OSError:
            return 33, 0
    puid, pgid = os.environ.get("PUID", "").strip(), os.environ.get("PGID", "").strip()
    if puid.isdigit():                    # PUID/PGID given (like linuxserver.io images): always that user
        return int(puid), int(pgid) if pgid.isdigit() else int(puid)
    try:
        st = os.stat(near)
        return st.st_uid, st.st_gid
    except OSError:
        return None


def _chown_like(path: str, near: str) -> None:
    o = owner_for(None, near)
    if o:
        try:
            os.chown(path, *o)
        except OSError:
            pass                          # NTFS / exFAT / no CAP_CHOWN: fine


def chown_new(path, lib: Library | None, near) -> None:
    """Give a new file or folder the owner its source expects (ignored where impossible)."""
    o = owner_for(lib, str(near))
    if not o:
        return
    try:
        st = os.lstat(path)
        if (st.st_uid, st.st_gid) != o:
            os.chown(path, *o, follow_symlinks=False)
    except OSError:
        pass


def as_path(p) -> Path:
    return Path(p)
