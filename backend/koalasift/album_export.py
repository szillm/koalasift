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

File names: a naming per album (naming.py: original name, number + name, date + time, album +
number, own template, ...), saved with the album and used again on the next export. Copies
already written are never renamed: when the naming changes, the preview says so and offers to
export into a new folder. Live photo videos and sidecars (.MOV / .xmp / .aae) are copied with
the new name of their picture.
"""
from __future__ import annotations

import json
import os
import posixpath
import shutil
import threading
import time

from .db import get_con, get_prefs, set_prefs, tx
from .i18n import M
from .i18n import render as tr_render
from . import exportopts as EO
from . import naming as NM
from .library import (LibraryError, _companions, _copy, _copy_state, _event_of, _journal, _owner_of, _persons,
                      clean_name, person_folder, render)

SUBS = ("", "year", "event")
_lock = threading.Lock()


class ExportError(LibraryError):
    """Messages are i18n markers (M())."""


WEBDAV_KEY = "target:album"


def config(con=None) -> dict:
    con = con or get_con()
    p = get_prefs(con)
    url = p.get("album_export_webdav") or ""
    out = {"path": p.get("album_export_path") or "", "sub": p.get("album_export_sub") or "",
           "prefix": bool(p.get("album_export_prefix")), "target": "webdav" if url else "folder", "webdav_url": url}
    if url:
        r = con.execute("SELECT user, blob FROM st.credentials WHERE key=?", (WEBDAV_KEY,)).fetchone()
        out.update(webdav_user=r["user"] if r else "", has_password=bool(r and r["blob"]))
    return out


def _staging() -> str:
    """Local folder where a copy for a WebDAV target is prepared before the upload."""
    from .config import settings
    return str(settings.data_dir / "webdav-out")


def _remote(cfg: dict):
    """WebDAV target: (client, {rel lower: size}) of what is on the server, else None."""
    if cfg.get("target") != "webdav":
        return None
    from . import webdav
    try:
        c = webdav.client_for(WEBDAV_KEY, cfg["webdav_url"])
        have = {e["rel"].lower(): e["size"] for e in c.walk("") if not e["dir"]}
    except webdav.DavError as e:
        raise ExportError(str(e)) from None
    return c, have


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
    target = data.get("target", cur["target"])
    if target == "webdav":                 # export into a cloud folder (upload with verification)
        from . import webdav
        sub = data.get("sub", cur["sub"]) or ""
        if sub not in SUBS:
            raise ExportError(M("export.bad_sub"))
        url = data.get("webdav_url") or cur.get("webdav_url") or ""
        try:
            url = webdav.check_url(url)
            if data.get("webdav_password") or data.get("webdav_user") is not None:
                webdav.save_cred(WEBDAV_KEY, data.get("webdav_user") or "", data.get("webdav_password") or None)
            webdav.client_for(WEBDAV_KEY, url).test()
        except webdav.DavError as e:
            raise ExportError(str(e)) from None
        os.makedirs(_staging(), exist_ok=True)
        set_prefs({"album_export_webdav": url, "album_export_path": _staging(), "album_export_sub": sub,
                   "album_export_prefix": bool(data.get("prefix", cur["prefix"]))}, con)
        return config(con)
    if cur.get("webdav_url") and not data.get("path"):    # back from WebDAV: no target until a folder is chosen
        set_prefs({"album_export_webdav": "", "album_export_path": ""}, con)
        return config(con)
    set_prefs({"album_export_webdav": ""}, con)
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
    (made unique among the albums of this export). A folder chosen with "export into a new
    folder" wins."""
    own = con.execute("SELECT export_dir FROM st.albums WHERE id=?", (aid,)).fetchone()
    if own and own["export_dir"]:
        return own["export_dir"]
    r = con.execute("SELECT rel FROM st.album_export_items WHERE album_id=? AND root=? ORDER BY id DESC LIMIT 1",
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


def naming_of(con, aid: int, cfg: dict | None = None) -> dict:
    """The naming of an album: saved with the album, else from the old global switch
    "number prefix" (001_name) or the original name."""
    r = con.execute("SELECT naming FROM st.albums WHERE id=?", (aid,)).fetchone()
    if r and r["naming"]:
        try:
            return NM.normalize(json.loads(r["naming"]))
        except (ValueError, NM.NamingError):
            pass
    cfg = cfg or config(con)
    return NM.normalize({"preset": "nr_original"} if cfg["prefix"] else {})


def options_of(con, aid: int) -> dict:
    """Export options of an album (exportopts.py); default: copies like the originals."""
    r = con.execute("SELECT export_opts FROM st.albums WHERE id=?", (aid,)).fetchone()
    return EO.parse(r["export_opts"] if r else None)


def save_options(aid: int, data: dict) -> dict:
    con = get_con()
    try:
        o = EO.normalize(data)
    except EO.OptionsError as e:
        raise ExportError(str(e)) from None
    with tx(con):
        con.execute("UPDATE st.albums SET export_opts=? WHERE id=?", (json.dumps(o, sort_keys=True), aid))
    return options_info(con, aid)


def options_info(con, aid: int) -> dict:
    """Options of an album, whether copies with other options exist (they stay as they are)."""
    o = options_of(con, aid)
    r = con.execute("SELECT export_opts_used FROM st.albums WHERE id=?", (aid,)).fetchone()
    used = EO.parse(r["export_opts_used"]) if r and r["export_opts_used"] else None
    has = con.execute("SELECT 1 FROM st.album_export_items WHERE album_id=? AND state='ok' LIMIT 1", (aid,)).fetchone()
    return {"options": o, "choices": EO.PRESETS, "edges": EO.EDGES, "changed": bool(has) and used is not None and used != o}


def save_naming(aid: int, data: dict) -> dict:
    con = get_con()
    try:
        c = NM.normalize(data)
    except NM.NamingError as e:
        raise ExportError(str(e)) from None
    with tx(con):
        con.execute("UPDATE st.albums SET naming=? WHERE id=?", (json.dumps(c, sort_keys=True), aid))
    return c


def new_folder(con, aid: int) -> str:
    """"Export into a new folder": the next free "<album> (k)" folder, kept for later exports."""
    cfg = config(con)
    a = con.execute("SELECT name FROM st.albums WHERE id=?", (aid,)).fetchone()
    base = clean_name(a["name"]) or f"Album {aid}"
    used = {r[0].split("/", 1)[0].lower() for r in con.execute("SELECT rel FROM st.album_export_items WHERE root=?",
                                                                  (cfg.get("webdav_url") or cfg["path"],))}
    d, k = base, 2
    while d.lower() in used or os.path.lexists(os.path.join(cfg["path"], d)):
        d = f"{base} ({k})"
        k += 1
    with tx(con):
        con.execute("UPDATE st.albums SET export_dir=? WHERE id=?", (d, aid))
    return d


def _album_files(con, aid: int) -> list[tuple[str, dict]]:
    from .albums import ORDER, _file_of
    shas = [r[0] for r in con.execute(f"SELECT sha FROM st.album_items WHERE album_id=? {ORDER}", (aid,))]
    return [(sha, f) for sha in shas if (f := _file_of(sha))]


def _ctx_maker(con, c: dict, album: str):
    t = NM.template_of(c)
    ev_of = _event_of(con) if any("{" + k + "}" in t for k in ("event", "place")) else {}
    pers = _persons(con) if "{person}" in t else ({}, {})

    def ctx(sha: str) -> dict:
        ev = ev_of.get(sha) or {}
        return {"album": album, "event": tr_render(ev.get("title") or "") if ev else "", "place": ev.get("place") or "",
                "person": tr_render(person_folder(pers[0].get(sha, []), pers[1])) if pers[0].get(sha) else ""}
    return ctx


def names_preview(aid: int, data: dict | None = None, n: int = 5) -> dict:
    """Live preview of a naming: the new names of the first n pictures of the album (conflicts
    among them and with files already in the album folder get " (2)" and are flagged)."""
    con = get_con()
    a = con.execute("SELECT id, name FROM st.albums WHERE id=?", (aid,)).fetchone()
    if not a:
        raise ExportError(M("export.no_album"))
    try:
        c = NM.normalize(data) if data is not None else naming_of(con, aid)
    except NM.NamingError as e:
        raise ExportError(str(e)) from None
    cfg = config(con)
    files = _album_files(con, aid)
    nums = NM.numbers([f for _, f in files], c)
    ctx = _ctx_maker(con, c, a["name"])
    d = _album_dir(con, aid, a["name"], cfg["path"], set()) if cfg["path"] else clean_name(a["name"])
    taken: set = set()
    out = []
    for sha, f in files[:n]:
        want = NM.name(f, c, nums[f["id"]], ctx(sha))
        got = NM.unique(want, taken, (lambda x: os.path.lexists(os.path.join(cfg["path"], d, x))) if cfg["path"] else None)
        taken.add(got.lower())
        out.append({"original": f["name"], "name": got, "conflict": got != want})
    return {"naming": c, "folder": d, "items": out, "total": len(files), "changed": _naming_changed(con, aid, c)}


def _naming_changed(con, aid: int, c: dict) -> bool:
    """True when copies exist that were written with another naming (they are not renamed)."""
    r = con.execute("SELECT naming_used FROM st.albums WHERE id=?", (aid,)).fetchone()
    if not r or not r["naming_used"]:
        return False
    try:
        used = json.loads(r["naming_used"])
    except ValueError:
        return False
    has = con.execute("SELECT 1 FROM st.album_export_items WHERE album_id=? AND state='ok' LIMIT 1", (aid,)).fetchone()
    return bool(has) and used != c


def plan(album_ids: list[int] | None = None, con=None, samples: int = 40) -> dict:
    """What an export would write. Nothing is written."""
    con = con or get_con()
    cfg = config(con)
    if not cfg["path"]:
        raise ExportError(M("export.not_set"))
    root = cfg["path"]
    rem = _remote(cfg)
    if rem:                                # WebDAV target: the server decides what exists
        root = cfg["webdav_url"]
        exists = lambda x: x.lower() in rem[1]      # noqa: E731
    else:
        exists = lambda x: os.path.lexists(os.path.join(root, x))      # noqa: E731
    albums = con.execute("SELECT id, name FROM st.albums ORDER BY name COLLATE NOCASE, id").fetchall()
    if album_ids:
        want = {int(a) for a in album_ids}
        albums = [a for a in albums if a["id"] in want]
    ev_of = _event_of(con) if cfg["sub"] == "event" else {}
    used: set[str] = set()
    taken = {r[0].lower() for r in con.execute("SELECT rel FROM st.album_export_items WHERE root=?", (root,))}
    new, deleted, modified, unchanged, per_album = [], [], [], 0, []
    from . import sensitive
    hidden = sensitive.excluded_shas(con)        # marked sensitive: no new copies (unless allowed)
    n_sensitive = 0
    for a in albums:
        d = _album_dir(con, a["id"], a["name"], root, used)
        used.add(d.lower())
        c = naming_of(con, a["id"], cfg)
        o = options_of(con, a["id"])
        oi = options_info(con, a["id"])
        # copies of this album in its current folder (an older folder after "new folder" does not count)
        have = {r["sha"]: dict(r) for r in con.execute(
            "SELECT * FROM st.album_export_items WHERE album_id=? AND root=? AND kind='main' AND substr(rel, 1, ?) = ?",
            (a["id"], root, len(d) + 1, d + "/"))}
        files = _album_files(con, a["id"])
        nums = NM.numbers([f for _, f in files], c)
        ctx = _ctx_maker(con, c, a["name"])
        n_new = 0
        names = []
        for sha, f in files:
            row = have.get(sha)
            if row:
                if row["state"] in ("deleted", "modified"):
                    state = row["state"]
                elif rem:
                    sz = rem[1].get(row["rel"].lower())
                    state = "deleted" if sz is None else ("ok" if sz == row["size"] else "modified")
                else:
                    state = _copy_state(root, row)
                if state == "deleted":
                    deleted.append({"id": row["id"], "rel": row["rel"]})
                elif state == "modified":
                    modified.append({"id": row["id"], "rel": row["rel"]})
                else:
                    unchanged += 1
                continue
            if sha in hidden:
                n_sensitive += 1
                continue
            when = (f.get("taken_at") or "")[:10]
            if cfg["sub"] == "year":
                sub = render("{year}", {"year": when[:4] or tr_render(M("library.no_date"))})
            elif cfg["sub"] == "event":
                ev = ev_of.get(sha)
                sub = render("{event}", {"event": tr_render(ev.get("folder_name")) if ev else ""})
            else:
                sub = ""
            name = EO.out_name(NM.name(f, c, nums[f["id"]], ctx(sha)), f, o)
            want = posixpath.join(*[x for x in (d, sub, name) if x])
            rel = NM.unique(want, taken, exists)
            taken.add(rel.lower())
            comps = []
            for cp in _companions(f):
                crel = NM.unique(NM.companion_rel(f["name"], cp, rel), taken, exists)
                taken.add(crel.lower())
                comps.append({"src": cp, "rel": crel})
            new.append({"album_id": a["id"], "file_id": f["id"], "src": f["path"], "sha": sha, "rel": rel,
                        "size": EO.estimate(f, o), "conflict": rel != want, "companions": comps,
                        "media": f.get("media") or "image", "fx": EO.fx(f), "opts": o,
                        "converted": EO.needs(f, o), "opts_skipped": EO.skipped(f, o)})
            names.append({"original": f["name"], "rel": rel, "conflict": rel != want})
            n_new += 1
        per_album.append({"id": a["id"], "name": a["name"], "folder": d, "pictures": len(files), "new": n_new,
                          "options": o, "options_changed": oi["changed"], "naming": c, "naming_changed": _naming_changed(con, a["id"], c), "names": names[:5]})
    try:
        probe = cfg["path"]
        while not os.path.exists(probe) and probe != "/":
            probe = os.path.dirname(probe)
        free = None if rem else shutil.disk_usage(probe).free     # free space on a server: unknown
    except OSError:
        free = None
    need = sum(n["size"] for n in new)
    folders: dict[str, int] = {}
    for n in new:                       # folder tree: every level with the number of new files below it
        parts = n["rel"].split("/")[:-1]
        for i in range(1, len(parts) + 1):
            k = "/".join(parts[:i])
            folders[k] = folders.get(k, 0) + 1 + len(n["companions"])
    return {"config": cfg, "root": root, "new": new, "deleted": deleted, "modified": modified, "albums": per_album,
            "counts": {"new": len(new), "unchanged": unchanged, "deleted": len(deleted), "modified": len(modified),
                       "albums": len(per_album), "companions": sum(len(n["companions"]) for n in new),
                       "conflicts": sum(1 for n in new if n["conflict"]),
                       "videos": sum(1 for n in new if n["media"] == "video"),
                       "converted": sum(1 for n in new if n["converted"]),
                       "opts_skipped": sum(1 for n in new if n["opts_skipped"]), "sensitive": n_sensitive},
            "bytes": need, "free": free, "enough_space": free is None or free > need * 1.05 + 50 * 1024 * 1024,
            "sample": [n["rel"] for n in new[:samples]],
            "tree": [{"folder": k, "n": v} for k, v in sorted(folders.items())[:200]]}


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
        root = p["root"]
        dav = _remote(p["config"])
        local = _staging() if dav else root
        owner = None if dav else _owner_of(root)

        def put(src, rel, fx=None, opts=None, sha=None):
            """One copy: into the folder, or prepared locally and uploaded with verification."""
            dst = os.path.join(local, rel)
            if dav and os.path.lexists(dst):
                os.unlink(dst)                  # a leftover of an interrupted upload
            got, size, mtime = (EO.write(src, dst, fx, opts, sha, owner) if fx is not None
                                else _copy(src, dst, sha, owner))
            if dav:
                try:
                    dav[0].upload(dst, rel, got)
                finally:
                    os.unlink(dst)
            return got, size, mtime
        copied, companions, errors, now = 0, 0, [], time.time()
        for n in p["new"]:
            try:
                sha, size, mtime = put(str(abs_path(n["src"])), n["rel"], n["fx"], n["opts"], n["sha"])
                with tx(con):
                    con.execute("INSERT INTO st.album_export_items(album_id, sha, src_path, root, rel, copy_sha, size, mtime, "
                                "state, copied_at) VALUES(?,?,?,?,?,?,?,?,'ok',?)",
                                (n["album_id"], n["sha"], n["src"], root, n["rel"], sha, size, mtime, now))
                copied += 1
                for cp in n["companions"]:          # live photo video, sidecars: same new name
                    try:
                        csha, csize, cmt = put(str(abs_path(cp["src"])), cp["rel"])
                        with tx(con):
                            con.execute("INSERT INTO st.album_export_items(album_id, sha, src_path, root, rel, copy_sha, size, "
                                        "mtime, state, kind, copied_at) VALUES(?,?,?,?,?,?,?,?,'ok','companion',?)",
                                        (n["album_id"], n["sha"], cp["src"], root, cp["rel"], csha, csize, cmt, now))
                        companions += 1
                    except (OSError, FileExistsError, ValueError) as e:
                        errors.append({"src": cp["src"], "error": tr_render(str(e))[:200]})
            except (OSError, FileExistsError, ValueError) as e:
                errors.append({"src": n["src"], "error": tr_render(str(e))[:200]})
        with tx(con):                       # remember what the user did in the export folder
            for d in p["deleted"]:
                con.execute("UPDATE st.album_export_items SET state='deleted' WHERE id=?", (d["id"],))
            for m in p["modified"]:
                con.execute("UPDATE st.album_export_items SET state='modified' WHERE id=?", (m["id"],))
        with tx(con):                       # naming of the copies written now (a later change is noticed)
            for al in p["albums"]:
                if al["new"]:
                    con.execute("UPDATE st.albums SET naming_used=?, export_opts_used=? WHERE id=?",
                                (json.dumps(al["naming"], sort_keys=True), json.dumps(al["options"], sort_keys=True), al["id"]))
        if copied:
            _journal(con, "album_export", None, root, M("export.reason", n=copied, a=p["counts"]["albums"]),
                     {"copied": copied, "errors": len(errors)})
            _occ(con, root)
        return {"dry_run": False, "copied": copied, "companions": companions, "errors": errors, "counts": p["counts"]}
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
    r = con.execute("SELECT COUNT(*) n, MAX(copied_at) at FROM st.album_export_items WHERE root=? AND state='ok' AND kind='main'",
                    (cfg.get("webdav_url") or cfg["path"],)).fetchone()
    return {"config": cfg, "copies": r["n"], "exported_at": r["at"], "busy": _lock.locked()}
