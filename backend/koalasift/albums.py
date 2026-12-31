# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Organize, part 2: virtual albums.

An album is a named list of pictures, stored by content hash in state.db (st.albums,
st.album_items): nothing is moved or copied, and an album survives moves, renames and the
folder structure. Pictures whose content is no longer in the selection are kept but not shown.
A picture can be in several albums. The order is the manual order (pos, drag and drop in the
album view), then the time added; the view can also sort and group by date, year, event, place
or person. Suggestions ("add the rest of this event / place?") are only ever suggestions.
"""
from __future__ import annotations

import time

from .catalog import get_catalog, public
from .db import tx

# pictures added before 0.12 have no position: they come first (by date added), every picture
# added since then gets the next position, so the order of adding is kept
ORDER = "ORDER BY pos IS NOT NULL, pos, added_at, sha"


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
        shas = [r[0] for r in con.execute(f"SELECT sha FROM st.album_items WHERE album_id=? {ORDER}", (a["id"],))]
        present = [s for s in shas if _file_of(s)]
        cover = a["cover"] if a["cover"] in present else (present[0] if present else None)
        f = _file_of(cover) if cover else None
        out.append({"id": a["id"], "name": a["name"], "n": len(present), "missing": len(shas) - len(present),
                    "created_at": a["created_at"], "cover": cover, "cover_thumb": f.get("thumb") if f else None,
                    "keyslot": a["keyslot"] if "keyslot" in a.keys() else None})
    return out


def set_keyslot(con, aid: int, slot) -> None:
    """Shortcut 1-9 of an album in the album sidebar (freely assignable, each digit once)."""
    slot = int(slot) if slot not in (None, "", 0, "0") else None
    if slot is not None and not 1 <= slot <= 9:
        raise ValueError("keyslot")
    with tx(con):
        if slot is not None:
            con.execute("UPDATE st.albums SET keyslot=NULL WHERE keyslot=?", (slot,))
        con.execute("UPDATE st.albums SET keyslot=? WHERE id=?", (slot, aid))


def skipped_paths(con) -> set[str]:
    """Pictures the user sorted out (column "Aussortieren" of the basket): they do not go into
    albums (safer: an album should only hold what is kept)."""
    return {p for (p,) in con.execute("SELECT path FROM st.review_bin WHERE bin='remove'")}


def kept_paths(con) -> set[str]:
    """Kept / included pictures ("Keep" mark or the keep column of the basket)."""
    k = {p for (p,) in con.execute("SELECT path FROM st.file_flags WHERE flag='keep'")}
    return k | {p for (p,) in con.execute("SELECT path FROM st.review_bin WHERE bin='keep'")}


def proposals(con, limit: int = 8) -> list[dict]:
    """Suggested albums from events, places and named persons that are not an album yet. Only
    suggestions: an album is created when the user confirms one or drops pictures on it."""
    from . import events
    from .library import _persons
    have = {r[0].strip().lower() for r in con.execute("SELECT name FROM st.albums")}
    titles = events.titles(con)
    out: list[dict] = []
    evs = [events.public(dict(r), titles) for r in con.execute("SELECT * FROM events")]
    n_of = {r[0]: r[1] for r in con.execute("SELECT event_id, COUNT(*) FROM event_files GROUP BY event_id")}
    evs = [e for e in evs if n_of.get(e["id"], 0) >= 3]
    evs.sort(key=lambda e: e.get("start") or "", reverse=True)     # newest first (ISO time stamps)
    for e in evs:
        name = e.get("title") or e.get("folder_name") or ""
        if name and name.strip().lower() not in have:
            out.append({"kind": "event", "key": str(e["id"]), "name": name, "n": n_of.get(e["id"], 0), "cover": e.get("cover")})
        if sum(1 for x in out if x["kind"] == "event") >= limit:
            break
    places: dict[str, int] = {}
    for e in evs:
        if e.get("place"):
            places[e["place"]] = places.get(e["place"], 0) + n_of.get(e["id"], 0)
    for pl, n in sorted(places.items(), key=lambda x: -x[1])[:limit]:
        if pl.strip().lower() not in have:
            out.append({"kind": "place", "key": pl, "name": pl, "n": n, "cover": None})
    by_sha, rows = _persons(con)
    cnt: dict[int, int] = {}
    for sha, pids in by_sha.items():
        for pid in pids:
            cnt[pid] = cnt.get(pid, 0) + 1
    for pid, n in sorted(cnt.items(), key=lambda x: -x[1])[:limit]:
        nm = (rows.get(pid) or {}).get("name")
        if nm and nm.strip().lower() not in have and n >= 2:
            out.append({"kind": "person", "key": str(pid), "name": nm, "n": n, "cover": None})
    return out


def proposal_shas(con, kind: str, key: str) -> list[str]:
    if kind == "event":
        return [r[0] for r in con.execute("SELECT sha FROM event_files WHERE event_id=?", (int(key),))]
    if kind == "place":
        return [r[0] for r in con.execute("SELECT DISTINCT ef.sha FROM event_files ef JOIN events e ON e.id = ef.event_id "
                                         "WHERE e.place = ?", (key,))]
    if kind == "person":
        from .library import _persons
        by_sha, _ = _persons(con)
        return [s for s, pids in by_sha.items() if int(key) in pids]
    raise ValueError("kind")


def item_info(con) -> tuple[dict[str, dict], dict[str, list[dict]]]:
    """Per content: its event (id, title, place) and its named persons - for sorting, grouping
    and the filters of review mode."""
    from . import events
    titles = events.titles(con)
    evs = {r["id"]: events.public(dict(r), titles) for r in con.execute("SELECT * FROM events")}
    ev_of = {}
    for r in con.execute("SELECT event_id, sha FROM event_files"):
        e = evs.get(r["event_id"])
        if e:
            ev_of[r["sha"]] = {"id": e["id"], "title": e.get("title") or e.get("folder_name") or "", "place": e.get("place") or "",
                               "scene": e.get("scene") or ""}
    from .library import _persons
    by_sha, rows = _persons(con)
    persons = {sha: [{"id": p, "name": rows[p]["name"]} for p in pids if p in rows and rows[p].get("name")]
               for sha, pids in by_sha.items()}
    return ev_of, persons


def detail(con, aid: int) -> dict | None:
    a = con.execute("SELECT * FROM st.albums WHERE id=?", (aid,)).fetchone()
    if not a:
        return None
    ev_of, persons = item_info(con)
    items = []
    for n, (sha,) in enumerate(con.execute(f"SELECT sha FROM st.album_items WHERE album_id=? {ORDER}", (aid,)).fetchall()):
        f = _file_of(sha)
        if f:
            d = public(f)
            ev = ev_of.get(sha)
            d.update(order=n + 1, event_id=ev["id"] if ev else None, event=ev["title"] if ev else "",
                     place=ev["place"] if ev else "", persons=persons.get(sha, []))
            items.append(d)
    return {"id": a["id"], "name": a["name"], "created_at": a["created_at"], "cover": a["cover"],
            "items": items, "total": len(items), "suggestions": suggestions(con, aid, ev_of)}


def suggestions(con, aid: int, ev_of: dict | None = None) -> list[dict]:
    """Events and places the album already has pictures of, with how many more pictures of
    them exist ("add these too?"). Only a suggestion: nothing is added without a click."""
    if ev_of is None:
        ev_of, _ = item_info(con)
    cat = get_catalog()
    have = {r[0] for r in con.execute("SELECT sha FROM st.album_items WHERE album_id=?", (aid,))}
    ev_members: dict[int, set[str]] = {}
    place_members: dict[str, set[str]] = {}
    titles: dict[int, str] = {}
    for sha, e in ev_of.items():
        if sha not in cat.by_sha:
            continue
        ev_members.setdefault(e["id"], set()).add(sha)
        titles[e["id"]] = e["title"]
        if e["place"]:
            place_members.setdefault(e["place"], set()).add(sha)
    out = []
    for eid, m in ev_members.items():
        if m & have and m - have:
            out.append({"kind": "event", "key": eid, "label": titles.get(eid) or "", "n": len(m - have)})
    for place, m in place_members.items():
        if m & have and m - have:
            out.append({"kind": "place", "key": place, "label": place, "n": len(m - have)})
    out.sort(key=lambda x: (-x["n"], x["kind"], str(x["label"])))
    return out[:12]


def suggestion_ids(con, aid: int, kind: str, key) -> list[int]:
    """File ids (one per content) of a suggestion that are not in the album yet."""
    ev_of, _ = item_info(con)
    cat = get_catalog()
    have = {r[0] for r in con.execute("SELECT sha FROM st.album_items WHERE album_id=?", (aid,))}
    out = []
    for sha, e in ev_of.items():
        if sha in have or sha not in cat.by_sha:
            continue
        if (kind == "event" and str(e["id"]) == str(key)) or (kind == "place" and e["place"] and e["place"] == key):
            f = _file_of(sha)
            if f:
                out.append(f["id"])
    return out


def reorder(con, aid: int, ids: list[int]) -> int:
    """Manual order: the given pictures (file ids, in the new order) get positions 1..n; the
    others follow in their previous order."""
    shas = _shas_of_ids(ids)
    cur = [r[0] for r in con.execute(f"SELECT sha FROM st.album_items WHERE album_id=? {ORDER}", (aid,))]
    order = [x for x in shas if x in cur] + [x for x in cur if x not in shas]
    with tx(con):
        con.executemany("UPDATE st.album_items SET pos=? WHERE album_id=? AND sha=?",
                        [(n + 1, aid, x) for n, x in enumerate(order)])
    return len(order)


def of_file(con, fid: int) -> list[int]:
    cat = get_catalog()
    f = cat.files.get(int(fid))
    if not f:
        return []
    return [r[0] for r in con.execute("SELECT album_id FROM st.album_items WHERE sha=?", (f["sha256"],))]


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
        con.executemany("INSERT OR IGNORE INTO st.album_items(album_id, sha, added_at, pos) VALUES(?,?,?,?)",
                        [(aid, s, now, n) for n, s in enumerate(shas)])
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
        # the copies in the export folder stay; their records go, so that a new album (SQLite may
        # give it the same id) does not inherit them
        con.execute("DELETE FROM st.album_export_items WHERE album_id=?", (aid,))
        con.execute("DELETE FROM st.albums WHERE id=?", (aid,))


def change(con, aid: int, add: list[int], remove: list[int]) -> dict:
    now = time.time()
    a, r = _shas_of_ids(add), _shas_of_ids(remove)
    with tx(con):
        top = con.execute("SELECT MAX(pos) FROM st.album_items WHERE album_id=?", (aid,)).fetchone()[0]
        have = {x[0] for x in con.execute("SELECT sha FROM st.album_items WHERE album_id=?", (aid,))}
        new = [x for x in a if x not in have]
        con.executemany("INSERT OR IGNORE INTO st.album_items(album_id, sha, added_at, pos) VALUES(?,?,?,?)",
                        [(aid, x, now, (top + 1 if top is not None else 0) + n) for n, x in enumerate(new)])
        con.executemany("DELETE FROM st.album_items WHERE album_id=? AND sha=?", [(aid, s) for s in r])
        con.execute("UPDATE st.albums SET cover=(SELECT sha FROM st.album_items WHERE album_id=? ORDER BY added_at LIMIT 1) "
                    "WHERE id=? AND (cover IS NULL OR cover NOT IN (SELECT sha FROM st.album_items WHERE album_id=?))",
                    (aid, aid, aid))
    cat = get_catalog()
    newset = set(new)
    added_ids = [int(i) for i in add if (cat.files.get(int(i)) or {}).get("sha256") in newset]
    return {"added": len(new), "removed": len(r), "added_ids": added_ids}
