# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""WebDAV: sources in a cloud or on a NAS (Nextcloud, ownCloud, Synology, ...) and an export
target - without FUSE and without a privileged container, only HTTP.

Source: the folder tree is listed with PROPFIND; pictures and videos of the selected folders are
downloaded into a local mirror under the data folder (the cache, capped by a size limit: pref
webdav_cache_gb). The normal scan analyses that mirror; thumbnails and previews are made
locally. Interrupted downloads continue where they stopped (Range). Files removed on the server
disappear from the mirror (the index marks them missing) - the mirror is KoalaSift's own copy,
nothing on the server is deleted.
Moving into the cleanup folder (mode "Aufräumen" only) is a WebDAV MOVE on the server plus the
same move in the mirror, with journal and undo like every other move (actions._move).
Credentials: app password encrypted in st.credentials (secretbox.py), never logged or sent to
the UI. New WebDAV sources default to "Bewahren & Sortieren".
"""
from __future__ import annotations

import base64
import email.utils
import hashlib
import http.client
import json
import logging
import os
import posixpath
import shutil
import ssl
import time
import urllib.parse
import xml.etree.ElementTree as ET

from .config import settings
from .i18n import M

log = logging.getLogger("koalasift.webdav")
DAV = "{DAV:}"
TIMEOUT = 60
CHUNK = 1 << 20
MEDIA_EXTS = {".jpg", ".jpeg", ".png", ".heic", ".heif", ".webp", ".gif", ".tif", ".tiff", ".bmp", ".avif",
              ".dng", ".cr2", ".cr3", ".nef", ".arw", ".orf", ".rw2", ".raf",
              ".mp4", ".m4v", ".mov", ".3gp", ".webm", ".mkv", ".avi", ".mts", ".xmp", ".aae"}


class DavError(ValueError):
    """Message is an i18n marker (M())."""


def cache_dir():
    return settings.data_dir / "webdav-cache"


def check_url(url: str) -> str:
    url = (url or "").strip()
    u = urllib.parse.urlsplit(url)
    if u.scheme not in ("http", "https") or not u.hostname or u.username or u.password:
        raise DavError(M("webdav.bad_url"))
    return url.rstrip("/")


class Client:
    def __init__(self, url: str, user: str, password: str, timeout: int = TIMEOUT):
        self.url = check_url(url)
        u = urllib.parse.urlsplit(self.url)
        self.scheme, self.host, self.port = u.scheme, u.hostname, u.port
        self.base = urllib.parse.unquote(u.path or "/").rstrip("/")
        self.timeout = timeout
        self._auth = "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()

    def __repr__(self) -> str:                      # never shows the password
        return f"<webdav {self.scheme}://{self.host}{self.base}>"

    # ------------------------------------------------------------ http
    def _conn(self):
        if self.scheme == "https":
            return http.client.HTTPSConnection(self.host, self.port, timeout=self.timeout, context=ssl.create_default_context())
        return http.client.HTTPConnection(self.host, self.port, timeout=self.timeout)

    def href(self, rel: str) -> str:
        p = posixpath.join(self.base, rel.strip("/")) if rel.strip("/") else (self.base or "/")
        return urllib.parse.quote(p if p.startswith("/") else "/" + p)

    def request(self, method: str, rel: str, body=None, headers: dict | None = None, ok=(200, 201, 204, 207)):
        h = {"Authorization": self._auth, "User-Agent": "KoalaSift"}
        h.update(headers or {})
        c = self._conn()
        try:
            c.request(method, self.href(rel), body=body, headers=h)
            r = c.getresponse()
        except (OSError, http.client.HTTPException) as e:
            c.close()
            raise DavError(M("webdav.unreachable", error=e.__class__.__name__)) from None
        if r.status not in ok:
            r.read()
            c.close()
            if r.status in (401, 403):
                raise DavError(M("webdav.denied", status=r.status))
            raise DavError(M("webdav.http_error", method=method, status=r.status))
        return c, r

    def _simple(self, method, rel, body=None, headers=None, ok=(200, 201, 204, 207)) -> bytes:
        c, r = self.request(method, rel, body, headers, ok)
        try:
            return r.read()
        finally:
            c.close()

    # ------------------------------------------------------------ listing
    def propfind(self, rel: str = "", depth: int = 1) -> list[dict]:
        body = (b'<?xml version="1.0"?><d:propfind xmlns:d="DAV:"><d:prop><d:resourcetype/>'
                b'<d:getcontentlength/><d:getlastmodified/><d:getetag/></d:prop></d:propfind>')
        raw = self._simple("PROPFIND", rel, body, {"Depth": str(depth), "Content-Type": "application/xml"}, ok=(207,))
        out = []
        try:
            root = ET.fromstring(raw)
        except ET.ParseError:
            raise DavError(M("webdav.bad_answer")) from None
        for resp in root.findall(f"{DAV}response"):
            href = urllib.parse.unquote(urllib.parse.urlsplit(resp.findtext(f"{DAV}href") or "").path)
            path = href.rstrip("/")
            if not path.startswith(self.base):
                continue
            r = path[len(self.base):].strip("/")
            prop = resp.find(f"{DAV}propstat/{DAV}prop")
            if prop is None:
                continue
            is_dir = prop.find(f"{DAV}resourcetype/{DAV}collection") is not None
            size = int(prop.findtext(f"{DAV}getcontentlength") or 0)
            lm = prop.findtext(f"{DAV}getlastmodified")
            try:
                mtime = email.utils.parsedate_to_datetime(lm).timestamp() if lm else 0.0
            except (TypeError, ValueError):
                mtime = 0.0
            out.append({"rel": r, "dir": is_dir, "size": size, "mtime": mtime, "etag": (prop.findtext(f"{DAV}getetag") or "").strip('"')})
        return out

    def walk(self, rel: str = "", skip=()) -> list[dict]:
        """All entries below rel, folder by folder (Depth 1; Depth infinity is often switched off)."""
        out, todo, seen = [], [rel.strip("/")], set()
        while todo:
            cur = todo.pop()
            if cur in seen:
                continue
            seen.add(cur)
            for e in self.propfind(cur, 1):
                if e["rel"] == cur:
                    continue
                name = posixpath.basename(e["rel"])
                if name.startswith(".") or name in skip:
                    continue
                out.append(e)
                if e["dir"]:
                    todo.append(e["rel"])
        return out

    def test(self) -> dict:
        """Connection test: the folder can be listed."""
        e = self.propfind("", 0)
        if not e or not e[0]["dir"]:
            raise DavError(M("webdav.not_a_folder"))
        return {"ok": True}

    # ------------------------------------------------------------ files
    def download(self, rel: str, dst: str, size: int | None = None) -> None:
        """Into dst; an interrupted download (dst.part) continues where it stopped."""
        part = dst + ".part"
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        have = os.path.getsize(part) if os.path.exists(part) else 0
        if size is not None and have > size:
            os.unlink(part)
            have = 0
        hdr = {"Range": f"bytes={have}-"} if have else {}
        c, r = self.request("GET", rel, headers=hdr, ok=(200, 206))
        try:
            mode = "ab" if r.status == 206 and have else "wb"
            with open(part, mode) as fo:
                try:
                    while True:
                        b = r.read(CHUNK)
                        if not b:
                            break
                        fo.write(b)
                except (OSError, http.client.HTTPException):    # connection lost: .part stays, next time it goes on
                    fo.flush()
                    raise DavError(M("webdav.incomplete", path=rel)) from None
                fo.flush()
                os.fsync(fo.fileno())
        finally:
            c.close()
        if size is not None and os.path.getsize(part) != size:
            raise DavError(M("webdav.incomplete", path=rel))
        os.replace(part, dst)

    def sha256(self, rel: str) -> str:
        h = hashlib.sha256()
        c, r = self.request("GET", rel, ok=(200,))
        try:
            while True:
                b = r.read(CHUNK)
                if not b:
                    break
                h.update(b)
        finally:
            c.close()
        return h.hexdigest()

    def make_dirs(self, rel_dir: str) -> None:
        parts = [p for p in rel_dir.strip("/").split("/") if p]
        for i in range(1, len(parts) + 1):
            self._simple("MKCOL", "/".join(parts[:i]), ok=(201, 405))      # 405: exists already

    def upload(self, src: str, rel: str, sha: str | None = None, verify: bool = True) -> str:
        """PUT, never overwrites; verified by size and (verify) by reading it back (SHA-256)."""
        if self.exists(rel):
            raise FileExistsError(rel)
        self.make_dirs(posixpath.dirname(rel))
        size = os.path.getsize(src)
        local = sha or _sha_file(src)
        with open(src, "rb") as fi:
            self._simple("PUT", rel, fi, {"Content-Length": str(size), "If-None-Match": "*"}, ok=(200, 201, 204))
        info = self.propfind(rel, 0)
        if not info or info[0]["size"] != size:
            raise DavError(M("webdav.verify_failed", path=rel))
        if verify and self.sha256(rel) != local:
            raise DavError(M("webdav.verify_failed", path=rel))
        return local

    def exists(self, rel: str) -> bool:
        try:
            self._simple("PROPFIND", rel, None, {"Depth": "0"}, ok=(207,))
            return True
        except DavError:
            return False

    def move(self, src_rel: str, dst_rel: str) -> None:
        """MOVE without overwriting; the target folder is created first."""
        self.make_dirs(posixpath.dirname(dst_rel))
        dest = f"{self.scheme}://{self.host}{':' + str(self.port) if self.port else ''}{self.href(dst_rel)}"
        self._simple("MOVE", src_rel, None, {"Destination": dest, "Overwrite": "F"}, ok=(201, 204))


def _sha_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(CHUNK), b""):
            h.update(b)
    return h.hexdigest()


# ---------------------------------------------------------------- credentials
def save_cred(key: str, user: str, password: str | None) -> None:
    from . import backup
    from .db import get_con
    backup.save_cred(get_con(), key, user, password)


def client_for(key: str, url: str) -> Client:
    from .db import get_con
    from . import secretbox
    r = get_con().execute("SELECT user, blob FROM st.credentials WHERE key=?", (key,)).fetchone()
    if not r:
        raise DavError(M("webdav.no_credentials"))
    return Client(url, r["user"] or "", secretbox.decrypt(r["blob"] or ""))


def source_key(sid: int) -> str:
    return f"source:{sid}"


def mirror_root(slug: str) -> str:
    return str(cache_dir() / slug)


def client_of(lib) -> Client:
    return client_for(source_key(lib.sid), lib.base)


def rel_remote(lib, rel: str) -> str:
    """Stored path of a file of a WebDAV source -> path on the server (below the source URL)."""
    return rel[len(lib.prefix):].strip("/") if lib.prefix and rel.startswith(lib.prefix) else rel.strip("/")


def remote_move(lib, src_rel: str, dst_rel: str) -> None:
    client_of(lib).move(rel_remote(lib, src_rel), rel_remote(lib, dst_rel))


# ---------------------------------------------------------------- mirror (source)
def _info_path(lib) -> str:
    return lib.root.rstrip("/") + ".json"


def info(lib) -> dict:
    """Last listing: number of files and bytes (shown before the first scan)."""
    try:
        with open(_info_path(lib), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def mirror_tree(lib) -> dict:
    """List the server and create the folder tree in the mirror (no file downloaded yet)."""
    from .paths import cleanup_names
    c = client_of(lib)
    entries = c.walk("", skip=set(cleanup_names()))
    os.makedirs(lib.root, exist_ok=True)
    files = [e for e in entries if not e["dir"] and os.path.splitext(e["rel"])[1].lower() in MEDIA_EXTS]
    for e in entries:
        if e["dir"]:
            os.makedirs(os.path.join(lib.root, e["rel"]), exist_ok=True)
    data = {"files": len(files), "bytes": sum(e["size"] for e in files), "folders": sum(1 for e in entries if e["dir"]),
            "listed_at": time.time()}
    with open(_info_path(lib), "w", encoding="utf-8") as f:
        json.dump(data, f)
    return {**data, "entries": entries}


def sync_source(lib, included, job=None, limit_bytes: int | None = None) -> dict:
    """Bring the mirror up to date for the selected folders: download new and changed files,
    remove files from the mirror that are gone on the server. Resumes interrupted downloads."""
    t = mirror_tree(lib)
    remote = {}
    for e in t["entries"]:
        if e["dir"] or os.path.splitext(e["rel"])[1].lower() not in MEDIA_EXTS:
            continue
        rel = posixpath.join(lib.prefix, e["rel"]) if lib.prefix else e["rel"]
        if included(posixpath.dirname(rel)):
            remote[e["rel"]] = e
    todo = []
    for r, e in remote.items():
        p = os.path.join(lib.root, r)
        try:
            st = os.stat(p)
            if st.st_size == e["size"] and abs(st.st_mtime - e["mtime"]) < 2:
                continue
        except OSError:
            pass
        todo.append(e)
    need = sum(e["size"] for e in todo)
    have = _mirror_bytes(lib.root)
    if limit_bytes is not None and have + need > limit_bytes:
        raise DavError(M("webdav.cache_full", need=round((have + need) / 1e9, 1), limit=round(limit_bytes / 1e9, 1)))
    c = client_of(lib)
    done = errors = 0
    for e in todo:
        if job is not None:
            job.update(phase=M("webdav.phase_download", n=done + 1, total=len(todo)))
            job.checkpoint()
        p = os.path.join(lib.root, e["rel"])
        try:
            c.download(e["rel"], p, e["size"])
            if e["mtime"]:
                os.utime(p, (time.time(), e["mtime"]))
            done += 1
        except DavError as ex:
            log.warning("download failed: %s", ex)
            errors += 1
    removed = 0
    from .paths import cleanup_names
    skip = set(cleanup_names())
    for dp, dn, fn in os.walk(lib.root):
        dn[:] = [d for d in dn if d not in skip]   # the cleanup folder: moved files, needed for undo
        for n in fn:
            if n.endswith(".part"):
                continue
            r = os.path.relpath(os.path.join(dp, n), lib.root).replace(os.sep, "/")
            rel = posixpath.join(lib.prefix, r) if lib.prefix else r
            if included(posixpath.dirname(rel)) and r not in remote:
                os.unlink(os.path.join(dp, n))          # only our own mirror copy
                removed += 1
    return {"downloaded": done, "errors": errors, "removed": removed, "bytes": need}


def _mirror_bytes(root: str) -> int:
    n = 0
    for dp, _dn, fn in os.walk(root):
        for f in fn:
            try:
                n += os.path.getsize(os.path.join(dp, f))
            except OSError:
                pass
    return n


def drop_mirror(lib) -> None:
    """Remove KoalaSift's mirror of a source (only below the data folder)."""
    root = os.path.realpath(lib.root)
    base = os.path.realpath(str(cache_dir()))
    if root.startswith(base + os.sep):
        shutil.rmtree(root, ignore_errors=True)
        try:
            os.unlink(_info_path(lib))
        except OSError:
            pass
