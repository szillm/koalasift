# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
""""Quelle entfernen" with "Alle Daten dieser Quelle aus KoalaSift löschen".

Removes everything KoalaSift stored about one source in its own data folder: index entries,
similarity pairs, thumbnails / previews / face crops, faces and their person links, CLIP vectors,
tags, video frames, sensitive results, events, decisions and marks, folder rules, dry-run plans,
action log and journal lines, album / library links (the exported copies themselves stay and are
counted), the WebDAV mirror and credentials - and persons that occurred only in this source.

Content-keyed data (by SHA-256) is removed only for contents that no other source holds: a picture
that also exists in another source keeps its faces, vectors and album membership there.

The files on the source are NEVER touched (it may be offline: everything works from the index).
Only with ``central=True`` files KoalaSift itself put on the server for this source are deleted:
replaced originals in a source's own folder (replaced.py) and pictures moved to a central cleanup
folder (cleanup_loc.py) - each one known from the action log.
"""
from __future__ import annotations

import json
import logging
import os
import time
from pathlib import Path

from .config import settings
from .db import get_con, tx
from .i18n import tr

log = logging.getLogger("koalasift.purge")

# content-keyed data (column sha) whose rows go with contents only this source holds
SHA_TABLES = ("face_scan", "face_old", "ai_scan", "file_tags", "video_frames", "video_scan", "sensitive_scan",
              "repl_search", "event_suggest", "st.event_assign", "st.album_items", "st.date_fixes", "st.sensitive",
              "st.learn_examples", "st.tag_removed")
# path-keyed data: (table name, column)
PATH_TABLES = (("folder_stats", "path"), ("scope", "folder"), ("st.folders", "path"), ("st.file_flags", "path"),
               ("st.review_bin", "path"), ("st.dry_plans", "src"), ("st.access_issues", "path"),
               ("st.flag_backup", "path"), ("st.occ_pending", "path"))


def _chunks(seq, n=500):
    seq = list(seq)
    for i in range(0, len(seq), n):
        yield seq[i:i + n]


def _marks(q) -> str:
    return ",".join("?" * len(q))


def _collect(con, lib) -> dict:
    from . import sources
    w, args = sources.in_sql(lib)
    rows = con.execute(f"SELECT id, sha256, thumb FROM files WHERE {w}", args).fetchall()
    ids = [r[0] for r in rows]
    shas = {r[1] for r in rows if r[1]}
    wo, argo = sources.in_sql(lib)
    other = set()
    for q in _chunks(shas):
        other |= {r[0] for r in con.execute(
            f"SELECT DISTINCT sha256 FROM files WHERE sha256 IN ({_marks(q)}) AND NOT ({wo})", q + argo)}
    only = shas - other
    face_ids = []
    for q in _chunks(only):
        face_ids += [r[0] for r in con.execute(f"SELECT id FROM faces WHERE sha IN ({_marks(q)})", q)]
    persons = set()
    for q in _chunks(face_ids):
        persons |= {r[0] for r in con.execute(f"SELECT DISTINCT person_id FROM st.face_person WHERE face IN ({_marks(q)})", q)}
    fset = set(face_ids)
    persons_only = set()
    for p in persons:                         # persons without a face outside the purged ones
        faces_p = {r[0] for r in con.execute("SELECT face FROM st.face_person WHERE person_id=?", (p,))}
        if faces_p <= fset:
            persons_only.add(p)
    wa, arga = sources.in_sql(lib, "src")
    wd, argd = sources.in_sql(lib, "dst")
    wp, argp = sources.in_sql(lib, "json_extract(extra, '$.path')")
    actions = [r[0] for r in con.execute(
        f"SELECT id FROM st.actions WHERE {wa} OR {wd} OR {wp} OR json_extract(extra, '$.sid') = ? "
        f"OR json_extract(extra, '$.kept.sid') = ?", arga + argd + argp + [lib.sid, lib.sid])]
    copies = 0
    for q in _chunks(only):
        copies += con.execute(f"SELECT COUNT(*) FROM st.library_items WHERE sha IN ({_marks(q)})", q).fetchone()[0]
        copies += con.execute(f"SELECT COUNT(*) FROM st.album_export_items WHERE sha IN ({_marks(q)})", q).fetchone()[0]
    return {"ids": ids, "shas": shas, "only": only, "faces": face_ids, "persons_only": persons_only,
            "actions": actions, "copies": copies}


