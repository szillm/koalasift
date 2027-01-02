#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Update 0.16 -> 0.17 on a real 0.16 data folder (index.db + state.db written by the 0.16 code).

  phase 1, with the 0.16 backend:  PYTHONPATH=<0.16 backend> python3 tests/migrate_016.py seed <dir>
  phase 2, with the 0.17 backend:  PYTHONPATH=<0.17 backend> python3 tests/migrate_016.py check <dir>

Checks: every source keeps mode, role, write access and path; the cleanup folder and the replaced
originals stay on the source (nothing configured); settings stay as they were; every analysis that
left results stays on, nothing is queued again for what exists; decisions, albums, persons and
the action log are untouched; the migration runs once.
"""
import os
import sys
import time

phase, data = sys.argv[1], sys.argv[2]
os.environ["KS_DATA_DIR"] = data
os.environ.setdefault("KS_SECRET_KEY", "test-secret-" + "x" * 20)

results = []


def check(name, cond, detail=""):
    results.append((name, bool(cond)))
    print(("PASS " if cond else "FAIL ") + name + (f"  ({detail})" if detail and not cond else ""), flush=True)


SOURCES = [  # prefix, name, kind, path, role, writable, mode
    (":archiv", "Archiv", "folder", "/media/archiv", "backup", 0, "preserve"),
    (":handy", "Handy", "folder", "/media/handy", "original", 1, "cleanup"),
]
PREFS = {"dry_run": False, "similar_threshold": 7, "search_auto_embed": True, "work_mode": "preserve"}


def seed():
    from koalasift import classify, db
    db.init_db()
    con = db.get_con()
    now = time.time()
    db.set_prefs(PREFS, con)
    with db.tx(con):
        for p in SOURCES:
            con.execute("INSERT INTO st.sources(prefix,name,kind,path,nc_user,role,writable,uid,fsid,created_at,mode) "
                        "VALUES(?,?,?,?,NULL,?,?,'','',?,?)", (p[0], p[1], p[2], p[3], p[4], p[5], now, p[6]))
        for i in range(4):
            pre = SOURCES[i % 2][0]
            con.execute("INSERT INTO files(path, folder, name, ext, size, mtime, status, scanned_at, sha256, integrity, thumb) "
                        "VALUES(?,?,?,?,?,?,'present',?,?,'ok',?)",
                        (f"{pre}/DCIM/p{i}.jpg", f"{pre}/DCIM", f"p{i}.jpg", ".jpg", 1000 + i, now, now, f"{i:064x}",
                         f"00/{i:064x}.webp"))
            con.execute("INSERT OR REPLACE INTO scope(folder, included, role) VALUES(?,1,'original')", (f"{pre}/DCIM",))
        for i in range(2):                                   # content search ran for two pictures
            con.execute("INSERT INTO ai_scan(sha, ver, at, emb) VALUES(?,?,?,?)", (f"{i:064x}", classify.AI_VER, now, b"\0" * 8))
        con.execute("INSERT INTO face_scan(sha, n, ver, at) VALUES(?,0,1,?)", (f"{0:064x}", now))
        con.execute("INSERT INTO st.file_flags(path, sha256, flag, at) VALUES(':handy/DCIM/p1.jpg', ?, 'keep', ?)", (f"{1:064x}", now))
        con.execute("INSERT INTO st.albums(name, created_at) VALUES('Urlaub', ?)", (now,))
        con.execute("INSERT INTO st.album_items(album_id, sha, added_at) VALUES(1, ?, ?)", (f"{2:064x}", now))
        con.execute("INSERT INTO st.persons(name, created_at) VALUES('Oma', ?)", (now,))
        con.execute("INSERT INTO st.batches(ts, label, kind) VALUES(?, 'old', 'remove')", (now,))
        con.execute("INSERT INTO st.actions(batch_id, ts, kind, src, dst, reason, extra, status) "
                    "VALUES(1, ?, 'move', ':handy/DCIM/p3.jpg', ':handy/_KoalaSift-Cleanup/2026-12-01/DCIM/p3.jpg', 'x', '{}', 'done')", (now,))
    print("seeded")


def counts(con):
    return {t: con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
            for t in ("files", "ai_scan", "face_scan", "st.file_flags", "st.albums", "st.album_items", "st.persons", "st.actions", "st.sources")}


def check_phase():
    from koalasift import analysis, classify, cleanup_loc, db, replaced, sources
    db.init_db()
    con = db.get_con()
    before = {"files": 4, "ai_scan": 2, "face_scan": 1, "st.file_flags": 1, "st.albums": 1, "st.album_items": 1,
              "st.persons": 1, "st.actions": 1, "st.sources": 2}
    got = analysis.migrate(con)
    check("analysis switches set once", got is not None and analysis.migrate(con) is None)
    check("what ran stays on: content search (+ junk), faces", got["clip"] and got["junk"] and got["faces"], got)
    check("cheap scan parts on", all(got[i] for i in ("exact", "similar", "broken", "failed", "dates")), got)
    check("never-run model analyses stay off (OCR, sensitive, video)", not got["ocr"] and not got["sensitive"] and not got["video"], got)
    prefs = db.get_prefs(con)
    check("no per-source differences invented", prefs.get("analysis_by_source") in ({}, None), prefs.get("analysis_by_source"))
    check("settings kept", all(prefs.get(k) == v for k, v in PREFS.items()), {k: prefs.get(k) for k in PREFS})
    rows = {r["prefix"]: dict(r) for r in con.execute("SELECT * FROM st.sources")}
    check("every source keeps name, kind, path, role, write access and mode",
          all(rows[p[0]]["name"] == p[1] and rows[p[0]]["kind"] == p[2] and rows[p[0]]["path"] == p[3]
              and rows[p[0]]["role"] == p[4] and rows[p[0]]["writable"] == p[5] and rows[p[0]]["mode"] == p[6] for p in SOURCES), rows)
    check("new location columns empty: cleanup folder and replaced originals stay on the source",
          all(r["cleanup_dir"] is None and r["replaced_dir"] is None for r in rows.values()))
    sources.invalidate()
    libs = [sources.by_id(r["id"]) for r in rows.values()]
    check("cleanup folder: on the source (default unchanged)", all(cleanup_loc.effective_dir(lib, con) == "" for lib in libs)
          and prefs.get("cleanup_dir", "") == "" and int(prefs.get("cleanup_keep_days") or 0) == 0)
    check("replaced originals: .koalasift/replaced on the source", all(str(replaced.store_root(lib, con)) == f"{lib.root}/.koalasift/replaced" for lib in libs))
    check("decisions, albums, persons, action log and analysis results unchanged", counts(con) == before, counts(con))
    todo = {sha for _thumb, sha in classify.todo(con, analysis.Filter("clip", con))}
    done = {f"{i:064x}" for i in range(2)}
    check("content search: only the two pictures without vectors are to do", todo == {f"{i:064x}" for i in (2, 3)}, todo)
    check("nothing queued again for the content search where it exists", not (todo & done), todo)
    m = replaced.migrate(con)
    check("no data/replaced, nothing to move", m["moved"] == 0 and m["left"] == 0 and not os.path.exists(os.path.join(data, "replaced")))
    failed = [r for r in results if not r[1]]
    print(f"\n{len(results) - len(failed)}/{len(results)} checks passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    seed() if phase == "seed" else check_phase()
