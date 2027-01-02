# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Background worker: runs jobs queued by the web app.

Nothing starts on its own: jobs are only created by explicit user actions in
the UI. Jobs that were running when the container stopped are marked
'interrupted' and wait until the user resumes them.
"""
from __future__ import annotations

import ctypes
import json
import logging
import multiprocessing as mp
import os
import posixpath
import signal
import time
from collections import defaultdict

import numpy as np
from PIL import Image

from . import access, imaging, sources
from .i18n import MARK, M, render
from .config import COMPANION_EXTS, IMAGE_EXTS, VIDEO_EXTS, settings
from .db import get_con, get_prefs, i64_to_u64, init_db, set_prefs, tx, u64_to_i64
from .paths import abs_path, cleanup_root, norm_rel
from .replaced import STORE
from .scope import effective, load_rules, recompute_scope

log = logging.getLogger("koalasift.worker")

SIM_MAX_PDIST = 12


class Cancelled(Exception):
    pass


class Shutdown(BaseException):
    """Raised on SIGTERM (container stop) to save progress and exit."""


def _on_sigterm(signum, frame):
    raise Shutdown()


# ---------------------------------------------------------------- helpers
def _set_idle_io() -> None:
    """ionice -c3 for the current process (no effect with the 'none' scheduler)."""
    try:
        libc = ctypes.CDLL(None, use_errno=True)
        IOPRIO_WHO_PROCESS, IOPRIO_CLASS_IDLE = 1, 3
        libc.syscall(251, IOPRIO_WHO_PROCESS, 0, IOPRIO_CLASS_IDLE << 13)  # x86_64 ioprio_set
    except Exception:
        pass


def _pool_init(nice: int) -> None:
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    try:
        os.nice(nice)
    except OSError:
        pass
    _set_idle_io()


def _recheck_task(args):
    path_rel, has_cam, gray_min = args
    try:
        return path_rel, imaging.recheck(str(abs_path(path_rel)), has_cam, gray_min), None
    except Exception as e:
        return path_rel, None, f"{type(e).__name__}: {e}"[:400]


def _analyze_task(args):
    path_rel, gray_min = args
    try:
        res = imaging.analyze(str(abs_path(path_rel)), str(settings.thumbs_dir), gray_min)
        return path_rel, res, None
    except Exception as e:  # never let one file kill the scan
        return path_rel, None, f"{type(e).__name__}: {e}"[:400]


def _face_task(args):
    path_rel, orientation, sha, backend = args
    try:
        from . import faces
        return sha, faces.process_file(str(abs_path(path_rel)), orientation, sha, str(settings.thumbs_dir), backend), None
    except Exception as e:
        return sha, None, f"{type(e).__name__}: {e}"[:300]


def _classify_task(batch):
    from . import classify
    try:
        return [(sha, *r) for sha, r in zip([b[1] for b in batch], classify.classify_batch([b[0] for b in batch]))]
    except Exception as e:
        return [(b[1], None, None, f"{type(e).__name__}: {e}"[:200]) for b in batch]


class Job:
    def __init__(self, row):
        self.id = row["id"]
        self.kind = row["kind"]
        self.params = json.loads(row["params"] or "{}")
        self.con = get_con()
        self._last_update = 0.0

    def update(self, force: bool = False, **fields) -> None:
        now = time.time()
        if not force and now - self._last_update < 1.0 and "status" not in fields and "phase" not in fields:
            self._pending = {**getattr(self, "_pending", {}), **fields}
            return
        fields = {**getattr(self, "_pending", {}), **fields}
        self._pending = {}
        fields["updated_at"] = now
        cols = ", ".join(f"{k}=?" for k in fields)
        with tx(self.con):
            self.con.execute(f"UPDATE jobs SET {cols} WHERE id=?", (*fields.values(), self.id))
        self._last_update = now
        if now - getattr(self, "_mqtt_at", 0) > 60:
            self._mqtt_at = now
            try:
                from . import mqtt
                mqtt.heartbeat(self.con)
            except Exception:
                log.debug("MQTT heartbeat", exc_info=True)

    def control(self) -> str | None:
        r = self.con.execute("SELECT control FROM jobs WHERE id=?", (self.id,)).fetchone()
        return r["control"] if r else None

    def clear_control(self) -> None:
        with tx(self.con):
            self.con.execute("UPDATE jobs SET control=NULL WHERE id=?", (self.id,))

    def checkpoint(self, on_pause=None) -> None:
        """Handle pause/cancel requests. Blocks while paused."""
        c = self.control()
        if c == "cancel":
            raise Cancelled()
        if c == "pause":
            if on_pause:
                on_pause()
            self.clear_control()
            self.update(force=True, status="paused")
            while True:
                time.sleep(1)
                c = self.control()
                if c == "cancel":
                    raise Cancelled()
                if c == "resume":
                    self.clear_control()
                    self.update(force=True, status="running")
                    return


def _reachable(path_rel: str) -> bool:
    """The file's source is mounted (offline sources keep their index, but cannot be read)."""
    from .paths import library_of
    lib = library_of(path_rel)
    return lib is not None and sources.online(lib)


# ---------------------------------------------------------------- listing
def media_of(name: str, image_stems: set[str]) -> str | None:
    """'image', 'video' or None (not a picture, or the video partner of a live photo)."""
    stem, ext = os.path.splitext(name)
    ext = ext.lower()
    if ext in IMAGE_EXTS:
        return "image"
    if ext in VIDEO_EXTS and stem.lower() not in image_stems:
        return "video"
    return None


def image_stems(names) -> set[str]:
    return {os.path.splitext(n)[0].lower() for n in names if os.path.splitext(n)[1].lower() in IMAGE_EXTS}


