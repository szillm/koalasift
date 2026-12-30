# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Folders and files with missing rights: shown as a warning with a chown suggestion instead of
being left out silently.

Two cases:
- skipped: KoalaSift could not read it at all, so it is missing from the tree and the index.
- foreign: KoalaSift can read it (the reader has CAP_DAC_OVERRIDE), but the owner the source
  expects (Nextcloud: www-data, folders: the owner of the source folder) cannot - typically a
  folder restored from a backup as root. Nextcloud does not show such files either.
"""
from __future__ import annotations

import errno
import os
import posixpath
import stat
import time

from .config import settings
from .db import get_con, tx
from .i18n import M, render

MAX_ROWS = 2000
R, X = 4, 1


def _owner_name(uid: int | None) -> str:
    if uid is None:
        return "?"
    return {0: "root", 33: "www-data"}.get(uid, str(uid))


def _mode(m: int | None) -> str:
    return "?" if m is None else f"{stat.S_IMODE(m):o}"


def can_read(st: os.stat_result, uid: int, gid: int, is_dir: bool) -> bool:
    """Would uid:gid be allowed to read (and, for a folder, enter) it? Group rights count only
    for a real group (gid 0 is the group of files Nextcloud writes, not one it is a member of)."""
    if uid == 0:
        return True
    need = (R | X) if is_dir else R
    if st.st_uid == uid:
        bits = (st.st_mode >> 6) & 7
    elif gid and st.st_gid == gid:
        bits = (st.st_mode >> 3) & 7
    else:
        bits = st.st_mode & 7
    return bits & need == need


def expected_owner(lib) -> tuple[int, int]:
    """Owner the files of a source should have: Nextcloud 33:0 (the owner of the source folder),
    folders PUID:PGID if given, else the owner of the source folder."""
    from .sources import owner_for
    o = owner_for(lib, lib.root)
    if o:
        return o
    return (33, 0) if lib.kind == "nextcloud" else (0, 0)


def _who(lib, uid: int, gid: int) -> str:
    # ids as text: no thousands separators in user and group ids
    if lib.kind == "nextcloud":
        return M("access.who_nextcloud", uid=str(uid))
    return M("access.who_owner", ids=f"{uid}:{gid}")


class Collector:
    """Gathers problems while a job walks the folders. Below a folder that already has a
    problem nothing more is reported (the chown suggestion covers it)."""

    def __init__(self, origin: str):
        self.origin = origin
        self.rows: dict[str, dict] = {}
        self.total = 0
        self._exp: dict[str, tuple[int, int]] = {}

    def _expected(self, lib) -> tuple[int, int]:
        if lib.prefix not in self._exp:
            self._exp[lib.prefix] = expected_owner(lib)
        return self._exp[lib.prefix]

    def _add(self, rel: str, **row) -> None:
        if rel in self.rows:
            old = self.rows[rel]
            if row.get("skipped") and not old["skipped"]:
                old.update(row)
            return
        self.total += 1
        if len(self.rows) < MAX_ROWS:
            self.rows[rel] = {"kind": "dir", "skipped": 0, "n": 0, "uid": None, "gid": None,
                              "mode": None, **row}

    def check_dir(self, lib, rel: str, st: os.stat_result) -> bool:
        """A folder the walker can enter: is it readable for the expected owner? True = problem."""
        uid, gid = self._expected(lib)
        if can_read(st, uid, gid, True):
            return False
        self._add(rel, kind="dir", skipped=0, uid=st.st_uid, gid=st.st_gid, mode=st.st_mode,
                  reason=M("access.dir_foreign", owner=_owner_name(st.st_uid), ids=f"{st.st_uid}:{st.st_gid}",
                           mode=_mode(st.st_mode), who=_who(lib, uid, gid)))
        return True

    def check_file(self, lib, folder: str, st: os.stat_result) -> None:
        """An image file: counted per folder."""
        uid, gid = self._expected(lib)
        if can_read(st, uid, gid, False):
            return
        r = self.rows.get(folder)
        if r and r["kind"] == "files":
            r["n"] += 1
            return
        if r:                                   # the folder itself is already reported
            return
        self._add(folder, kind="files", skipped=0, n=1, uid=st.st_uid, gid=st.st_gid, mode=st.st_mode,
                  reason=M("access.files_foreign", owner=_owner_name(st.st_uid), ids=f"{st.st_uid}:{st.st_gid}",
                           mode=_mode(st.st_mode), who=_who(lib, uid, gid)))

    def unreadable(self, lib, rel: str, err: OSError, is_dir: bool = True, folder: str | None = None) -> None:
        """KoalaSift itself could not read it: it is left out."""
        from .paths import abs_path
        try:
            st = os.stat(abs_path(rel), follow_symlinks=False)
            uid, gid, mode = st.st_uid, st.st_gid, st.st_mode
            own = M("access.owned_by", owner=_owner_name(uid), ids=f"{uid}:{gid}", mode=_mode(mode))
        except Exception:
            uid = gid = mode = None
            own = ""
        why = M("access.no_permission") if err.errno in (errno.EACCES, errno.EPERM) else (err.strerror or str(err))
        target = rel if is_dir else (folder or posixpath.dirname(rel))
        if not is_dir:
            r = self.rows.get(target)
            if r and r["kind"] == "files" and r["skipped"]:
                r["n"] += 1
                return
        self._add(target, kind="dir" if is_dir else "files", skipped=1, n=0 if is_dir else 1,
                  uid=uid, gid=gid, mode=mode,
                  reason=M("access.skipped_dir" if is_dir else "access.skipped_file", own=own, why=why))

    def set_count(self, rel: str, n: int) -> None:
        r = self.rows.get(rel)
        if r and r["kind"] == "dir" and not r["skipped"]:
            r["n"] = n

    def save(self, con, libs) -> None:
        """Replace the findings for the walked sources (inside the caller's transaction). The
        listing walks everything and replaces the scan's findings, too; a scan only its own."""
        from . import sources
        for lib in libs:
            w, args = sources.in_sql(lib)
            if self.origin == "list":
                con.execute(f"DELETE FROM st.access_issues WHERE {w}", args)
            else:
                con.execute(f"DELETE FROM st.access_issues WHERE origin=? AND {w}", [self.origin, *args])
        now = time.time()
        con.executemany(
            "INSERT OR REPLACE INTO st.access_issues(path, origin, kind, skipped, n, uid, gid, mode, reason, found_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?)",
            [(p, self.origin, r["kind"], r["skipped"], r["n"], r["uid"], r["gid"], r["mode"], r["reason"], now)
             for p, r in self.rows.items()])

    def summary(self) -> str:
        if not self.total:
            return ""
        skipped = sum(1 for r in self.rows.values() if r["skipped"])
        # appended to a stored job message: i18n marker
        if skipped:
            return M("access.summary_skipped", total=self.total, skipped=skipped)
        return M("access.summary", total=self.total)


# ---------------------------------------------------------------- shown in the UI
def _mounts() -> list[tuple[str, str]]:
    env = os.environ
    root = (env.get("KS_LIBRARY_ROOT", "") or "/library").rstrip("/") or "/library"
    return [(root, env.get("KS_LIBRARY_HOST_PATH", "")),
            ("/media", env.get("KS_MEDIA_HOST_PATH", "") or "/media"),
            ("/mnt", env.get("KS_MNT_HOST_PATH", "") or "/mnt")]


def host_path(container_path: str) -> str:
    """Path on the host (the chown runs there); unknown mounts stay as they are."""
    for c, h in _mounts():
        if h and (container_path == c or container_path.startswith(c + "/")):
            return h.rstrip("/").replace("\\", "/") + container_path[len(c):]
    return container_path


def _dq(s: str) -> str:
    return s.replace("\\", "\\\\").replace('"', '\\"').replace("$", "\\$").replace("`", "\\`")


def items() -> dict:
    from . import sources
    from .occ import _occ_path
    from .paths import abs_path, library_of
    con = get_con()
    rows = con.execute("SELECT path, origin, kind, skipped, n, uid, gid, mode, reason, found_at "
                       "FROM st.access_issues ORDER BY path, origin").fetchall()
    seen: dict[str, dict] = {}
    for r in rows:
        if not sources.in_filter(r["path"]):
            continue
        it = seen.get(r["path"])
        if it and (it["skipped"] or not r["skipped"]):
            continue
        seen[r["path"]] = dict(r)
    out = []
    for p, r in seen.items():
        lib = library_of(p)
        if lib is None:
            continue
        uid, gid = expected_owner(lib)
        try:
            host = host_path(str(abs_path(p)))
        except Exception:
            host = p
        cmd = f'sudo chown -R {uid}:{gid} "{_dq(host)}"'
        owner_bits = ((r["mode"] or 0) >> 6) & 7
        if r["mode"] is not None and owner_bits & (R | X) != (R | X):
            cmd += f' && sudo chmod -R u+rwX "{_dq(host)}"'
        occ = None
        if lib.kind == "nextcloud":
            op = _occ_path(p)
            if op:
                occ = settings.occ_template.replace("{path}", _dq(op))
        out.append({"path": p, "kind": r["kind"], "skipped": bool(r["skipped"]), "n": r["n"],
                    "owner": None if r["uid"] is None else f'{r["uid"]}:{r["gid"]}',
                    "mode": None if r["mode"] is None else _mode(r["mode"]),
                    "reason": render(r["reason"]), "origin": r["origin"], "found_at": r["found_at"],
                    "host_path": host, "command": cmd, "occ": occ, "source_kind": lib.kind})
    out.sort(key=lambda x: (not x["skipped"], x["path"]))
    cmds = [x["command"] for x in out]
    occs = sorted({x["occ"] for x in out if x["occ"]})
    return {"items": out, "total": len(out), "script": "\n".join(cmds + occs)}
