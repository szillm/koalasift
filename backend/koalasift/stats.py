# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Statistics: the library, the progress and the installation.

* library: pictures and videos in total and per source, size, share reviewed, duplicates,
  broken files, suggestions (from the last computed suggestion numbers)
* progress: moved / replaced (number and bytes) from the action log, one snapshot per day for
  the history (st.stats_history, written on the first visit of a day and by the idle worker)
* installation: sizes of the databases, thumbnails, previews, models and caches; memory and CPU
  of the app and worker container read from their own cgroup files (no Docker socket: the
  Docker image size is not available and not shown)
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

from .catalog import get_catalog, severity_of
from .config import settings
from .db import get_con, tx

_size_cache: dict = {"at": 0.0, "val": None}
_cpu_prev: dict = {}


def _dir_size(p: Path) -> int:
    total = 0
    if not p.exists():
        return 0
    if p.is_file():
        return p.stat().st_size
    for dp, _dn, fn in os.walk(p):
        for n in fn:
            try:
                total += os.lstat(os.path.join(dp, n)).st_size
            except OSError:
                pass
    return total


def library(con=None) -> dict:
    con = con or get_con()
    from . import sources
    cat = get_catalog()
    files = list(cat.files.values())
    reviewed = {p for (p,) in con.execute("SELECT path FROM st.file_flags WHERE flag='reviewed'")}
    reviewed |= {p for (p,) in con.execute("SELECT path FROM st.review_bin")}
    per: dict[str, dict] = {}
    names = {lib.prefix: lib.name for lib in sources.libraries()}
    tot = {"images": 0, "videos": 0, "bytes": 0, "reviewed": 0, "broken": 0, "suspect": 0}
    by_sha: dict[str, int] = {}
    for f in files:
        lib = sources.library_of(f["path"])
        key = lib.prefix if lib else ""
        d = per.setdefault(key, {"prefix": key, "name": names.get(key, key or "-"), "images": 0, "videos": 0, "bytes": 0})
        kind = "videos" if f.get("media") == "video" else "images"
        for x in (d, tot):
            x[kind] += 1
            x["bytes"] += f.get("size") or 0
        if f["path"] in reviewed:
            tot["reviewed"] += 1
        sev = severity_of(f)
        if sev == "certain":
            tot["broken"] += 1
        elif sev == "suspect":
            tot["suspect"] += 1
        if f.get("sha256"):
            by_sha[f["sha256"]] = by_sha.get(f["sha256"], 0) + 1
    n = len(files)
    tot["files"] = n
    tot["reviewed_share"] = round(tot["reviewed"] / n, 4) if n else 0.0
    tot["exact_dupes"] = sum(c - 1 for c in by_sha.values() if c > 1)
    tot["similar_pairs"] = con.execute("SELECT COUNT(*) FROM sim_pairs").fetchone()[0]
    b = {r[0]: r[1] for r in con.execute("SELECT bin, COUNT(*) FROM st.review_bin GROUP BY bin")}
    tot["basket_remove"], tot["basket_keep"] = b.get("remove", 0), b.get("keep", 0)
    return {"total": tot, "sources": sorted(per.values(), key=lambda d: d["name"].lower())}


def progress(con=None) -> dict:
    con = con or get_con()
    out = {"moved": 0, "moved_bytes": 0, "replaced": 0, "undone": 0}
    for kind, status, extra in con.execute("SELECT kind, status, extra FROM st.actions WHERE kind IN ('move','replace')"):
        if status == "undone":
            out["undone"] += 1
            continue
        if status != "done":
            continue
        try:
            size = int(json.loads(extra or "{}").get("size") or 0)
        except (ValueError, TypeError, json.JSONDecodeError):
            size = 0
        if kind == "move":
            out["moved"] += 1
            out["moved_bytes"] += size
        else:
            out["replaced"] += 1
    hist = [{"day": d, **json.loads(v)} for d, v in con.execute("SELECT day, data FROM st.stats_history ORDER BY day")]
    out["history"] = hist[-400:]
    return out