def _list_lib(lib, col, stats: dict, children: dict, progress=None) -> int:
    """Walk one source: image count and size per folder; rights problems go to col."""
    skip = cleanup_root(lib)
    seen = 0
    try:
        root_bad = col.check_dir(lib, lib.prefix, os.stat(abs_path(lib.prefix)))
    except OSError:
        root_bad = False
    stack = [(lib.prefix, False, root_bad)]  # (folder, a folder above has a problem, it has one itself)
    while stack:
        rel, above, own = stack.pop()
        quiet = above or own                # nothing more to report below a reported folder
        n = b = 0
        try:
            it = os.scandir(abs_path(rel))
        except OSError as err:
            if not above:
                col.unreadable(lib, rel, err)
            continue
        with it:
            entries = list(it)
        stems = image_stems(e.name for e in entries)
        for e in entries:
            child = posixpath.join(rel, e.name) if rel else e.name
            try:
                if e.is_dir(follow_symlinks=False):
                    if child == skip or e.name == STORE:
                        continue
                    children[rel].append(child)
                    bad = (not quiet) and col.check_dir(lib, child, e.stat(follow_symlinks=False))
                    stack.append((child, quiet, bad))
                elif e.is_file(follow_symlinks=False):
                    if media_of(e.name, stems):
                        st = e.stat(follow_symlinks=False)
                        n += 1
                        b += st.st_size
                        if not quiet:
                            col.check_file(lib, rel, st)
            except OSError as err:
                if not quiet:
                    col.unreadable(lib, child, err, is_dir=False, folder=rel)
                continue
        stats[rel] = [n, b]
        seen += 1
        if progress:
            progress(seen, rel)
    return seen


def _sync_webdav(job: Job, download: bool) -> None:
    """WebDAV sources: folder tree (listing) or new/changed files of the selected folders (scan)
    into the local mirror. A server that cannot be reached is noted, the rest goes on."""
    libs = [lib for lib in sources.libraries() if lib.kind == "webdav"]
    if not libs:
        return
    from . import webdav
    prefs = get_prefs(job.con)
    modes, roles = load_rules(job.con)

    def included(folder: str) -> bool:          # the same folder rules as the scan
        return bool(effective(folder, modes, roles)[0])
    limit = int(float(prefs.get("webdav_cache_gb") or 50) * 1e9)
    for lib in libs:
        job.update(force=True, phase=M("webdav.phase_list", name=lib.name))
        try:
            if download:
                r = webdav.sync_source(lib, included, job, limit)
                log.info("webdav %s: %s downloaded, %s removed from the mirror, %s errors", lib.name,
                         r["downloaded"], r["removed"], r["errors"])
            else:
                webdav.mirror_tree(lib)
        except webdav.DavError as e:
            log.warning("webdav %s: %s", lib.name, render(str(e)))
            job.update(force=True, message=M("webdav.sync_failed", name=lib.name))


def run_list(job: Job) -> None:
    """Fast directory listing: image count and size per folder. No hashing."""
    con = job.con
    stats: dict[str, list] = {}
    children: dict[str, list[str]] = defaultdict(list)
    seen = 0
    job.update(force=True, phase=M("worker.phase_listing"))
    _sync_webdav(job, download=False)
    libs = settings.libraries
    offline = [lib for lib in libs if not sources.online(lib)]     # keep what we know about them
    col = access.Collector("list")

    def progress(k, rel):
        if (seen + k) % 200 == 0:
            job.update(done=seen + k, message=rel)
            job.checkpoint()

    for lib in libs:
        if lib in offline:
            continue
        seen += _list_lib(lib, col, stats, children, progress)
    # aggregate totals bottom-up
    totals: dict[str, list] = {}

    def total(p: str) -> list:
        if p in totals:
            return totals[p]
        n, b = stats.get(p, [0, 0])
        for c in children.get(p, []):
            cn, cb = total(c)
            n += cn
            b += cb
        totals[p] = [n, b]
        return totals[p]

    import sys
    sys.setrecursionlimit(100000)
    now = time.time()
    rows = []
    lib_prefixes = {lib.prefix for lib in settings.libraries}
    for p, (n, b) in stats.items():
        tn, tb = total(p)
        parent = None if p in lib_prefixes else posixpath.dirname(p)
        depth = p.count("/") + 1 if p else 0
        rows.append((p, parent, posixpath.basename(p) or p, depth, n, b, tn, tb,
                     len(children.get(p, [])), now))
    for p in col.rows:
        if p in stats:
            col.set_count(p, total(p)[0])
    with tx(con):
        col.save(con, [lib for lib in libs if lib not in offline])
        if offline:
            keep = [sources.in_sql(lib) for lib in offline]
            con.execute("DELETE FROM folder_stats WHERE NOT (" + " OR ".join(w for w, _ in keep) + ")",
                        [a for _, args in keep for a in args])
        else:
            con.execute("DELETE FROM folder_stats")
        con.executemany(
            "INSERT INTO folder_stats(path,parent,name,depth,n_direct,bytes_direct,n_total,"
            "bytes_total,n_subdirs,listed_at) VALUES(?,?,?,?,?,?,?,?,?,?)", rows)
    recompute_scope(con)
    msg = M("worker.listing_done", n=seen)
    if offline:
        msg += M("worker.offline_skipped", names=", ".join(lib.name for lib in offline))
    msg += col.summary()
    job.update(force=True, done=seen, total=seen, message=msg)


# ---------------------------------------------------------------- scan
def _walk_scope(job: Job, col=None):
    """Yield (path_rel, size, mtime, companion) for files in included folders; folders and
    files with missing rights go to col."""
    col = col or access.Collector("scan")
    con = job.con
    modes, roles = load_rules(con)
    includes = [p for p, m in modes.items() if m == "include"]

    def has_include_below(rel: str) -> bool:
        pre = rel + "/" if rel else ""
        return any(i.startswith(pre) for i in includes)

    count = 0
    for lib in settings.libraries:
        if not sources.online(lib):
            continue                        # unplugged drive: nothing is marked missing
        skip = cleanup_root(lib)
        stack = [(lib.prefix, False, False)]
        while stack:
            rel, above, own = stack.pop()
            quiet = above or own
            inc, _ = effective(rel, modes, roles)
            try:
                entries = list(os.scandir(abs_path(rel)))
            except OSError as err:
                if not above and (inc or has_include_below(rel)):
                    col.unreadable(lib, rel, err)
                continue
            names = {e.name for e in entries}
            stems = image_stems(names)
            for e in entries:
                try:
                    if e.is_dir(follow_symlinks=False):
                        child = posixpath.join(rel, e.name) if rel else e.name
                        if child == skip or e.name == STORE:   # cleanup folder, KoalaSift's own folder
                            continue
                        cinc, _ = effective(child, modes, roles)
                        if cinc or has_include_below(child):
                            bad = (not quiet) and col.check_dir(lib, child, e.stat(follow_symlinks=False))
                            stack.append((child, quiet, bad))
                    elif inc and e.is_file(follow_symlinks=False):
                        stem, ext = os.path.splitext(e.name)
                        media = media_of(e.name, stems)
                        if not media:
                            continue
                        st = e.stat(follow_symlinks=False)
                        if not quiet:
                            col.check_file(lib, rel, st)
                        comp = (next((stem + c for c in COMPANION_EXTS if stem + c in names), None)
                                if media == "image" else None)
                        yield (posixpath.join(rel, e.name) if rel else e.name, st.st_size,
                               st.st_mtime, comp)
                        count += 1
                        if count % 500 == 0:
                            job.update(message=M("worker.files_found", n=count))
                            job.checkpoint()
                except OSError as err:
                    if not quiet and inc:
                        col.unreadable(lib, posixpath.join(rel, e.name) if rel else e.name, err,
                                       is_dir=False, folder=rel)
                    continue


