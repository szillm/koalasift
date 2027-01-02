# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""SQLite access.

Two database files:
  * index/index.db  - derived data (scan results, hashes, jobs). Can be rebuilt.
  * state/state.db  - user decisions (folder selection, roles, flags, action log).
                      Must be kept / backed up.
Every connection opens index.db and attaches state.db as schema ``st``.
"""
from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from typing import Any, Iterator

from .config import DEFAULT_PREFS, settings

INDEX_SCHEMA = """
CREATE TABLE IF NOT EXISTS files (
    id INTEGER PRIMARY KEY,
    path TEXT NOT NULL UNIQUE,          -- relative to library root
    folder TEXT NOT NULL,               -- dirname(path)
    name TEXT NOT NULL,
    ext TEXT NOT NULL,
    size INTEGER NOT NULL,
    mtime REAL NOT NULL,
    status TEXT NOT NULL DEFAULT 'present',   -- present | missing | moved
    scanned_at REAL,
    sha256 TEXT,
    format TEXT,
    width INTEGER, height INTEGER,
    phash INTEGER, dhash INTEGER,       -- 64 bit, signed storage
    rh25 INTEGER, rh50 INTEGER, rh75 INTEGER,  -- dHash of top 25/50/75 % (file orientation)
    make TEXT, model TEXT, taken_at TEXT, software TEXT,
    has_gps INTEGER, orientation INTEGER,
    integrity TEXT,                     -- ok | truncated | decode_error | corrupt_data | gray_area | zero_padded
    severity TEXT,                      -- certain | suspect | NULL (ok)
    analysis_ver INTEGER,               -- version of the integrity checks (integrity.ANALYSIS_VER)
    integrity_detail TEXT,
    gray_fraction REAL, intact_fraction REAL,
    sharpness REAL, jpeg_quality INTEGER, bpp REAL,
    companion TEXT,                     -- live photo partner file name (same folder)
    thumb TEXT,
    sim_at REAL,                        -- similarity pairs computed
    error TEXT
);
CREATE INDEX IF NOT EXISTS files_folder ON files(folder);
CREATE INDEX IF NOT EXISTS files_sha ON files(sha256);
CREATE INDEX IF NOT EXISTS files_integrity ON files(integrity);
CREATE INDEX IF NOT EXISTS files_taken ON files(taken_at);