def _cache_files(only: set, faces: list, con) -> list[Path]:
    out = []
    for sha in only:
        for p in (settings.thumbs_dir / sha[:2] / f"{sha}.webp", settings.previews_dir / sha[:2] / f"{sha}.webp"):
            if p.exists():
                out.append(p)
    for q in _chunks(faces):
        for (t,) in con.execute(f"SELECT thumb FROM faces WHERE id IN ({_marks(q)})", q):
            if t and (settings.thumbs_dir / t).exists():
                out.append(settings.thumbs_dir / t)
    return out


def central_files(con, lib, action_ids: list[int]) -> list[tuple[Path, Path]]:
    """Files KoalaSift put on the server (outside the source) for this source, known from the
    action log: replaced originals in the source's own folder, pictures in a central cleanup
    folder. Returns (file, folder that bounds the clean-up of empty folders)."""
    from . import cleanup_loc, replaced
    from .paths import abs_path, is_in_cleanup
    out = []
    croot = cleanup_loc.central_root(lib, con)
    for q in _chunks(action_ids):
        for r in con.execute(f"SELECT * FROM st.actions WHERE id IN ({_marks(q)}) AND status='done'", q):
            extra = json.loads(r["extra"] or "{}")
            k = extra.get("kept")
            if k and k.get("custom") and not extra.get("kept_deleted"):
                p, _ = replaced.kept_path(k, con)
                if p is not None and p.is_file():
                    out.append((p, Path(k["custom"])))
            if croot is not None and r["kind"] == "move" and r["dst"] and is_in_cleanup(r["dst"]):
                try:
                    p = abs_path(r["dst"])
                except Exception:
                    continue
                if p.is_file() and not p.is_symlink():
                    out.append((p, croot.parent))
                for key in ("companion_dst",):
                    if extra.get(key):
                        cp = abs_path(extra[key])
                        if cp.is_file() and not cp.is_symlink():
                            out.append((cp, croot.parent))
    return out


def _size(paths) -> int:
    n = 0
    for p in paths:
        p = p[0] if isinstance(p, tuple) else p
        try:
            n += p.stat().st_size
        except OSError:
            pass
    return n


def _journal_lines(action_ids: set) -> int:
    n = 0
    if not action_ids or not settings.journal_dir.is_dir():
        return 0
    for f in settings.journal_dir.glob("*.jsonl"):
        with open(f, encoding="utf-8") as fh:
            for line in fh:
                try:
                    if json.loads(line).get("id") in action_ids:
                        n += 1
                except ValueError:
                    continue
    return n


def plan(sid: int) -> dict:
    """Summary shown before the confirmation."""
    from . import selfbackup, sources
    lib = sources.by_id(sid)
    if not lib:
        raise sources.SourceError(tr("sources.not_found"))
    con = get_con()
    c = _collect(con, lib)
    cache = _cache_files(c["only"], c["faces"], con)
    central = central_files(con, lib, c["actions"])
    try:
        backups = selfbackup.listing(manifests=False)
    except Exception:
        backups = []
    ok, _why = sources.check(lib)
    return {"id": sid, "name": lib.name, "online": ok, "files": len(c["ids"]), "contents_only_here": len(c["only"]),
            "faces": len(c["faces"]), "persons_only": len(c["persons_only"]), "actions": len(c["actions"]),
            "journal_lines": _journal_lines(set(c["actions"])), "cache_files": len(cache), "cache_bytes": _size(cache),
            "exported_copies": c["copies"], "central_files": len(central), "central_bytes": _size(central),
            "backups": len(backups)}


def _rewrite_journal(action_ids: set) -> int:
    """Drop the journal lines of the purged actions (atomic rewrite of each month file)."""
    removed = 0
    if not action_ids or not settings.journal_dir.is_dir():
        return 0
    for f in sorted(settings.journal_dir.glob("*.jsonl")):
        keep, drop = [], 0
        with open(f, encoding="utf-8") as fh:
            for line in fh:
                try:
                    if json.loads(line).get("id") in action_ids:
                        drop += 1
                        continue
                except ValueError:
                    pass
                keep.append(line)
        if drop:
            tmp = f.with_suffix(".jsonl.tmp")
            with open(tmp, "w", encoding="utf-8") as fh:
                fh.writelines(keep)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, f)
            removed += drop
    return removed