def run_scan(job: Job) -> None:
    con = job.con
    prefs = get_prefs(con)
    job.update(force=True, phase=M("worker.phase_finding"))
    _sync_webdav(job, download=True)
    col = access.Collector("scan")
    found = list(_walk_scope(job, col))
    with tx(con):
        col.save(con, [lib for lib in settings.libraries if sources.online(lib)])
    seen_paths = {f[0] for f in found}
    seen_folders = {posixpath.dirname(f[0]) for f in found}

    existing = {
        r["path"]: r for r in con.execute(
            "SELECT id, path, size, mtime, scanned_at, status, folder, analysis_ver, make, model FROM files")
    }
    todo: list[tuple[str, int]] = []
    recheck: list[tuple[str, int, bool]] = []
    new_ids: list[int] = []
    with tx(con):
        for path, size, mtime, comp in found:
            r = existing.get(path)
            if r is None:
                ext = os.path.splitext(path)[1].lower()
                cur = con.execute(
                    "INSERT INTO files(path, folder, name, ext, size, mtime, companion, status, media, added_at) "
                    "VALUES(?,?,?,?,?,?,?, 'present', ?, ?)",
                    (path, posixpath.dirname(path), posixpath.basename(path),
                     ext, size, mtime, comp, "video" if ext in VIDEO_EXTS else "image", time.time()))
                new_ids.append(cur.lastrowid)
                todo.append((path, size))
            else:
                changed = r["size"] != size or abs(r["mtime"] - mtime) > 1e-3
                if changed:
                    con.execute(
                        "UPDATE files SET size=?, mtime=?, companion=?, status='present', "
                        "scanned_at=NULL, sim_at=NULL, sha256=NULL WHERE id=?", (size, mtime, comp, r["id"]))
                    con.execute("DELETE FROM sim_pairs WHERE a=? OR b=?", (r["id"], r["id"]))
                    todo.append((path, size))
                else:
                    con.execute("UPDATE files SET companion=?, status='present' WHERE id=?",
                                (comp, r["id"]))
                    if r["scanned_at"] is None:
                        todo.append((path, size))
                    elif (r["analysis_ver"] or 0) < imaging.integrity.ANALYSIS_VER:
                        recheck.append((path, size, bool(r["make"] or r["model"])))
        # files that vanished: from scanned folders, and from folders that are gone completely
        # (checked on disk, reconcile.vanished)
        from . import reconcile
        gone = reconcile.vanished(existing, seen_paths, seen_folders)
        for fid in gone:
            con.execute("UPDATE files SET status='missing' WHERE id=?", (fid,))
    recompute_scope(con)

    total_bytes = sum(s for _, s in todo)
    job.update(force=True, phase=M("worker.phase_analyzing"), total=len(todo), done=0,
               bytes_total=total_bytes, bytes_done=0, errors=0,
               message=M("worker.scan_todo", found=len(found), todo=len(todo)))

    if todo:
        _analyze_all(job, todo, prefs)
    job.update(force=True)
    analysed = con.execute("SELECT done, errors FROM jobs WHERE id=?", (job.id,)).fetchone()
    # moved outside KoalaSift: same content at a new path takes over the old entry
    moved = reconcile.relink_moved(con, new_ids)
    if moved:
        recompute_scope(con)
    if recheck:
        job.update(force=True, phase=M("worker.phase_recheck"), total=len(recheck),
                   done=0, bytes_total=sum(s for _, s, _ in recheck), bytes_done=0, errors=0,
                   message=M("worker.recheck_message", n=len(recheck)))
        _analyze_all(job, [(p, s) for p, s, _ in recheck], prefs,
                     recheck_cam={p: c for p, _, c in recheck})
    # the optional scan parts (analysis.py): skipped when switched off (globally, per source, or
    # in the scan dialog of this job)
    from . import analysis
    ran = ["base", "exact", "dates"]
    if analysis.filter_for("failed", job).any:
        job.update(force=True, phase=M("worker.phase_quality"))
        backfill_quality(con, job)
        ran.append("failed")
    sim, vid = analysis.filter_for("similar", job), analysis.filter_for("video", job)
    if sim.any or vid.any:
        job.update(force=True, phase=M("worker.phase_similar"))
        compute_similar(con, job, sim, vid)
        ran += ["similar"] if sim.any else []
    if analysis.filter_for("broken", job).any:
        job.update(force=True, phase=M("worker.phase_replacements"), done=0, total=0)
        from .broken import run_visual_search
        run_visual_search(job)
        ran.append("broken")
    analysis.mark_run(con, ran)
    # the job's numbers stay those of the analysis (the later phases only show progress)
    job.update(force=True, phase=M("worker.phase_done"), total=len(todo), done=analysed["done"], errors=analysed["errors"],
               bytes_total=total_bytes, bytes_done=total_bytes,
               message=M("worker.scan_done", n=len(todo))
               + (M("worker.scan_rechecked", n=len(recheck)) if recheck else "")
               + (M("worker.scan_moved", n=moved) if moved else "")
               + (M("worker.scan_gone", n=len(gone)) if gone else "")
               + col.summary())
    job.result = {"new": len(todo), "moved": moved, "gone": len(gone)}