CREATE TABLE IF NOT EXISTS sim_pairs (
    a INTEGER NOT NULL, b INTEGER NOT NULL,
    pdist INTEGER NOT NULL, ddist INTEGER NOT NULL,
    PRIMARY KEY (a, b)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS sim_pairs_b ON sim_pairs(b);

-- visual similarity of a broken image's intact part with a replacement candidate
CREATE TABLE IF NOT EXISTS cand_sim (
    a TEXT NOT NULL, b TEXT NOT NULL,   -- sha256 of broken file / candidate
    k TEXT NOT NULL,                    -- region key (intact fraction + orientation)
    sim REAL,                           -- 0..1, NULL = not verifiable
    how TEXT,                           -- image | bytes
    PRIMARY KEY (a, b, k)
) WITHOUT ROWID;

-- broken images already searched visually for a replacement (sha256 + region key)
CREATE TABLE IF NOT EXISTS repl_search (
    sha TEXT NOT NULL, k TEXT NOT NULL, at REAL,
    PRIMARY KEY (sha, k)
) WITHOUT ROWID;

-- faces (module D); keyed by file content so copies share them
CREATE TABLE IF NOT EXISTS faces (
    id INTEGER PRIMARY KEY,
    sha TEXT NOT NULL, idx INTEGER NOT NULL,
    x REAL, y REAL, w REAL, h REAL,     -- normalised box, display orientation
    score REAL,
    emb BLOB,                           -- 512 x float16 ArcFace embedding
    thumb TEXT,
    UNIQUE (sha, idx)
);
CREATE TABLE IF NOT EXISTS face_scan (
    sha TEXT PRIMARY KEY, n INTEGER, ver INTEGER, at REAL, error TEXT
) WITHOUT ROWID;
-- boxes of the previous face model after a switch, until the file was processed again
CREATE TABLE IF NOT EXISTS face_old (
    sha TEXT NOT NULL, idx INTEGER NOT NULL, x REAL, y REAL, w REAL, h REAL,
    PRIMARY KEY (sha, idx)
) WITHOUT ROWID;

-- CLIP classification (module C), keyed by file content
CREATE TABLE IF NOT EXISTS ai_scan (
    sha TEXT PRIMARY KEY, ver INTEGER, at REAL,
    emb BLOB,                           -- 512 x float16 CLIP image embedding
    luma REAL, dark REAL, bright REAL,  -- brightness statistics of the thumbnail
    error TEXT
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS ai_text (prompt TEXT PRIMARY KEY, emb BLOB) WITHOUT ROWID;
-- automatic tags from a word list (tags.py), best few per picture
CREATE TABLE IF NOT EXISTS file_tags (
    sha TEXT NOT NULL, tag TEXT NOT NULL, score REAL, ver INTEGER,
    PRIMARY KEY (sha, tag)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS file_tags_tag ON file_tags(tag);
-- video search (videoframes.py): CLIP vectors of single frames every few seconds
CREATE TABLE IF NOT EXISTS video_frames (
    sha TEXT NOT NULL, t REAL NOT NULL, emb BLOB,
    PRIMARY KEY (sha, t)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS video_scan (
    sha TEXT PRIMARY KEY, ver INTEGER, at REAL, frames INTEGER, error TEXT
) WITHOUT ROWID;
-- sensitive pictures (sensitive.py): only hit counts of the text check, never the text
CREATE TABLE IF NOT EXISTS sensitive_scan (
    sha TEXT PRIMARY KEY, ver INTEGER, at REAL,
    hits TEXT,                          -- JSON {"hits": {category: n}, "strong": {category: n}}
    error TEXT
) WITHOUT ROWID;

-- events (module "Organize"): computed from the index, rebuilt by the job "events"
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY,
    start_at TEXT NOT NULL, end_at TEXT NOT NULL,  -- capture time of the first / last member
    n INTEGER NOT NULL,                      -- members (one per content)
    cover TEXT,                              -- sha256 of the cover picture
    lat REAL, lon REAL,                      -- GPS centroid of the members with a position
    place TEXT, country TEXT,                -- offline reverse geocoding (GeoNames), may be NULL
    scene TEXT,                              -- CLIP scene key (beach, wedding, ...), may be NULL
    persons TEXT,                            -- JSON [[person id, number of members], ...]
    name_id INTEGER,                         -- st.event_names row whose title applies
    built_at REAL
);
CREATE TABLE IF NOT EXISTS event_files (
    event_id INTEGER NOT NULL,
    sha TEXT NOT NULL,
    how TEXT NOT NULL,                       -- date | confirmed (undated picture added by the user)
    PRIMARY KEY (event_id, sha)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS event_files_sha ON event_files(sha);
CREATE TABLE IF NOT EXISTS event_suggest (   -- undated pictures that probably belong to an event
    sha TEXT NOT NULL,
    event_id INTEGER NOT NULL,
    conf REAL NOT NULL,                      -- 0..1
    why TEXT,                                -- JSON list of reasons [key, params]
    PRIMARY KEY (sha, event_id)
) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS folder_stats (
    path TEXT PRIMARY KEY,
    parent TEXT,
    name TEXT,
    depth INTEGER,
    n_direct INTEGER, bytes_direct INTEGER,
    n_total INTEGER, bytes_total INTEGER,
    n_subdirs INTEGER,
    listed_at REAL
);
CREATE INDEX IF NOT EXISTS folder_stats_parent ON folder_stats(parent);

CREATE TABLE IF NOT EXISTS scope (
    folder TEXT PRIMARY KEY,
    included INTEGER NOT NULL,
    role TEXT
) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS heartbeat (        -- container numbers of the worker for the statistics
    name TEXT PRIMARY KEY, at REAL, data TEXT
);

CREATE TABLE IF NOT EXISTS jobs (
    id INTEGER PRIMARY KEY,
    kind TEXT NOT NULL,                 -- list | scan
    status TEXT NOT NULL,               -- queued | running | paused | interrupted | cancelled | done | error
    phase TEXT,
    params TEXT,
    total INTEGER DEFAULT 0, done INTEGER DEFAULT 0, errors INTEGER DEFAULT 0,
    bytes_total INTEGER DEFAULT 0, bytes_done INTEGER DEFAULT 0,
    rate REAL DEFAULT 0,
    message TEXT,
    created_at REAL, started_at REAL, updated_at REAL, finished_at REAL,
    control TEXT                        -- requested by UI: pause | resume | cancel
);
"""

STATE_SCHEMA = """
CREATE TABLE IF NOT EXISTS st.folders (
    path TEXT PRIMARY KEY,
    mode TEXT,                          -- include | exclude | NULL (inherit)
    role TEXT                           -- original | backup | NULL (inherit)
);
CREATE TABLE IF NOT EXISTS st.prefs (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS st.file_flags (
    path TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    flag TEXT NOT NULL,                 -- broken_ok | reviewed | keep (never suggest as worthless)
    at REAL NOT NULL,
    PRIMARY KEY (path, flag)
);
CREATE TABLE IF NOT EXISTS st.dry_plans (     -- moves a dry run would do (page "Cleanup")
    src TEXT PRIMARY KEY,
    ts REAL NOT NULL,
    dst TEXT,
    kind TEXT NOT NULL,                 -- move | replace
    source TEXT,
    reason TEXT,
    file_id INTEGER,
    copy_from TEXT,
    size INTEGER
);
CREATE TABLE IF NOT EXISTS st.notices (       -- every UI note (toast), for the log
    id INTEGER PRIMARY KEY,
    ts REAL NOT NULL,
    kind TEXT NOT NULL,
    text TEXT NOT NULL,
    sub TEXT,
    grp TEXT,
    count INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS st.flag_backup (   -- flags removed by a review reset (for undo)
    action_id INTEGER NOT NULL,
    path TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    flag TEXT NOT NULL,
    at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS st.flag_backup_action ON flag_backup(action_id);
CREATE TABLE IF NOT EXISTS st.batches (
    id INTEGER PRIMARY KEY,
    ts REAL NOT NULL,
    label TEXT,
    kind TEXT
);
CREATE TABLE IF NOT EXISTS st.actions (
    id INTEGER PRIMARY KEY,
    batch_id INTEGER,
    ts REAL NOT NULL,
    kind TEXT NOT NULL,                 -- move | replace | undo | purge
    src TEXT, dst TEXT,
    reason TEXT,
    extra TEXT,
    status TEXT NOT NULL,               -- planned | done | failed | undone
    undo_of INTEGER,
    error TEXT
);
CREATE INDEX IF NOT EXISTS st.actions_batch ON actions(batch_id);
CREATE TABLE IF NOT EXISTS st.persons (
    id INTEGER PRIMARY KEY,
    name TEXT,
    mark TEXT NOT NULL DEFAULT 'neutral',   -- keep | unimportant | neutral
    cover TEXT,                             -- face key (sha:idx) shown as picture
    created_at REAL
);
CREATE TABLE IF NOT EXISTS st.face_person (
    face TEXT PRIMARY KEY,                  -- sha:idx
    person_id INTEGER,
    how TEXT NOT NULL,                      -- auto | manual | rejected
    at REAL
);
CREATE INDEX IF NOT EXISTS st.face_person_pid ON face_person(person_id);
CREATE TABLE IF NOT EXISTS st.review_bin (
    path TEXT PRIMARY KEY,                  -- click-through decision, collected (not carried out)
    sha256 TEXT NOT NULL,
    bin TEXT NOT NULL,                      -- remove | keep
    at REAL NOT NULL,
    source TEXT,                            -- review | suggestion | person
    note TEXT                               -- e.g. why it was put into "keep" automatically
);
CREATE TABLE IF NOT EXISTS st.sources (        -- image sources (libraries), see sources.py
    id INTEGER PRIMARY KEY,
    prefix TEXT NOT NULL UNIQUE,            -- start of every stored path of this source
    name TEXT NOT NULL,
    kind TEXT NOT NULL,                     -- nextcloud | folder
    path TEXT NOT NULL,                     -- chosen folder in the container (Nextcloud: data folder)
    nc_user TEXT,
    role TEXT NOT NULL DEFAULT 'original',  -- default role of its folders
    writable INTEGER NOT NULL DEFAULT 1,
    uid TEXT,                               -- content of .koalasift-id (recognition), or ''
    fsid TEXT,                              -- file system id of the drive (recognition fallback)
    created_at REAL NOT NULL,
    mode TEXT NOT NULL DEFAULT 'cleanup'    -- cleanup | preserve (archive: nothing is moved or removed)
);
CREATE TABLE IF NOT EXISTS st.access_issues (  -- folders/files with missing rights, see access.py
    path TEXT NOT NULL,                     -- folder (kind dir/files) or the unreadable entry
    origin TEXT NOT NULL,                   -- list | scan (job that found it)
    kind TEXT NOT NULL,                     -- dir: the folder itself | files: image files in it
    skipped INTEGER NOT NULL,               -- 1: KoalaSift could not read it (left out)
    n INTEGER NOT NULL DEFAULT 0,           -- images below the folder / affected files
    uid INTEGER, gid INTEGER, mode INTEGER,
    reason TEXT NOT NULL,
    found_at REAL NOT NULL,
    PRIMARY KEY (path, origin)
);
CREATE TABLE IF NOT EXISTS st.event_names (    -- titles given by the user, kept across rebuilds
    id INTEGER PRIMARY KEY,
    title TEXT NOT NULL,
    shas TEXT NOT NULL,                     -- JSON list: members when last matched (recognition)
    at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS st.event_assign (   -- decisions on suggested additions of undated pictures
    sha TEXT NOT NULL,
    anchors TEXT NOT NULL,                  -- JSON list of member hashes of the event (recognition)
    decision TEXT NOT NULL,                 -- confirmed | rejected
    at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS st.event_assign_sha ON event_assign(sha);
CREATE TABLE IF NOT EXISTS st.albums (         -- virtual albums: nothing is moved
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    cover TEXT,                             -- sha256
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS st.album_items (
    album_id INTEGER NOT NULL,
    sha TEXT NOT NULL,                      -- by content: survives moves and renames
    added_at REAL NOT NULL,
    PRIMARY KEY (album_id, sha)
);
CREATE TABLE IF NOT EXISTS st.album_export_items (  -- every copy written by the album export, see album_export.py
    id INTEGER PRIMARY KEY,
    album_id INTEGER NOT NULL,
    sha TEXT NOT NULL,                      -- content of the picture
    src_path TEXT NOT NULL,                 -- file it was copied from (index path)
    root TEXT NOT NULL,                     -- export target folder at the time of the copy
    rel TEXT NOT NULL,                      -- path of the copy below root (album folder / ... / name)
    copy_sha TEXT NOT NULL,
    size INTEGER, mtime REAL,
    state TEXT NOT NULL DEFAULT 'ok',       -- ok | deleted (by the user) | modified (by the user)
    copied_at REAL
);
CREATE INDEX IF NOT EXISTS st.album_export_items_album ON album_export_items(album_id, sha);
CREATE TABLE IF NOT EXISTS st.libraries (       -- curated library targets (one for now), see library.py
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    path TEXT NOT NULL UNIQUE,              -- folder inside the container (below KS_ALLOWED_ROOTS)
    template TEXT NOT NULL,                 -- folder structure, e.g. {year}/{date} {event}
    created_at REAL,
    synced_at REAL
);
CREATE TABLE IF NOT EXISTS st.library_items (   -- every copy written into a library
    id INTEGER PRIMARY KEY,
    library_id INTEGER NOT NULL,
    sha TEXT NOT NULL,                      -- content of the original (companions: <sha>:<ext>)
    src_path TEXT NOT NULL,                 -- original it was copied from (index path)
    rel TEXT NOT NULL,                      -- path of the copy inside the library
    copy_sha TEXT NOT NULL,                 -- checksum of the copy when written
    size INTEGER, mtime REAL,
    state TEXT NOT NULL DEFAULT 'ok',       -- ok | deleted (by the user) | modified (by the user)
    kind TEXT NOT NULL DEFAULT 'main',      -- main | companion (live photo video, .xmp, .aae)
    copied_at REAL,
    UNIQUE (library_id, sha)
);
CREATE INDEX IF NOT EXISTS st.library_items_src ON library_items(library_id, src_path);
CREATE TABLE IF NOT EXISTS st.credentials (     -- logins (WebDAV, backup service): password encrypted, see secretbox.py
    key TEXT PRIMARY KEY,                   -- "backup" | "source:<id>" | "target:<name>"
    user TEXT,
    blob TEXT,
    at REAL
);
CREATE TABLE IF NOT EXISTS st.date_fixes (     -- corrected capture dates, see dates.py
    sha TEXT PRIMARY KEY,                   -- content hash (survives moves)
    path TEXT,
    old TEXT,                               -- date read from the file (first correction)
    new TEXT NOT NULL,
    how TEXT,                               -- name | shift | set
    at REAL,
    action_id INTEGER                       -- "redate" action if the original's mtime was set
);
CREATE TABLE IF NOT EXISTS st.sensitive (       -- decisions on sensitive pictures, by content (sensitive.py)
    sha TEXT PRIMARY KEY,
    state TEXT NOT NULL,                    -- sensitive | not
    cat TEXT,
    at REAL
);
CREATE TABLE IF NOT EXISTS st.stats_history (   -- one snapshot of the statistics per day, see stats.py
    day TEXT PRIMARY KEY,
    data TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS st.occ_pending (
    path TEXT PRIMARY KEY,
    added_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS st.learn_examples (   -- the user's decisions as examples for the learning detection (learn.py)
    sha TEXT NOT NULL,
    category TEXT NOT NULL,                 -- meme | screenshot | document | failed | sensitive
    label INTEGER NOT NULL,                 -- 1 = is this category, 0 = is not
    source TEXT,                            -- decision | skip
    at REAL,
    PRIMARY KEY (sha, category)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS st.learn_models (     -- one small model per category, trained by the worker
    category TEXT PRIMARY KEY,
    model BLOB, dim INTEGER, examples INTEGER, positive INTEGER,
    accuracy REAL,                          -- balanced accuracy on held-out examples
    active INTEGER, trained_at REAL
);
CREATE TABLE IF NOT EXISTS st.tag_removed (      -- automatic tags the user removed (tags.py)
    sha TEXT NOT NULL, tag TEXT NOT NULL, at REAL,
    PRIMARY KEY (sha, tag)
) WITHOUT ROWID;
"""

# columns added after the first release: (schema, table, column, type)
MIGRATIONS = [
    ("main", "files", "severity", "TEXT"),
    ("main", "files", "analysis_ver", "INTEGER"),
    ("main", "cand_sim", "how", "TEXT"),
    ("st", "review_bin", "source", "TEXT"),
    ("st", "review_bin", "note", "TEXT"),
    ("main", "files", "media", "TEXT NOT NULL DEFAULT 'image'"),   # image | video
    ("main", "files", "duration", "REAL"),                          # videos: seconds
    ("main", "files", "fps", "REAL"),
    ("main", "files", "codec", "TEXT"),
    ("main", "files", "vhash", "TEXT"),       # videos: pHash of 5 frames (hex, comma separated)
    ("main", "files", "vhash_ver", "INTEGER"),  # version of vhash (video.VHASH_VER); older ones are redone
    ("main", "files", "lat", "REAL"),         # GPS position (decimal degrees), NULL = none / not read yet
    ("main", "files", "lon", "REAL"),
    ("main", "faces", "backend", "TEXT"),     # face model: opencv | insightface (NULL = insightface)
    ("main", "face_scan", "backend", "TEXT"),
    ("st", "sources", "mode", "TEXT NOT NULL DEFAULT 'cleanup'"),
    ("st", "persons", "main", "INTEGER NOT NULL DEFAULT 0"),   # main person: folder for pictures with several persons
    ("st", "album_items", "pos", "REAL"),     # manual order in the album (NULL = by time added)
    ("st", "sources", "mode_own", "INTEGER"),
    ("st", "sources", "replaced_dir", "TEXT"),          # own folder for replaced originals (replaced.py)
    ("st", "sources", "cleanup_dir", "TEXT"),           # cleanup folder: NULL = default, '' = on the source, path (cleanup_loc.py)
    ("st", "albums", "naming", "TEXT"),          # file names of the album export (naming.py, JSON)
    ("st", "albums", "naming_used", "TEXT"),     # naming of the copies written last (a change is shown)
    ("st", "albums", "export_opts", "TEXT"),     # export options (exportopts.py, JSON)
    ("st", "albums", "export_opts_used", "TEXT"),  # options of the copies written last
    ("st", "albums", "export_dir", "TEXT"),      # folder chosen with "export into a new folder"
    ("st", "albums", "keyslot", "INTEGER"),      # shortcut 1-9 in the album sidebar (NULL = none)
    ("st", "album_export_items", "kind", "TEXT NOT NULL DEFAULT 'main'"),   # main | companion
    ("main", "files", "added_at", "REAL"),
    ("main", "files", "q_luma", "REAL"),        # failed shots (failed.py): mean brightness 0-255, -1 = not readable
    ("main", "files", "q_dark", "REAL"),        # ... share of almost black pixels
    ("main", "files", "q_bright", "REAL"),      # ... share of almost white pixels
    ("main", "files", "q_contrast", "REAL"),    # ... standard deviation of the brightness
    ("main", "files", "q_edge", "REAL"),        # ... one border band darker than the middle (finger, pocket)       # first found by a scan (inbox "new since last time"); NULL = before 0.14
    ("st", "libraries", "export_opts", "TEXT"),  # export options of the library copies (exportopts.py)
    ("st", "libraries", "naming", "TEXT"),       # file names of the curated library (naming.py, JSON)  # 1 = own mode (kept when the work mode is switched), 0 = follows, NULL = before 0.12
]


def _migrate(con: sqlite3.Connection) -> None:
    for schema, table, col, typ in MIGRATIONS:
        have = {r[1] for r in con.execute(f"PRAGMA {schema}.table_info({table})")}
        if col not in have:
            con.execute(f"ALTER TABLE {schema}.{table} ADD COLUMN {col} {typ}")


_init_lock = threading.Lock()
_initialized = False


def _open() -> sqlite3.Connection:
    settings.index_dir.mkdir(parents=True, exist_ok=True)
    settings.state_dir.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(
        settings.index_dir / "index.db", timeout=60, isolation_level=None, check_same_thread=False
    )
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA busy_timeout=60000")
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA synchronous=NORMAL")
    con.execute("ATTACH DATABASE ? AS st", (str(settings.state_dir / "state.db"),))
    con.execute("PRAGMA st.journal_mode=WAL")
    con.execute("PRAGMA st.synchronous=FULL")
    return con


def init_db() -> None:
    global _initialized
    with _init_lock:
        if _initialized:
            return
        con = _open()
        con.executescript(INDEX_SCHEMA)
        con.executescript(STATE_SCHEMA)
        _migrate(con)
        con.close()
        _initialized = True


_local = threading.local()


def get_con() -> sqlite3.Connection:
    """Thread-local connection (FastAPI runs sync endpoints in a thread pool)."""
    init_db()
    con = getattr(_local, "con", None)
    if con is None:
        con = _open()
        _local.con = con
    return con


@contextmanager
def tx(con: sqlite3.Connection | None = None) -> Iterator[sqlite3.Connection]:
    con = con or get_con()
    con.execute("BEGIN IMMEDIATE")
    try:
        yield con
    except BaseException:
        con.execute("ROLLBACK")
        raise
    else:
        con.execute("COMMIT")


# ---------------------------------------------------------------- prefs
def get_prefs(con: sqlite3.Connection | None = None) -> dict[str, Any]:
    con = con or get_con()
    prefs = dict(DEFAULT_PREFS)
    for row in con.execute("SELECT key, value FROM st.prefs"):
        try:
            prefs[row["key"]] = json.loads(row["value"])
        except json.JSONDecodeError:
            pass
    return prefs


def set_prefs(values: dict[str, Any], con: sqlite3.Connection | None = None) -> dict[str, Any]:
    con = con or get_con()
    with tx(con):
        for k, v in values.items():
            if k not in DEFAULT_PREFS:
                continue
            con.execute(
                "INSERT INTO st.prefs(key, value) VALUES(?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (k, json.dumps(v)),
            )
    return get_prefs(con)


def u64_to_i64(v: int) -> int:
    return v - (1 << 64) if v >= (1 << 63) else v


def i64_to_u64(v: int) -> int:
    return v + (1 << 64) if v < 0 else v