def snapshot(con=None, force: bool = False) -> bool:
    """Today's numbers for the history (once a day)."""
    con = con or get_con()
    day = time.strftime("%Y-%m-%d")
    if not force and con.execute("SELECT 1 FROM st.stats_history WHERE day=?", (day,)).fetchone():
        return False
    lib = library(con)["total"]
    pr = progress(con)
    data = {k: lib[k] for k in ("files", "images", "videos", "bytes", "reviewed", "exact_dupes", "broken")}
    data.update(moved=pr["moved"], moved_bytes=pr["moved_bytes"])
    with tx(con):
        con.execute("INSERT INTO st.stats_history(day, data) VALUES(?, ?) ON CONFLICT(day) DO UPDATE SET data=excluded.data",
                    (day, json.dumps(data)))
    return True


def cgroup() -> dict | None:
    """Memory and CPU of this container (cgroup v2 files, readable without extra rights)."""
    base = Path("/sys/fs/cgroup")
    try:
        mem = int((base / "memory.current").read_text().strip())
    except (OSError, ValueError):
        return None
    lim = None
    try:
        v = (base / "memory.max").read_text().strip()
        lim = None if v == "max" else int(v)
    except (OSError, ValueError):
        pass
    cpu = None
    try:
        usage = next(int(line.split()[1]) for line in (base / "cpu.stat").read_text().splitlines() if line.startswith("usage_usec"))
        now = time.time()
        prev = _cpu_prev.get("v")
        if prev and now > prev[0]:
            cpu = round((usage - prev[1]) / 1e6 / (now - prev[0]) * 100, 1)
        _cpu_prev["v"] = (now, usage)
    except (OSError, ValueError, StopIteration):
        pass
    return {"memory": mem, "memory_max": lim, "cpu_percent": cpu, "at": time.time()}


def heartbeat(con, name: str) -> None:
    """The worker writes its container numbers (the app cannot read another container)."""
    c = cgroup()
    if c is None:
        return
    with tx(con):
        con.execute("INSERT INTO heartbeat(name, at, data) VALUES(?,?,?) ON CONFLICT(name) DO UPDATE SET at=excluded.at, data=excluded.data",
                    (name, time.time(), json.dumps(c)))


def installation(con=None, force: bool = False) -> dict:
    con = con or get_con()
    if force or _size_cache["val"] is None or time.time() - _size_cache["at"] > 600:
        from . import models, replaced, webdav
        idx = sum(_dir_size(settings.index_dir / n) for n in ("index.db", "index.db-wal", "index.db-shm"))
        st = sum(_dir_size(settings.state_dir / n) for n in ("state.db", "state.db-wal", "state.db-shm"))
        mods = [m for m in models.listing() if m["key"] != "cache"]
        _size_cache.update(at=time.time(), val={
            "index_db": idx, "state_db": st, "thumbs": _dir_size(settings.thumbs_dir),
            "previews": _dir_size(settings.previews_dir), "models": sum(m["bytes"] for m in mods),
            "cache": _dir_size(settings.data_dir / "cache") + _dir_size(webdav.cache_dir()),
            "logs": _dir_size(settings.logs_dir), "replaced": replaced.total_bytes()["bytes"]})
    out = dict(_size_cache["val"])
    containers = {}
    app_c = cgroup()
    if app_c:
        containers["app"] = app_c
    r = con.execute("SELECT at, data FROM heartbeat WHERE name='worker'").fetchone()
    if r and time.time() - r["at"] < 180:
        containers["worker"] = json.loads(r["data"])
    out["containers"] = containers
    return out


def clear_cache() -> int:
    """Delete the preview cache and the download caches (thumbnails, databases and models stay).
    The mirror of WebDAV sources is not a cache to throw away (the index points to it): only
    unfinished downloads (*.part) are removed there."""
    import os
    import shutil
    from . import models, webdav
    freed = 0
    wd = webdav.cache_dir()
    if wd.is_dir():
        for dp, _dn, fn in os.walk(wd):
            for n in fn:
                if n.endswith(".part"):
                    try:
                        freed += os.path.getsize(os.path.join(dp, n))
                        os.unlink(os.path.join(dp, n))
                    except OSError:
                        pass
    for p in (settings.previews_dir,):
        if p.is_dir():
            for e in list(p.iterdir()):
                try:
                    freed += _dir_size(e)
                    shutil.rmtree(e) if e.is_dir() and not e.is_symlink() else e.unlink()
                except OSError:
                    pass
    try:
        freed += models.delete("cache")
    except OSError:
        pass
    _size_cache["at"] = 0
    return freed