def _analyze_all(job: Job, todo: list[tuple[str, int]], prefs: dict,
                 recheck_cam: dict[str, bool] | None = None) -> list[int]:
    """Analyse files in a process pool. With recheck_cam only the integrity checks run."""
    con = job.con
    workers = max(1, int(prefs.get("workers", 4)))
    limit = float(prefs.get("read_limit_mb_s") or 0) * 1024 * 1024
    gray_min = float(prefs.get("gray_min_fraction", 0.04))
    ctx = mp.get_context("forkserver")
    pool = ctx.Pool(workers, initializer=_pool_init, initargs=(int(prefs.get("nice", 10)),),
                    maxtasksperchild=2000)
    sizes = dict(todo)
    done = errors = bytes_done = 0
    t0 = time.time()
    ids: list[int] = []
    buf: list[tuple] = []
    inflight: dict = {}
    queue = list(reversed(todo))
    window = workers * 3
    last_flush = [time.time()]

    def flush():
        if not buf:
            return
        with tx(con):
            for path, res, err in buf:
                if recheck_cam is not None:
                    if res is not None:
                        cols = ["integrity", "severity", "integrity_detail", "gray_fraction",
                                "intact_fraction", "analysis_ver"]
                        con.execute(f"UPDATE files SET {', '.join(c + '=?' for c in cols)} WHERE path=?",
                                    (*[res.get(c) for c in cols], path))
                    continue
                if res is None:
                    con.execute("UPDATE files SET scanned_at=?, error=?, integrity='decode_error', severity='certain', "
                                "integrity_detail=? WHERE path=?", (time.time(), err, err, path))
                    continue
                for k in ("phash", "dhash", "rh25", "rh50", "rh75"):
                    if res.get(k) is not None:
                        res[k] = u64_to_i64(res[k])
                cols = ["sha256", "format", "width", "height", "phash", "dhash", "rh25", "rh50",
                        "rh75", "make", "model", "taken_at", "software", "has_gps", "orientation",
                        "integrity", "severity", "analysis_ver", "integrity_detail",
                        "gray_fraction", "intact_fraction",
                        "sharpness", "jpeg_quality", "bpp", "thumb", "error",
                        "media", "duration", "fps", "codec", "vhash", "vhash_ver", "lat", "lon",
                        "q_luma", "q_dark", "q_bright", "q_contrast", "q_edge"]
                res.setdefault("media", "image")
                vals = [res.get(c) for c in cols]
                con.execute(
                    f"UPDATE files SET {', '.join(c + '=?' for c in cols)}, scanned_at=? WHERE path=?",
                    (*vals, time.time(), path))
                r = con.execute("SELECT id FROM files WHERE path=?", (path,)).fetchone()
                if r:
                    ids.append(r["id"])
        buf.clear()

    def drain(block: bool):
        nonlocal done, errors, bytes_done
        for key in list(inflight):
            ar = inflight[key]
            if block:
                ar.wait()
            if ar.ready():
                del inflight[key]
                path, res, err = ar.get()
                buf.append((path, res, err))
                done += 1
                bytes_done += sizes.get(path, 0)
                if err or (res and res.get("error")):
                    errors += 1

    try:
        while queue or inflight:
            while queue and len(inflight) < window:
                path, size = queue.pop()
                if recheck_cam is not None:
                    inflight[path] = pool.apply_async(_recheck_task, ((path, recheck_cam[path], gray_min),))
                else:
                    inflight[path] = pool.apply_async(_analyze_task, ((path, gray_min),))
                if limit:
                    elapsed = time.time() - t0
                    ahead = (bytes_done + size) / limit - elapsed
                    if ahead > 0:
                        time.sleep(min(ahead, 2.0))
            time.sleep(0.05)
            drain(block=False)
            if len(buf) >= 20 or (buf and time.time() - last_flush[0] > 2.0):
                flush()
                last_flush[0] = time.time()
            el = max(0.001, time.time() - t0)
            job.update(done=done, errors=errors, bytes_done=bytes_done, rate=round(done / el, 2))

            def _pause():
                drain(block=True)
                flush()
                job.update(force=True, done=done, errors=errors, bytes_done=bytes_done)

            job.checkpoint(on_pause=_pause)
        flush()
        el = max(0.001, time.time() - t0)
        if done >= 20 and recheck_cam is None:
            set_prefs({"measured_rate": round(done / el, 2)}, con)
        job.update(force=True, done=done, errors=errors, bytes_done=bytes_done,
                   rate=round(done / el, 2))
    except Cancelled:
        drain(block=True)
        flush()
        job.update(force=True, done=done, errors=errors, bytes_done=bytes_done)
        raise
    except Shutdown:
        drain(block=False)
        flush()  # keep everything analysed so far
        job.update(force=True, done=done, errors=errors, bytes_done=bytes_done)
        raise
    finally:
        pool.terminate()
        pool.join()
    return ids


# ---------------------------------------------------------------- similarity
def backfill_quality(con, job: Job | None = None) -> int:
    """Brightness numbers for failed shots of pictures analysed before 0.14, read from their
    thumbnails (fast, the originals are not opened)."""
    rows = con.execute("SELECT id, thumb FROM files WHERE status='present' AND media='image' AND q_luma IS NULL "
                       "AND thumb IS NOT NULL AND scanned_at IS NOT NULL").fetchall()
    done = 0
    for i in range(0, len(rows), 500):
        out = []
        for r in rows[i:i + 500]:
            try:
                with Image.open(settings.thumbs_dir / r["thumb"]) as im:
                    g = np.asarray(im.convert("L"))
                out.append((*imaging.quality_stats(g).values(), r["id"]))
            except Exception:
                out.append((-1.0, None, None, None, None, r["id"]))   # unreadable thumbnail: not tried again
        with tx(con):
            con.executemany("UPDATE files SET q_luma=?, q_dark=?, q_bright=?, q_contrast=?, q_edge=? WHERE id=?", out)
        done += len(out)
        if job:
            job.checkpoint()
    return done


