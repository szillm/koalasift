# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Backup of KoalaSift's own data (not of the pictures).

One backup is a file koalasift-backup-YYYYMMDD-HHMMSS[-label].tar.gz with
  index.db, state.db   copied with the SQLite online backup API (consistent while running)
  journal/*.jsonl      the journal of every change to files
  manifest.json        version, time and numbers (entries, albums, persons, decisions)
Settings are part of state.db. Stored credentials stay encrypted exactly as in the database;
the instance secret (data/state/secret.key) is NOT part of the backup, so a backup alone never
reveals them (on a new installation they are entered again, or the secret is copied too).
Thumbnails, previews, models and caches are not saved (they are rebuilt).

Target: the setting selfbackup_dir, else KS_BACKUP_DIR (e.g. /backups with
compose.backup.yaml), else data/backups (inside the data folder - point it at a location that
is itself backed up). Nightly at selfbackup_time (default 03:15, before the scheduled scan).
Retention: the newest backup of each of the last 7 days plus one of each of 4 earlier weeks;
labelled backups (before a reset or restore) the last 5. Only files with the exact name
pattern above are ever deleted.

Restore (page "Diagnose" or `python -m koalasift.selfbackup restore <file>`): a backup of the
current state first, then the databases are replaced page by page (SQLite backup API) and the
journal files written back; app and worker restart afterwards.
"""
from __future__ import annotations

import datetime as dt
import io
import json
import logging
import os
import re
import shutil
import sqlite3
import tarfile
import tempfile
import threading
import time
from pathlib import Path

from .config import settings
from .db import get_con, get_prefs, set_prefs
from .i18n import M

log = logging.getLogger("koalasift.selfbackup")
NAME_RE = re.compile(r"^koalasift-backup-(\d{8})-(\d{6})(?:-([a-z][a-z0-9-]{0,30}))?\.tar\.gz$")
MEMBERS_RE = re.compile(r"^(index\.db|state\.db|manifest\.json|journal/[A-Za-z0-9._-]+\.jsonl)$")
KEEP_DAILY, KEEP_WEEKLY, KEEP_LABELLED = 7, 4, 5
_lock = threading.Lock()


class BackupError(ValueError):
    pass


def target_dir(prefs: dict | None = None) -> Path:
    prefs = prefs if prefs is not None else get_prefs()
    d = (prefs.get("selfbackup_dir") or "").strip() or os.environ.get("KS_BACKUP_DIR", "").strip()
    return Path(d) if d else settings.data_dir / "backups"


def allowed_bases() -> list[str]:
    """Where backups may go: data/backups, KS_BACKUP_DIR (e.g. /backups from compose.backup.yaml)
    and the allowed areas for drives (KS_ALLOWED_ROOTS) - never a picture source or system folder."""
    out = [os.path.realpath(settings.data_dir / "backups")]
    env = os.environ.get("KS_BACKUP_DIR", "").strip()
    if env.startswith("/"):
        out.append(os.path.realpath(env))
    try:
        from . import sources
        lib_root = os.path.realpath(str(settings.library_root))
        out += [r for r in sources.allowed_roots() if r != lib_root]
    except Exception:                                # noqa: BLE001
        pass
    return list(dict.fromkeys(out))


def _inside(p: str, root: str) -> bool:
    return p == root or p.startswith(root.rstrip("/") + "/")


def check_dir(path: str) -> str:
    """A target chosen in the settings: an absolute folder below one of allowed_bases(), not inside
    a picture source; it is created if needed and must be writable."""
    p = (path or "").strip()
    if not p:
        return ""
    if not p.startswith("/") or ".." in Path(p).parts:
        raise BackupError(M("selfbackup.bad_dir"))
    real = os.path.realpath(p)
    bases = allowed_bases()
    if not any(_inside(real, b) for b in bases):
        raise BackupError(M("selfbackup.dir_outside", roots=", ".join(bases)))
    try:
        from . import sources
        for lib in sources.libraries():
            if _inside(real, os.path.realpath(str(lib.root))):
                raise BackupError(M("selfbackup.dir_in_source", name=lib.name))
    except BackupError:
        raise
    except Exception:                                # noqa: BLE001
        pass
    try:
        Path(real).mkdir(parents=True, exist_ok=True)
        probe = Path(real) / ".koalasift-write-test"
        probe.write_bytes(b"")
        probe.unlink()
    except OSError as e:
        raise BackupError(M("selfbackup.dir_not_writable", error=e.strerror or str(e))) from None
    return real.rstrip("/") or "/"


def _counts(db_index: Path, db_state: Path) -> dict:
    out = {}
    try:
        con = sqlite3.connect(f"file:{db_index}?mode=ro", uri=True)
        out["files"] = con.execute("SELECT COUNT(*) FROM files WHERE status='present'").fetchone()[0]
        con.close()
    except sqlite3.Error:
        out["files"] = None
    try:
        con = sqlite3.connect(f"file:{db_state}?mode=ro", uri=True)
        for key, sql in (("albums", "SELECT COUNT(*) FROM albums"), ("persons", "SELECT COUNT(*) FROM persons"),
                         ("decisions", "SELECT (SELECT COUNT(*) FROM review_bin) + (SELECT COUNT(*) FROM file_flags)"),
                         ("actions", "SELECT COUNT(*) FROM actions")):
            try:
                out[key] = con.execute(sql).fetchone()[0]
            except sqlite3.Error:
                out[key] = None
        con.close()
    except sqlite3.Error:
        pass
    return out


def _copy_db(src: Path, dst: Path) -> None:
    s = sqlite3.connect(str(src), timeout=60)
    d = sqlite3.connect(str(dst))
    try:
        s.backup(d)
    finally:
        d.close()
        s.close()


def create(con=None, label: str = "", target: Path | None = None) -> dict:
    """Write one backup; returns its info. Raises BackupError."""
    from .version import VERSION
    prefs = get_prefs(con or get_con())
    tgt = target or target_dir(prefs)
    if label and not re.fullmatch(r"[a-z][a-z0-9-]{0,30}", label):
        raise BackupError("label")
    with _lock:
        try:
            tgt.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            raise BackupError(M("selfbackup.dir_not_writable", error=e.strerror or str(e))) from None
        now = dt.datetime.now()
        name = f"koalasift-backup-{now:%Y%m%d-%H%M%S}" + (f"-{label}" if label else "") + ".tar.gz"
        i = 1
        while (tgt / name).exists():                 # two in the same second
            now += dt.timedelta(seconds=1)
            name = f"koalasift-backup-{now:%Y%m%d-%H%M%S}" + (f"-{label}" if label else "") + ".tar.gz"
            i += 1
        tmp = Path(tempfile.mkdtemp(prefix="ksbk-", dir=str(settings.data_dir / "cache") if (settings.data_dir / "cache").is_dir() else None))
        try:
            _copy_db(settings.index_dir / "index.db", tmp / "index.db")
            _copy_db(settings.state_dir / "state.db", tmp / "state.db")
            manifest = {"app": "koalasift", "version": VERSION, "created": now.timestamp(), "label": label,
                        "counts": _counts(tmp / "index.db", tmp / "state.db")}
            part = tgt / (name + ".part")
            with tarfile.open(part, "w:gz", compresslevel=6) as tf:
                data = json.dumps(manifest, indent=1).encode()
                ti = tarfile.TarInfo("manifest.json")
                ti.size, ti.mtime = len(data), int(now.timestamp())
                tf.addfile(ti, io.BytesIO(data))
                tf.add(tmp / "index.db", "index.db")
                tf.add(tmp / "state.db", "state.db")
                jd = settings.journal_dir
                if jd.is_dir():
                    for f in sorted(jd.glob("*.jsonl")):
                        tf.add(f, f"journal/{f.name}")
            os.replace(part, tgt / name)
        except OSError as e:
            try:
                (tgt / (name + ".part")).unlink()
            except OSError:
                pass
            raise BackupError(M("selfbackup.write_failed", error=e.strerror or str(e))) from None
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        size = (tgt / name).stat().st_size
    set_prefs({"selfbackup_last": now.timestamp(), "selfbackup_last_error": ""}, con)
    log.info("backup written: %s (%d bytes)", name, size)
    if not label:
        prune(tgt)
    return {"name": name, "size": size, "created": now.timestamp(), "label": label, "counts": manifest["counts"],
            "version": VERSION}


def _parse(name: str) -> tuple[dt.datetime, str] | None:
    m = NAME_RE.match(name)
    if not m:
        return None
    try:
        return dt.datetime.strptime(m.group(1) + m.group(2), "%Y%m%d%H%M%S"), m.group(3) or ""
    except ValueError:
        return None


def listing(target: Path | None = None, manifests: bool = True) -> list[dict]:
    tgt = target or target_dir()
    out = []
    try:
        names = os.listdir(tgt)
    except OSError:
        return []
    for n in names:
        p = _parse(n)
        if not p:
            continue
        item = {"name": n, "created": p[0].timestamp(), "label": p[1]}
        try:
            item["size"] = (tgt / n).stat().st_size
        except OSError:
            continue
        if manifests:
            item.update(read_manifest(tgt / n))
        out.append(item)
    out.sort(key=lambda x: -x["created"])
    return out


def read_manifest(path: Path) -> dict:
    try:
        with tarfile.open(path, "r:gz") as tf:
            m = tf.extractfile("manifest.json")
            d = json.loads(m.read(100_000)) if m else {}
        return {"version": d.get("version"), "counts": d.get("counts") or {}}
    except (OSError, tarfile.TarError, KeyError, ValueError):
        return {"version": None, "counts": {}, "broken": True}


def prune(target: Path | None = None, now: dt.datetime | None = None) -> list[str]:
    """Delete old backups by the retention rule; only names matching NAME_RE are touched."""
    tgt = target or target_dir()
    items = listing(tgt, manifests=False)
    auto = [i for i in items if not i["label"]]
    labelled = [i for i in items if i["label"]]
    keep: set[str] = set()
    days: dict[str, str] = {}
    for i in auto:                                   # newest first
        d = dt.datetime.fromtimestamp(i["created"]).strftime("%Y-%m-%d")
        if d not in days and len(days) < KEEP_DAILY:
            days[d] = i["name"]
    keep |= set(days.values())
    oldest_day = min(days) if days else None
    weeks: dict[str, str] = {}
    for i in auto:
        t = dt.datetime.fromtimestamp(i["created"])
        if oldest_day and t.strftime("%Y-%m-%d") >= oldest_day:
            continue
        w = "%d-%02d" % t.isocalendar()[:2]
        if w not in weeks and len(weeks) < KEEP_WEEKLY:
            weeks[w] = i["name"]
    keep |= set(weeks.values())
    keep |= {i["name"] for i in labelled[:KEEP_LABELLED]}
    removed = []
    for i in items:
        if i["name"] not in keep and NAME_RE.match(i["name"]):
            try:
                (tgt / i["name"]).unlink()
                removed.append(i["name"])
            except OSError:
                pass
    if removed:
        log.info("old backups removed: %d", len(removed))
    return removed


def status(con=None) -> dict:
    con = con or get_con()
    p = get_prefs(con)
    last = p.get("selfbackup_last") or None
    tgt = target_dir(p)
    return {"on": bool(p.get("selfbackup_on")), "time": p.get("selfbackup_time"), "dir": str(tgt),
            "dir_is_default": not (p.get("selfbackup_dir") or os.environ.get("KS_BACKUP_DIR")),
            "last": last, "age_days": round((time.time() - last) / 86400, 2) if last else None,
            "error": p.get("selfbackup_last_error") or ""}


# ---------------------------------------------------------------- schedule (worker)
def due(prefs: dict, now: float | None = None) -> bool:
    from .inbox import parse_time
    if not prefs.get("selfbackup_on"):
        return False
    hm = parse_time(prefs.get("selfbackup_time") or "")
    if not hm:
        return False
    lt = time.localtime(now if now is not None else time.time())
    if prefs.get("selfbackup_day") == time.strftime("%Y-%m-%d", lt):
        return False
    return (lt.tm_hour, lt.tm_min) >= hm


def maybe_run(con) -> dict | None:
    prefs = get_prefs(con)
    if not due(prefs):
        return None
    set_prefs({"selfbackup_day": time.strftime("%Y-%m-%d")}, con)
    try:
        return create(con)
    except BackupError as e:
        set_prefs({"selfbackup_last_error": str(e)}, con)
        log.warning("nightly backup failed: %s", e)
        return None


def arm(prefs: dict, now: float | None = None) -> dict:
    """Like the scheduled scan: switching it on after today's time waits for the next night."""
    from .inbox import parse_time
    hm = parse_time(prefs.get("selfbackup_time") or "")
    lt = time.localtime(now if now is not None else time.time())
    if not prefs.get("selfbackup_on") or not hm:
        return {}
    return {"selfbackup_day": time.strftime("%Y-%m-%d", lt) if (lt.tm_hour, lt.tm_min) >= hm else ""}


# ---------------------------------------------------------------- restore
def _open_checked(path: Path) -> tarfile.TarFile:
    tf = tarfile.open(path, "r:gz")
    for m in tf.getmembers():
        if not m.isfile() or not MEMBERS_RE.match(m.name):
            tf.close()
            raise BackupError(M("selfbackup.bad_file"))
    names = set(tf.getnames())
    if not {"index.db", "state.db", "manifest.json"} <= names:
        tf.close()
        raise BackupError(M("selfbackup.bad_file"))
    return tf


def resolve(name: str, target: Path | None = None) -> Path:
    if not NAME_RE.match(name or ""):
        raise BackupError(M("selfbackup.not_found"))
    p = (target or target_dir()) / name
    if not p.is_file():
        raise BackupError(M("selfbackup.not_found"))
    return p


def preview(name: str) -> dict:
    p = resolve(name)
    with _open_checked(p) as tf:
        man = json.loads(tf.extractfile("manifest.json").read(100_000))
    cur = _counts(settings.index_dir / "index.db", settings.state_dir / "state.db")
    return {"name": name, "created": man.get("created"), "version": man.get("version"), "counts": man.get("counts") or {},
            "current": cur}


def restore(name: str, con=None) -> dict:
    """Replace the databases by the backup (a backup of the current state is written first).
    The caller restarts app and worker afterwards."""
    con = con or get_con()
    p = resolve(name)
    if con.execute("SELECT 1 FROM jobs WHERE status IN ('running','paused') LIMIT 1").fetchone():
        raise BackupError(M("selfbackup.job_running"))
    before = create(con, label="pre-restore")
    tmp = Path(tempfile.mkdtemp(prefix="ksrs-"))
    try:
        with _open_checked(p) as tf:
            for m in tf.getmembers():
                dst = tmp / m.name
                dst.parent.mkdir(parents=True, exist_ok=True)
                with tf.extractfile(m) as src, open(dst, "wb") as out:
                    shutil.copyfileobj(src, out)
        for db in ("index.db", "state.db"):
            chk = sqlite3.connect(str(tmp / db))
            ok = chk.execute("PRAGMA integrity_check").fetchone()[0]
            chk.close()
            if ok != "ok":
                raise BackupError(M("selfbackup.bad_file"))
        with _lock:
            _copy_db(tmp / "index.db", settings.index_dir / "index.db")
            _copy_db(tmp / "state.db", settings.state_dir / "state.db")
            jd = tmp / "journal"
            if jd.is_dir():
                settings.journal_dir.mkdir(parents=True, exist_ok=True)
                for f in jd.glob("*.jsonl"):        # append-only: a journal file that exists here is the
                    if not (settings.journal_dir / f.name).exists():   # same or longer - never shortened
                        shutil.copyfile(f, settings.journal_dir / f.name)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    log.info("restored from %s (current state saved as %s)", name, before["name"])
    request_restart()
    return {"restored": name, "saved_before": before["name"]}


RESTART_FLAG = "restart.request"


def request_restart() -> None:
    """App and worker end themselves (the container restart policy starts them again)."""
    try:
        (settings.data_dir / RESTART_FLAG).write_text(str(time.time()))
    except OSError:
        pass


def restart_requested(since: float) -> bool:
    try:
        return float((settings.data_dir / RESTART_FLAG).read_text() or 0) > since
    except (OSError, ValueError):
        return False


def main(argv: list[str]) -> int:
    import sys
    from .db import init_db
    init_db()
    if not argv or argv[0] not in ("list", "create", "restore"):
        print("usage: python -m koalasift.selfbackup list | create | restore <file> [--yes]")
        return 2
    if argv[0] == "list":
        for i in listing():
            c = i.get("counts") or {}
            print(f"{i['name']}  {i['size'] / 1e6:.1f} MB  files={c.get('files')} albums={c.get('albums')} persons={c.get('persons')}")
        return 0
    if argv[0] == "create":
        print(create()["name"])
        return 0
    if len(argv) < 2:
        print("restore: file name missing")
        return 2
    pv = preview(argv[1])
    print(json.dumps(pv, indent=1))
    if "--yes" not in argv:
        print("add --yes to restore this state (the current state is saved first); restart the containers afterwards")
        return 1
    r = restore(argv[1])
    print("restored; current state saved as", r["saved_before"], "- restart the containers now")
    sys.stdout.flush()
    return 0


if __name__ == "__main__":
    import sys
    raise SystemExit(main(sys.argv[1:]))
