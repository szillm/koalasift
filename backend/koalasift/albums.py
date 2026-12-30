# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Organize, part 2: virtual albums.

An album is a named list of pictures, stored by content hash in state.db (st.albums,
st.album_items): nothing is moved or copied, and an album survives moves, renames and the
folder structure. Pictures whose content is no longer in the selection are kept but not shown.
"""
from __future__ import annotations

import time

from .catalog import get_catalog, public
from .db import tx


def _shas_of_ids(ids) -> list[str]:
    cat = get_catalog()
    out = []
    for i in ids:
        f = cat.files.get(int(i))
        if f and f["sha256"] not in out:
            out.append(f["sha256"])
    return out


def _file_of(sha: str):
    """The file shown for a content: from an original folder first, then the shortest path."""
    cat = get_catalog()
    ids = cat.by_sha.get(sha) or []
    if not ids:
        return None
    return min((cat.files[i] for i in ids), key=lambda f: (f.get("role") != "original", len(f["path"]), f["path"]))


def listing(con) -> list[dict]:
    out = []
    for a in con.execute("SELECT * FROM st.albums ORDER BY created_at DESC, id DESC"):
        shas = [r[0] for r in con.execute("SELECT sha FROM st.album_items WHERE album_id=? ORDER BY added_at, sha",
                                          (a["id"],))]
        present = [s for s in shas if _file_of(s)]
        cover = a["cover"] if a["cover"] in present else (present[0] if present else None)
        f = _file_of(cover) if cover else None
        out.append({"id": a["id"], "name": a["name"], "n": len(present), "missing": len(shas) - len(present),
                    "created_at": a["created_at"], "cover": cover, "cover_thumb": f.get("thumb") if f else None})
    return out


def detail(con, aid: int) -> dict | None:
    a = con.execute("SELECT * FROM st.albums WHERE id=?", (aid,)).fetchone()
    if not a:
        return None
    items = []
    for (sha,) in con.execute("SELECT sha FROM st.album_items WHERE album_id=? ORDER BY added_at, sha", (aid,)):
        f = _file_of(sha)
        if f:
            items.append(public(f))
    items.sort(key=lambda f: (f.get("taken_at") or "", f["path"]))
    return {"id": a["id"], "name": a["name"], "created_at": a["created_at"], "cover": a["cover"],
            "items": items, "total": len(items)}


def create(con, name: str, shas: list[str] | None = None, ids: list[int] | None = None) -> int:
    name = (name or "").strip()[:120]
    if not name:
        raise ValueError("name")
    shas = list(shas or []) + [s for s in _shas_of_ids(ids or []) if s not in (shas or [])]
    now = time.time()
    with tx(con):
        cur = con.execute("INSERT INTO st.albums(name, cover, created_at) VALUES(?,?,?)",
                          (name, shas[0] if shas else None, now))
        aid = cur.lastrowid
        con.executemany("INSERT OR IGNORE INTO st.album_items(album_id, sha, added_at) VALUES(?,?,?)",
                        [(aid, s, now) for s in shas])
    return aid


def rename(con, aid: int, name: str) -> None:
    name = (name or "").strip()[:120]
    if not name:
        raise ValueError("name")
    with tx(con):
        con.execute("UPDATE st.albums SET name=? WHERE id=?", (name, aid))


def delete(con, aid: int) -> None:
    with tx(con):
        con.execute("DELETE FROM st.album_items WHERE album_id=?", (aid,))
        con.execute("DELETE FROM st.albums WHERE id=?", (aid,))


def change(con, aid: int, add: list[int], remove: list[int]) -> dict:
    now = time.time()
    a, r = _shas_of_ids(add), _shas_of_ids(remove)
    with tx(con):
        con.executemany("INSERT OR IGNORE INTO st.album_items(album_id, sha, added_at) VALUES(?,?,?)",
                        [(aid, s, now) for s in a])
        con.executemany("DELETE FROM st.album_items WHERE album_id=? AND sha=?", [(aid, s) for s in r])
        con.execute("UPDATE st.albums SET cover=(SELECT sha FROM st.album_items WHERE album_id=? ORDER BY added_at LIMIT 1) "
                    "WHERE id=? AND (cover IS NULL OR cover NOT IN (SELECT sha FROM st.album_items WHERE album_id=?))",
                    (aid, aid, aid))
    return {"added": len(a), "removed": len(r)}
