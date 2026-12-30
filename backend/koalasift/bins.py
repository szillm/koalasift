# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""The shared review basket: two bins, "remove" and "keep".

Click-through mode, suggestions and persons all put their decisions here. They are only
collected (state.db, keyed by path) and
not carried out. The user checks both bins later, moves images between them and then moves
the "remove" bin to the cleanup folder in one batch (dry run, journal and undo as usual).

* an image in either bin counts as reviewed: it does not come up again in the click-through
* the "keep" bin also protects from suggestions, like the "Keep" flag
* "finish" turns the "keep" bin into permanent flags (reviewed + keep) and empties it
* putting a whole person into "remove" sends images that also show a person marked
  "keep" (important) to "keep" instead, with a note; images showing such a person are
  flagged as protected in the listing wherever they are
"""
from __future__ import annotations

import time

from . import actions, faces
from .catalog import get_catalog, public
from .db import get_con, tx
from .i18n import M, render

BINS = ("remove", "keep")


def paths(con=None, bin_: str | None = None) -> dict[str, str]:
    """path -> bin."""
    con = con or get_con()
    q = "SELECT path, bin FROM st.review_bin" + (" WHERE bin=?" if bin_ else "")
    return {r[0]: r[1] for r in con.execute(q, (bin_,) if bin_ else ())}


def persons_by_sha(con) -> dict[str, list[tuple[int, str, str]]]:
    """sha -> [(person id, mark, name)] of the assigned persons in the image."""
    out: dict[str, list[tuple[int, str, str]]] = {}
    for sha, pid, mark, name in con.execute(
            "SELECT f.sha, p.person_id, ps.mark, ps.name FROM faces f JOIN st.face_person p "
            "ON p.face = f.sha || ':' || f.idx AND p.how != 'rejected' JOIN st.persons ps ON ps.id = p.person_id"):
        lst = out.setdefault(sha, [])
        if all(x[0] != pid for x in lst):
            lst.append((pid, mark, name or ""))
    return out


def counts(con=None) -> dict:
    con = con or get_con()
    c = {b: 0 for b in BINS}
    for b, n in con.execute("SELECT bin, COUNT(*) FROM st.review_bin GROUP BY bin"):
        c[b] = n
    return c


def listing(person: int | None = None) -> dict:
    """Both bins with file details, newest decision first. Entries whose file is no longer
    in the scope (moved, deselected folder) are reported as 'hidden' but kept.
    With person: only images of that person (for the person page)."""
    con = get_con()
    by_path = {f["path"]: f for f in get_catalog().files.values()}
    shas = faces.person_shas(con, person) if person else None
    pers = persons_by_sha(con)
    kept = actions.kept_paths(con)
    out = {b: [] for b in BINS}
    hidden = {b: 0 for b in BINS}
    for path, b, at, source, note in con.execute(
            "SELECT path, bin, at, source, note FROM st.review_bin ORDER BY at DESC"):
        f = by_path.get(path)
        if f is None:
            if shas is None:
                hidden[b] += 1
            continue
        if shas is not None and f["sha256"] not in shas:
            continue
        important = [n or "?" for _pid, m, n in pers.get(f["sha256"], []) if m == "keep"]
        out[b].append({**public(f), "bin": b, "decided_at": at, "source": source, "note": render(note),
                       "protected": bool(important) or path in kept, "kept": path in kept, "important": important})
    return {"remove": out["remove"], "keep": out["keep"], "hidden": hidden,
            "counts": {b: len(out[b]) for b in BINS}}


def put(ids: list[int], bin_: str | None, source: str | None = None, note: str | None = None) -> int:
    """Put files into a bin (moves them if already in the other one); bin None takes them
    out of the collection again (they count as not reviewed)."""
    if bin_ is not None and bin_ not in BINS:
        raise ValueError("bin")
    files = [f for i in ids if (f := get_catalog().files.get(i))]
    con = get_con()
    now = time.time()
    with tx(con):
        for f in files:
            if bin_ is None:
                con.execute("DELETE FROM st.review_bin WHERE path=?", (f["path"],))
            else:
                con.execute("INSERT INTO st.review_bin(path, sha256, bin, at, source, note) VALUES(?,?,?,?,?,?) "
                            "ON CONFLICT(path) DO UPDATE SET bin=excluded.bin, at=excluded.at, "
                            "source=COALESCE(excluded.source, source), note=excluded.note",
                            (f["path"], f["sha256"] or "", bin_, now, source, note))
    return len(files)


def put_person(pid: int, bin_: str, preview: bool = False) -> dict:
    """Put all images of a person (in the current scope) into a bin. For "remove", images
    that also show a person marked "keep" go to "keep" with a note instead."""
    if bin_ not in BINS:
        raise ValueError("bin")
    con = get_con()
    shas = faces.person_shas(con, pid)
    pers = persons_by_sha(con)
    files = [f for f in get_catalog().files.values() if f["sha256"] in shas]
    kept = actions.kept_paths(con)
    to = {"remove": [], "keep": []}
    notes: dict[int, str] = {}
    for f in files:
        imp = [n or M("bins.unnamed") for p, m, n in pers.get(f["sha256"], []) if m == "keep" and p != pid]
        if bin_ == "remove" and f["path"] in kept:
            to["keep"].append(f["id"])
            notes[f["id"]] = M("bins.note_kept")
        elif bin_ == "remove" and imp:
            to["keep"].append(f["id"])
            notes[f["id"]] = M("bins.note_important", names=", ".join(imp))
        else:
            to[bin_].append(f["id"])
    if not preview:
        put(to["remove"], "remove", "person") if to["remove"] else None
        plain = [i for i in to["keep"] if i not in notes]
        if plain:
            put(plain, "keep", "person")
        for i, n in notes.items():
            put([i], "keep", "person", n)
    return {"remove": len(to["remove"]), "keep": len(to["keep"]), "protected": len(notes), "preview": preview}


def apply(ids: list[int], dry_run: bool) -> dict:
    """Move the given files of the 'remove' bin to the cleanup folder (one batch)."""
    con = get_con()
    in_remove = paths(con, "remove")
    cat = get_catalog()
    ids = [i for i in ids if (f := cat.files.get(i)) and f["path"] in in_remove]
    if not ids:
        return {"dry_run": dry_run, "plan": [], "done": [], "errors": [], "nothing": True}
    origin = {r[0]: r[1] for r in con.execute("SELECT path, source FROM st.review_bin WHERE bin='remove'")}
    sources = {i: origin.get(cat.files[i]["path"]) or "review" for i in ids}
    r = actions.remove_files(ids, M("bins.reason_removed"), M("bins.batch_removed", n=len(ids)), dry_run,
                             source=sources)
    if not r.get("dry_run"):
        with tx(con):
            for p in r["done"]:
                con.execute("DELETE FROM st.review_bin WHERE path=?", (p["src"],))
    return r


def finish_keep(ids: list[int] | None = None) -> int:
    """Turn (selected) 'keep' entries into permanent flags and take them out of the bin."""
    con = get_con()
    keep = paths(con, "keep")
    cat = get_catalog()
    by_path = {f["path"]: f for f in cat.files.values()}
    sel = [p for p in keep if ids is None or (by_path.get(p) and by_path[p]["id"] in ids)]
    now = time.time()
    with tx(con):
        for p in sel:
            sha = by_path[p]["sha256"] if p in by_path else ""
            for flag in ("reviewed", "keep"):
                con.execute("INSERT OR REPLACE INTO st.file_flags(path, sha256, flag, at) VALUES(?,?,?,?)",
                            (p, sha or "", flag, now))
            con.execute("DELETE FROM st.review_bin WHERE path=?", (p,))
    return len(sel)