def compute_similar(con, job: Job | None = None, flt=None, vflt=None) -> None:
    """Store pairs with pHash distance <= SIM_MAX_PDIST for files not yet compared.
    Pictures are compared with pictures only; videos with videos by their frame hashes.
    flt(path) / vflt(path): pictures / videos of sources with the analysis ("similar" / "video")
    switched on (analysis.Filter); files left out stay uncompared until it is switched on."""
    def ok(path, media):
        f = vflt if media == "video" else flt
        return f is None or f(path)
    if vflt is None or vflt.any:
        _refresh_video_hashes(con, job)
    new_ids = [r[0] for r in con.execute(
        "SELECT id, path, media FROM files WHERE status='present' AND phash IS NOT NULL AND sim_at IS NULL")
        if ok(r[1], r[2])]
    if not new_ids:
        return
    rows = con.execute(
        "SELECT id, phash, dhash, media, vhash, duration FROM files WHERE status='present' AND phash IS NOT NULL").fetchall()
    pairs = _video_pairs([r for r in rows if r["media"] == "video"], set(new_ids))
    rows = [r for r in rows if r["media"] != "video"]
    if len(rows) >= 2:
        ids = np.array([r["id"] for r in rows], dtype=np.int64)
        ph = np.array([i64_to_u64(r["phash"]) for r in rows], dtype=np.uint64)
        dh = np.array([i64_to_u64(r["dhash"]) for r in rows], dtype=np.uint64)
        pos = {int(i): k for k, i in enumerate(ids)}
        new_idx = np.array([pos[i] for i in new_ids if i in pos], dtype=np.int64)
        chunk = 128
        for s in range(0, len(new_idx), chunk):
            sel = new_idx[s : s + chunk]
            x = np.bitwise_count(ph[sel][:, None] ^ ph[None, :])
            cand = np.argwhere(x <= SIM_MAX_PDIST)
            for i, j in cand:
                a, b = int(ids[sel[i]]), int(ids[j])
                if a == b:
                    continue
                dd = int(np.bitwise_count(dh[sel[i]] ^ dh[j]))
                pairs.append((min(a, b), max(a, b), int(x[i, j]), dd))
            if job:
                job.update(message=M("worker.similar_progress", done=min(s + chunk, len(new_idx)), total=len(new_idx)))
    now = time.time()
    with tx(con):
        con.executemany("INSERT OR REPLACE INTO sim_pairs(a,b,pdist,ddist) VALUES(?,?,?,?)", pairs)
        con.executemany("UPDATE files SET sim_at=? WHERE id=?", [(now, i) for i in new_ids])


def _refresh_video_hashes(con, job: Job | None = None) -> None:
    """Videos fingerprinted with an older VHASH_VER (before black borders were cropped):
    compute the frame hashes again (five frames each) and compare them anew."""
    from .video import VHASH_VER, frame_hashes, vhash_str
    rows = con.execute("SELECT id, path, duration FROM files WHERE status='present' AND media='video' "
                       "AND vhash IS NOT NULL AND COALESCE(vhash_ver, 1) < ?", (VHASH_VER,)).fetchall()
    for k, r in enumerate(rows):
        if not _reachable(r["path"]):
            continue
        try:
            vh = vhash_str(frame_hashes(str(abs_path(r["path"])), r["duration"]))
        except Exception:
            continue
        with tx(con):
            con.execute("UPDATE files SET vhash=?, vhash_ver=?, sim_at=NULL WHERE id=?", (vh, VHASH_VER, r["id"]))
            con.execute("DELETE FROM sim_pairs WHERE a=? OR b=?", (r["id"], r["id"]))
        if job and k % 20 == 0:
            job.update(message=M("worker.similar_progress", done=k, total=len(rows)))


def _video_pairs(rows: list, new: set[int]) -> list[tuple[int, int, int, int]]:
    """Similar videos: frame hashes close (mean Hamming distance) and about the same length -
    catches re-compressed copies (e.g. sent via a messenger, re-saved with another date). The
    mean distance is stored as pdist and ddist; dupes.video_limit decides which pairs count.
    Sorted by duration, only clips of about the same length are compared (no n² loop)."""
    from .video import VIDEO_STORE_DIST, durations_match, frame_distance
    out = []
    rows = sorted((r for r in rows if r["duration"]), key=lambda r: r["duration"])
    for k, a in enumerate(rows):
        for b in rows[k + 1:]:
            if not durations_match(a["duration"], b["duration"]):
                break                             # sorted: all following ones are longer still
            if a["id"] not in new and b["id"] not in new:
                continue
            d = frame_distance(a["vhash"], b["vhash"])
            if d is None or d > VIDEO_STORE_DIST:
                continue
            p = int(round(d))
            out.append((min(a["id"], b["id"]), max(a["id"], b["id"]), p, p))
    return out


# ---------------------------------------------------------------- main loop
def _job_error(e: Exception) -> str:
    """Error text stored with the job: translatable markers stay intact, plain text is cut."""
    from .paths import raw_message
    msg = raw_message(e)
    return msg if MARK in msg else msg[:500]

def run_models(job: Job) -> None:
    from . import faces
    faces.download_models(job, faces.pin_backend(job.con))