def run(sid: int, central: bool = False) -> dict:
    """Delete all data of a source from KoalaSift's data folder, then the source itself."""
    from . import sources
    lib = sources.by_id(sid)
    if not lib:
        raise sources.SourceError(tr("sources.not_found"))
    if len(sources.libraries()) == 1:
        raise sources.SourceError(tr("sources.last_source"))
    con = get_con()
    c = _collect(con, lib)
    cache = _cache_files(c["only"], c["faces"], con)
    central_list = central_files(con, lib, c["actions"]) if central else []
    only, ids, faces = list(c["only"]), c["ids"], c["faces"]
    with tx(con):
        for q in _chunks(ids):
            m = _marks(q)
            con.execute(f"DELETE FROM sim_pairs WHERE a IN ({m}) OR b IN ({m})", q + q)
            con.execute(f"DELETE FROM files WHERE id IN ({m})", q)
        for q in _chunks(only):
            m = _marks(q)
            for t in SHA_TABLES:
                con.execute(f"DELETE FROM {t} WHERE sha IN ({m})", q)
            con.execute(f"DELETE FROM cand_sim WHERE a IN ({m}) OR b IN ({m})", q + q)
            con.execute(f"DELETE FROM event_files WHERE sha IN ({m})", q)
            con.execute(f"DELETE FROM st.library_items WHERE sha IN ({m})", q)
            con.execute(f"DELETE FROM st.album_export_items WHERE sha IN ({m})", q)
        for q in _chunks(faces):
            m = _marks(q)
            con.execute(f"DELETE FROM st.face_person WHERE face IN ({m})", q)
            con.execute(f"DELETE FROM faces WHERE id IN ({m})", q)
        for p in c["persons_only"]:
            if not con.execute("SELECT 1 FROM st.face_person WHERE person_id=? LIMIT 1", (p,)).fetchone():
                con.execute("DELETE FROM st.persons WHERE id=?", (p,))
        con.execute("DELETE FROM events WHERE id NOT IN (SELECT DISTINCT event_id FROM event_files)")
        for t, col in PATH_TABLES:
            w, args = sources.in_sql(lib, col)
            con.execute(f"DELETE FROM {t} WHERE {w}", args)
        for q in _chunks(c["actions"]):
            con.execute(f"DELETE FROM st.actions WHERE id IN ({_marks(q)})", q)
        con.execute("DELETE FROM st.batches WHERE id NOT IN (SELECT DISTINCT batch_id FROM st.actions WHERE batch_id IS NOT NULL)")
        con.execute("DELETE FROM st.credentials WHERE key=?", (f"source:{sid}",))
        con.execute("DELETE FROM st.sources WHERE id=?", (sid,))
    journal = _rewrite_journal(set(c["actions"]))
    freed = 0
    for p in cache:
        try:
            freed += p.stat().st_size
            p.unlink()
        except OSError:
            pass
    central_done = 0
    for p, stop in central_list:
        try:
            freed += p.stat().st_size
            p.unlink()
            central_done += 1
            _prune(p.parent, stop)
        except OSError:
            pass
    if lib.kind == "webdav":
        from . import webdav
        webdav.drop_mirror(lib)
    sources.invalidate()
    log.info("source %s purged: %d files, %d contents, %d faces, %d persons, %d actions",
             lib.name, len(ids), len(only), len(faces), len(c["persons_only"]), len(c["actions"]))
    return {"removed": lib.name, "purged": True, "files": len(ids), "contents": len(only), "faces": len(faces),
            "persons": len(c["persons_only"]), "actions": len(c["actions"]), "journal_lines": journal,
            "cache_files": len(cache), "central_files": central_done, "bytes_freed": freed,
            "exported_copies": c["copies"]}


def _prune(d: Path, stop: Path) -> None:
    """Remove folders that became empty, below stop (never stop itself)."""
    stop = Path(os.path.realpath(stop))
    d = Path(os.path.realpath(d))
    while d != stop and stop in d.parents:
        try:
            d.rmdir()
        except OSError:
            return
        d = d.parent