def run_faces(job: Job) -> None:
    """Face detection + recognition for the current selection, then grouping into persons."""
    from . import faces
    con = job.con
    backend = faces.pin_backend(con)
    if not faces.models_present(backend):
        raise RuntimeError(M("worker.face_models_missing"))
    prefs = get_prefs(con)
    from . import analysis
    on = analysis.filter_for("faces", job)
    if not on.any:
        raise RuntimeError(analysis.refuse_text("faces"))
    todo = [t for t in faces.todo(con, backend) if _reachable(t[0]) and on(t[0])]   # unplugged drives: later
    job.update(force=True, phase=M("worker.phase_faces"), total=len(todo), done=0, errors=0,
               bytes_total=sum(t[3] for t in todo), bytes_done=0,
               message=M("worker.faces_todo", n=len(todo)))
    workers = max(1, int(prefs.get("face_workers", 3)))
    n_faces = done = errors = bytes_done = 0
    t0 = time.time()
    sizes = {t[2]: t[3] for t in todo}
    if todo:
        ctx = mp.get_context("forkserver")
        pool = ctx.Pool(workers, initializer=_pool_init, initargs=(int(prefs.get("nice", 10)),),
                        maxtasksperchild=500)
        queue = list(reversed(todo))
        inflight: dict = {}
        buf: list = []

        def flush():
            if not buf:
                return
            with tx(con):
                for sha, res, err in buf:
                    con.execute("DELETE FROM faces WHERE sha=?", (sha,))
                    fl = (res or {}).get("faces", [])
                    for f in fl:
                        con.execute("INSERT INTO faces(sha, idx, x, y, w, h, score, emb, thumb, backend) "
                                    "VALUES(?,?,?,?,?,?,?,?,?,?)",
                                    (sha, f["idx"], f["x"], f["y"], f["w"], f["h"], f["score"], f["emb"], f["thumb"],
                                     backend))
                    con.execute("INSERT OR REPLACE INTO face_scan(sha, n, ver, at, error, backend) VALUES(?,?,?,?,?,?)",
                                (sha, len(fl), faces.FACE_VER, time.time(), err, backend))
                    if not err:
                        faces.remap(con, sha)       # after a model switch: persons follow their faces
            buf.clear()

        def drain(block: bool):
            nonlocal done, errors, bytes_done, n_faces
            for key in list(inflight):
                ar = inflight[key]
                if block:
                    ar.wait()
                if ar.ready():
                    del inflight[key]
                    sha, res, err = ar.get()
                    buf.append((sha, res, err))
                    done += 1
                    bytes_done += sizes.get(sha, 0)
                    errors += bool(err)
                    n_faces += len((res or {}).get("faces", []))

        try:
            while queue or inflight:
                while queue and len(inflight) < workers * 2:
                    path, orientation, sha, _ = queue.pop()
                    inflight[sha] = pool.apply_async(_face_task, ((path, orientation, sha, backend),))
                time.sleep(0.05)
                drain(block=False)
                if len(buf) >= 10:
                    flush()
                el = max(0.001, time.time() - t0)
                job.update(done=done, errors=errors, bytes_done=bytes_done, rate=round(done / el, 2),
                           message=M("worker.faces_found", n=n_faces))

                def _pause():
                    drain(block=True)
                    flush()
                    job.update(force=True, done=done, errors=errors, bytes_done=bytes_done)

                job.checkpoint(on_pause=_pause)
            flush()
        except (Cancelled, Shutdown):
            drain(block=False)
            flush()
            job.update(force=True, done=done, errors=errors, bytes_done=bytes_done)
            raise
        finally:
            pool.terminate()
            pool.join()
        el = max(0.001, time.time() - t0)
        if done >= 10:
            set_prefs({"face_rate": round(done / el, 2)}, con)
    job.update(force=True, phase=M("worker.phase_grouping"))
    with tx(con):
        res = faces.cluster_faces(con)
    job.update(force=True, phase=M("worker.phase_done"), total=len(todo), done=done, errors=errors,
               message=M("worker.faces_done", n=len(todo), faces=n_faces, persons=res["new_persons"]))
    analysis.mark_run(con, ["faces"])


def run_clipmodels(job: Job) -> None:
    from . import classify
    classify.download_models(job)


def run_classify(job: Job) -> None:
    """CLIP classification of the thumbnails of the current selection."""
    from . import classify
    con = job.con
    if not classify.models_present():
        raise RuntimeError(M("worker.clip_models_missing"))
    prefs = get_prefs(con)
    from . import analysis
    clip_on = analysis.filter_for("clip", job)
    if not clip_on.any:
        raise RuntimeError(analysis.refuse_text("clip"))
    todo = classify.todo(con, clip_on)
    job.update(force=True, phase=M("worker.phase_classify"), total=len(todo), done=0, errors=0,
               bytes_total=0, bytes_done=0, message=M("worker.classify_todo", n=len(todo)))
    with tx(con):
        classify.text_embeddings(con)          # prompts once, before the pool starts
    workers = max(1, int(prefs.get("ai_workers", 2)))
    batches = [todo[i:i + 16] for i in range(0, len(todo), 16)]
    done = errors = 0
    t0 = time.time()
    if batches:
        ctx = mp.get_context("forkserver")
        pool = ctx.Pool(workers, initializer=_pool_init, initargs=(int(prefs.get("nice", 10)),))
        queue = list(reversed(batches))
        inflight: list = []
        try:
            while queue or inflight:
                while queue and len(inflight) < workers * 2:
                    inflight.append(pool.apply_async(_classify_task, (queue.pop(),)))
                time.sleep(0.05)
                ready = [a for a in inflight if a.ready()]
                if ready:
                    with tx(con):
                        for a in ready:
                            inflight.remove(a)
                            for sha, emb, stats, err in a.get():
                                classify.store(con, sha, emb, stats, err)
                                done += 1
                                errors += bool(err)
                el = max(0.001, time.time() - t0)
                job.update(done=done, errors=errors, rate=round(done / el, 2))

                def _pause():
                    nonlocal done, errors
                    for a in list(inflight):
                        a.wait()
                    with tx(con):
                        for a in inflight:
                            for sha, emb, stats, err in a.get():
                                classify.store(con, sha, emb, stats, err)
                                done += 1
                                errors += bool(err)
                    inflight.clear()
                    job.update(force=True, done=done, errors=errors)

                job.checkpoint(on_pause=_pause)
        finally:
            pool.terminate()
            pool.join()
        el = max(0.001, time.time() - t0)
        if done >= 20:
            set_prefs({"ai_rate": round(done / el, 2)}, con)
    ocr = 0
    try:                                       # sensitive pictures: text check of the CLIP candidates
        from . import sensitive
        ocr_on = analysis.filter_for("ocr", job)
        if ocr_on.any:
            ocr = sensitive.run_ocr(con, job, ocr_on)
    except (Cancelled, Shutdown):
        raise
    except Exception:
        log.exception("text check of sensitive pictures failed")
    try:                                       # phrasings for "best picture of a series" (quality.py)
        from . import quality
        with tx(con):
            quality.ensure_text(con)
    except (Cancelled, Shutdown):
        raise
    except Exception:
        log.exception("quality phrasings failed")
    tagged = 0
    try:                                       # automatic tags from the word list (cheap: vectors are there)
        from . import tags
        job.update(force=True, phase=M("worker.phase_tags"))
        tagged = tags.update(con, job)
    except (Cancelled, Shutdown):
        raise
    except Exception:
        log.exception("automatic tags failed")
    analysis.mark_run(con, [p for p in ("clip", "junk", "ocr", "sensitive") if analysis.filter_for(p, job).any])
    job.update(force=True, phase=M("worker.phase_done"), total=len(todo), done=done, errors=errors,
               message=M("worker.classify_done", n=done) + (M("worker.sensitive_checked", n=ocr) if ocr else "")
               + (M("worker.tags_done", n=tagged) if tagged else ""))


def run_thumbs(job: Job) -> None:
    """Rewrite thumbnails of all scanned images in the folder selection from their originals
    and drop their cached previews (button in the settings). Reads the library only."""
    con = job.con
    rows = con.execute(
        "SELECT f.id, f.path, f.sha256, f.orientation, f.size, f.mtime FROM files f "
        "JOIN scope s ON s.folder=f.folder AND s.included=1 "
        "WHERE f.status='present' AND f.sha256 IS NOT NULL ORDER BY f.path").fetchall()
    rows = [r for r in rows if _reachable(r["path"])]
    job.update(force=True, phase=M("worker.phase_thumbs"), total=len(rows), done=0, errors=0)
    done = errors = changed = 0
    t0 = time.time()
    for r in rows:
        job.checkpoint()
        p = abs_path(r["path"])
        try:
            st = p.stat()
            if st.st_size != r["size"] or abs(st.st_mtime - (r["mtime"] or 0)) > 1:
                changed += 1          # content changed outside KoalaSift: the next scan reads it again
            else:
                rel = imaging.write_thumb(str(p), str(settings.thumbs_dir), r["sha256"], r["orientation"])
                sha = r["sha256"]
                (settings.previews_dir / sha[:2] / f"{sha}.webp").unlink(missing_ok=True)
                with tx(con):
                    con.execute("UPDATE files SET thumb=? WHERE id=?", (rel, r["id"]))
        except Exception:
            errors += 1
        done += 1
        job.update(done=done, errors=errors, rate=done / max(0.1, time.time() - t0))
    msg = M("worker.thumbs_done", n=done - errors - changed)
    if errors:
        msg += M("worker.thumbs_errors", n=errors)
    if changed:
        msg += M("worker.thumbs_changed", n=changed)
    job.update(force=True, message=msg)


def run_geonames(job: Job) -> None:
    from . import geo
    geo.download(job)


def run_events(job: Job) -> None:
    """Build the events of the selection (Organize). Reads only the index and EXIF positions."""
    from . import events
    events.build(job.con, job)


def _chained(job: Job) -> bool:
    row = job.con.execute("SELECT params FROM jobs WHERE id=?", (job.id,)).fetchone()
    try:
        return bool(json.loads(row["params"] or "{}").get("chain")) if row else False
    except (TypeError, ValueError):
        return False


def _after_scan(job: Job) -> None:
    """After a finished scan: MQTT event (if set up) and missing CLIP embeddings for the content
    search (only when the model was downloaded; queued as a normal job, nothing else starts)."""
    con = job.con
    res = getattr(job, "result", None) or {}
    try:
        from . import mqtt
        row = con.execute("SELECT params FROM jobs WHERE id=?", (job.id,)).fetchone()
        mqtt.scan_event(con, {"params": row["params"] if row else None}, res.get("new", 0), res.get("moved", 0), res.get("gone", 0))
    except Exception:
        log.exception("MQTT event failed")
    _queue_next(job, "scan")


CHAIN = ["classify", "faces", "videoframes"]


def _chain_wants(con, kind: str, job: Job, chosen: dict | None) -> bool:
    """Does the follow-up job `kind` have work, with the analyses switched on for this run?"""
    from . import analysis, classify
    if kind == "classify":
        clip = analysis.filter_for("clip", job)
        # without a choice in the scan dialog, the setting "compute after a scan" decides
        if not clip.any or not classify.models_present() or (chosen is None and not get_prefs(con).get("search_auto_embed")):
            return False
        from . import sensitive
        ocr = analysis.filter_for("ocr", job)
        return bool(classify.todo(con, clip)) or (ocr.any and sensitive.tesseract_present()
                                                   and bool(sensitive.ocr_todo(con, flt=ocr)))
    if kind == "faces":
        from . import faces
        on = analysis.filter_for("faces", job)
        if not on.any:
            return False
        backend = faces.current_backend(con)
        return faces.models_present(backend) and any(on(t[0]) for t in faces.todo(con, backend))
    if kind == "videoframes":
        from . import videoframes
        on = analysis.filter_for("video", job)
        return on.any and classify.models_present() and any(on(t[1]) for t in videoframes.todo(con))
    return False


def _queue_next(job: Job, after: str) -> None:
    """After a scan (and then after each follow-up job): queue the next analysis job that has
    work - CLIP/text check, faces, video frames - with the switches of this run. Nothing starts
    when another job is waiting."""
    from . import analysis
    con = job.con
    chosen = analysis.job_base(con, job.id)
    start = 0 if after == "scan" else CHAIN.index(after) + 1
    # faces and video frames follow a scan from the scan dialog (with a choice) and the nightly
    # scan; a plain API scan start keeps the behaviour of 0.16 (only the CLIP step)
    row = con.execute("SELECT params FROM jobs WHERE id=?", (job.id,)).fetchone()
    try:
        params0 = json.loads(row["params"] or "{}") if row else {}
    except (TypeError, ValueError):
        params0 = {}
    full = chosen is not None or bool(params0.get("scheduled")) or bool(params0.get("full_chain"))
    try:
        for kind in CHAIN[start:]:
            if kind != "classify" and not full:
                continue
            if not _chain_wants(con, kind, job, chosen):
                continue
            params = {"after_scan": True, "chain": True, "full_chain": full}
            if chosen is not None:
                params["parts"] = chosen
            with tx(con):
                if not con.execute("SELECT 1 FROM jobs WHERE status IN ('queued','running','paused') LIMIT 1").fetchone():
                    now = time.time()
                    con.execute("INSERT INTO jobs(kind, status, params, created_at, updated_at) VALUES(?, 'queued', ?, ?, ?)",
                                (kind, json.dumps(params), now, now))
            return
    except Exception:
        log.exception("queueing the follow-up analysis failed")


def run_learn(job: Job) -> None:
    """Learning detection: train the small models per category from the user's decisions."""
    from . import learn
    learn.run(job.con, job)


def run_tags(job: Job) -> None:
    """Automatic tags: all pictures again after the word list changed, else the missing ones
    (also queued once after an update, when the pictures already have their vectors)."""
    from . import quality, tags
    job.update(force=True, phase=M("worker.phase_tags"))
    try:
        with tx(job.con):
            quality.ensure_text(job.con)
    except (Cancelled, Shutdown):
        raise
    except Exception:
        log.exception("quality phrasings failed")
    n = tags.update(job.con, job)
    job.update(force=True, phase=M("worker.phase_done"), message=M("worker.tags_all_done", n=n))


def _maybe_queue_tags(con) -> None:
    """Queue one "tags" job when CLIP vectors exist but tags are missing or from another word list."""
    from . import classify, tags
    if not classify.models_present():
        return
    missing = con.execute("SELECT 1 FROM ai_scan a WHERE a.emb IS NOT NULL AND NOT EXISTS "
                          "(SELECT 1 FROM file_tags t WHERE t.sha=a.sha) LIMIT 1").fetchone()
    if not missing and get_prefs(con).get("tags_sig") == tags.signature(con):
        return
    with tx(con):
        if con.execute("SELECT 1 FROM jobs WHERE status IN ('queued','running','paused')").fetchone():
            return
        now = time.time()
        con.execute("INSERT INTO jobs(kind, status, params, created_at, updated_at) VALUES('tags','queued','{}',?,?)",
                    (now, now))
    log.info("automatic tags queued (pictures with vectors but without tags)")


def run_videoframes(job: Job) -> None:
    """Video search: CLIP vectors of single frames (videoframes.py), low priority, pausable."""
    from . import analysis, videoframes
    on = analysis.filter_for("video", job)
    if not on.any:
        raise RuntimeError(analysis.refuse_text("video"))
    videoframes.run(job.con, job, on)
    analysis.mark_run(job.con, ["video"])


def run_analysis(job: Job) -> None:
    """Catch up one analysis after it was switched on: only its own step, only for the pictures
    it is missing (params {"part": id})."""
    from . import analysis
    con = job.con
    row = con.execute("SELECT params FROM jobs WHERE id=?", (job.id,)).fetchone()
    pid = (json.loads(row["params"] or "{}") if row else {}).get("part")
    if pid not in analysis.CATCHUP:
        raise RuntimeError(M("analysis.unknown"))
    if not analysis.filter_for(pid, job).any:
        raise RuntimeError(analysis.refuse_text(pid))
    job.update(force=True, phase=M("analysis.phase", name=analysis.name_of(pid)))
    if pid == "similar":
        compute_similar(con, job, analysis.filter_for("similar", job), analysis.filter_for("video", job))
    elif pid == "broken":
        from .broken import run_visual_search
        run_visual_search(job)
    elif pid == "failed":
        backfill_quality(con, job)
    elif pid in ("clip", "junk", "ocr", "sensitive"):
        run_classify(job)             # only what is missing: vectors, then the text check, then tags
    elif pid == "faces":
        run_faces(job)
    elif pid == "video":
        compute_similar(con, job, analysis.filter_for("similar", job), analysis.filter_for("video", job))
        run_videoframes(job)
    elif pid == "places":
        from . import events, geo
        if not geo.present():
            geo.download(job)
        events.build(con, job)
    analysis.mark_run(con, [pid])
    job.update(force=True, phase=M("worker.phase_done"), message=M("analysis.caught_up", name=analysis.name_of(pid)))


RUNNERS = {"analysis": run_analysis, "learn": run_learn, "tags": run_tags, "videoframes": run_videoframes, "geonames": run_geonames, "events": run_events, "thumbs": run_thumbs, "list": run_list, "scan": run_scan, "faces": run_faces, "models": run_models,
           "clipmodels": run_clipmodels, "classify": run_classify}


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    os.umask(0)
    init_db()
    con = get_con()
    try:
        from . import analysis
        analysis.migrate(con)
    except Exception:
        log.exception("analysis switches: migration failed")
    with tx(con):
        con.execute("UPDATE jobs SET status='interrupted', control=NULL, updated_at=? "
                    "WHERE status IN ('running','paused')", (time.time(),))
    signal.signal(signal.SIGTERM, _on_sigterm)
    from .models import open_perms
    open_perms()
    log.info("worker ready, waiting for jobs (only the scheduled scan runs by itself, if switched on)")
    next_check = 0.0
    started = time.time()
    tags_checked = False
    from . import selfbackup
    while True:
        if selfbackup.restart_requested(started):
            log.info("restart requested (restore of a backup): stopping")
            return
        try:
            row = con.execute("SELECT * FROM jobs WHERE status='queued' ORDER BY id LIMIT 1").fetchone()
            if not row:
                if time.time() >= next_check:          # scheduled incremental scan (inbox.py), checked twice a minute
                    next_check = time.time() + 30
                    try:
                        from .inbox import maybe_queue
                        maybe_queue(con)
                    except Exception:
                        log.exception("scheduled scan check failed")
                    if not tags_checked:               # after an update: tags for pictures that already have vectors
                        tags_checked = True
                        try:
                            _maybe_queue_tags(con)
                        except Exception:
                            log.exception("tags check failed")
                    try:                               # nightly backup of KoalaSift's own data
                        selfbackup.maybe_run(con)
                    except Exception:
                        log.exception("nightly backup failed")
                    try:                               # MQTT status (only when switched on; sends only on changes)
                        from . import mqtt
                        mqtt.publish(con)
                    except Exception:
                        log.exception("MQTT status failed")
                    try:                               # statistics: own container numbers, daily snapshot
                        from . import stats
                        stats.heartbeat(con, "worker")
                        stats.snapshot(con)
                    except Exception:
                        log.exception("statistics update failed")
                time.sleep(1.0)
                continue
        except Shutdown:
            log.info("stopped (idle)")
            return
        job = Job(row)
        sources.invalidate()             # a source added a moment ago must be part of this job
        job.update(force=True, status="running", started_at=time.time())
        try:
            try:
                RUNNERS[job.kind](job)
            finally:
                open_perms()             # caches created by libraries during the job stay deletable
            job.update(force=True, status="done", finished_at=time.time())
            if job.kind == "scan":
                _after_scan(job)
            elif job.kind in CHAIN and _chained(job):
                _queue_next(job, job.kind)
        except Cancelled:
            job.update(force=True, status="cancelled", finished_at=time.time(),
                       message=M("worker.cancelled"))
        except Shutdown:
            job.update(force=True, status="interrupted",
                       message=M("worker.interrupted"))
            log.info("stopped during job %s, progress saved", job.id)
            return
        except Exception as e:
            log.exception("job %s failed", job.id)
            job.update(force=True, status="error", finished_at=time.time(), message=_job_error(e))


if __name__ == "__main__":
    main()
