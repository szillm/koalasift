# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Page "Diagnose": rights, free space, processes, models, database checks, connections to the
internet, and a report that can be copied into a bug report.

The report is anonymised: source names and paths become "source 1", "target 2", user and host
names are left out, no secret of any kind is included (passwords are never read here).
"""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
import sys
import time

from .config import settings
from .db import get_con, get_prefs


def _rights(path: str, need_write: bool) -> dict:
    out = {"exists": False, "read": False, "write": False, "free": None, "uid": None, "gid": None}
    try:
        st = os.stat(path)
    except OSError as e:
        out["error"] = e.strerror or type(e).__name__
        return out
    out.update(exists=True, uid=st.st_uid, gid=st.st_gid, read=os.access(path, os.R_OK | os.X_OK),
               write=os.access(path, os.W_OK))
    try:
        out["free"] = shutil.disk_usage(path).free
    except OSError:
        pass
    out["ok"] = out["read"] and (out["write"] or not need_write)
    return out


def sources_check(con=None) -> list[dict]:
    from . import sources
    from .paths import is_preserved
    out = []
    for k, lib in enumerate(sources.libraries(con), 1):
        need_write = not is_preserved(lib) and lib.kind != "webdav"
        r = _rights(str(lib.root), need_write)
        r.update(n=k, id=lib.sid, name=lib.name, kind=lib.kind, mode="preserve" if is_preserved(lib) else "cleanup",
                 online=sources.online(lib), need_write=need_write)
        out.append(r)
    return out


def targets_check(con=None) -> list[dict]:
    from . import album_export, library, selfbackup
    con = con or get_con()
    out = []
    try:
        cfg = album_export.config(con)
        if cfg.get("path") and cfg.get("target", "folder") == "folder":
            out.append({"kind": "album_export", **_rights(cfg["path"], True)})
    except Exception:
        pass
    try:
        lib = library.get(con)
        if lib:
            out.append({"kind": "library", **_rights(lib["path"], True)})
    except Exception:
        pass
    d = selfbackup.target_dir(get_prefs(con))
    probe = str(d)
    while not os.path.exists(probe) and probe not in ("/", ""):
        probe = os.path.dirname(probe)
    out.append({"kind": "selfbackup", **_rights(probe, True)})
    for n, t in enumerate(out, 1):
        t["n"] = n
    return out


def processes(con=None) -> dict:
    con = con or get_con()
    r = con.execute("SELECT at FROM heartbeat WHERE name='worker'").fetchone()
    wk = r["at"] if r else None
    job = con.execute("SELECT kind, status, phase FROM jobs WHERE status IN ('queued','running','paused') ORDER BY id LIMIT 1").fetchone()
    return {"app": {"ok": True, "pid": os.getpid(), "uid": os.getuid(), "gid": os.getgid()},
            "worker": {"ok": bool(wk and time.time() - wk < 180), "last_seen": wk},
            "job": dict(job) if job else None}


def models_check() -> list[dict]:
    from . import models
    return [{"key": m["key"], "present": m.get("present"), "bytes": m.get("bytes")} for m in models.listing()]


def integrity(con=None, full: bool = False) -> dict:
    """PRAGMA quick_check (full: integrity_check) of both databases; read only."""
    out = {}
    for name, path in (("index", settings.index_dir / "index.db"), ("state", settings.state_dir / "state.db")):
        t0 = time.time()
        try:
            c = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=30)
            rows = [r[0] for r in c.execute("PRAGMA integrity_check" if full else "PRAGMA quick_check").fetchmany(20)]
            c.close()
            out[name] = {"ok": rows == ["ok"], "result": "ok" if rows == ["ok"] else "errors", "problems": 0 if rows == ["ok"] else len(rows),
                         "seconds": round(time.time() - t0, 2)}
        except sqlite3.Error as e:
            out[name] = {"ok": False, "result": type(e).__name__, "problems": None, "seconds": round(time.time() - t0, 2)}
    out["full"] = full
    out["at"] = time.time()
    return out


def last_scan(con=None) -> dict:
    con = con or get_con()
    r = con.execute("SELECT status, finished_at FROM jobs WHERE kind='scan' AND finished_at IS NOT NULL ORDER BY id DESC LIMIT 1").fetchone()
    if not r:
        return {"at": None, "age_days": None, "status": None}
    return {"at": r["finished_at"], "age_days": round((time.time() - r["finished_at"]) / 86400, 2), "status": r["status"]}


def connections(con=None) -> list[dict]:
    """Every connection KoalaSift can make to another computer, with its switch and state."""
    from . import backup, mapview, mqtt, sources
    con = con or get_con()
    p = get_prefs(con)
    m = mapview.config(con)
    mq = mqtt.config(con)
    dav = [lib for lib in sources.libraries(con) if lib.kind == "webdav"]
    out = [
        {"key": "update_check", "host": "api.github.com", "on": p.get("update_check") == "on", "switch": "settings",
         "when": "daily", "error": p.get("update_error") or ""},
        {"key": "map", "host": m["host"], "on": m["on"], "switch": "map", "when": "map_open",
         "last": m["last_net"]},
        {"key": "webdav_sources", "host": None, "on": bool(dav), "count": len(dav), "switch": "sources", "when": "scan"},
        {"key": "webdav_export", "host": None, "on": bool(p.get("album_export_webdav")), "switch": "albums", "when": "export"},
        {"key": "mqtt", "host": None, "on": mq["on"], "switch": "settings", "when": "status",
         "error": p.get("mqtt_last_error") or "", "last": p.get("mqtt_last_ok") or None},
        {"key": "backup_api", "host": None, "on": backup.config(con)["kind"] == "api", "switch": "settings", "when": "actions"},
        {"key": "models", "host": "huggingface.co / github.com / download.geonames.org", "on": False, "switch": "button",
         "when": "button"},
    ]
    return out


def collect(con=None) -> dict:
    from . import backup, selfbackup
    from .version import VERSION
    con = con or get_con()
    bs = {}
    try:
        bs = backup.status(con)
    except Exception:
        pass
    return {"version": VERSION, "python": sys.version.split()[0], "sources": sources_check(con), "targets": targets_check(con),
            "processes": processes(con), "models": models_check(), "integrity": integrity(con, full=False),
            "last_scan": last_scan(con), "selfbackup": selfbackup.status(con),
            "backup": {"configured": bs.get("configured"), "age_days": bs.get("age_days"), "stale": bs.get("stale")},
            "connections": connections(con), "puid": os.environ.get("KS_FILE_UID"), "pgid": os.environ.get("KS_FILE_GID"),
            "read_only_worker": os.environ.get("KS_READ_ONLY")}


def _gb(b) -> str:
    return "?" if b is None else f"{b / 1e9:.1f} GB"


def report(con=None) -> str:
    """Plain text for a bug report: no names, paths, hosts or secrets."""
    d = collect(con)
    lines = [f"KoalaSift {d['version']} · Python {d['python']} · app uid/gid {d['processes']['app']['uid']}/{d['processes']['app']['gid']}"
             f" · PUID/PGID {d['puid']}/{d['pgid']}"]
    lines.append(f"worker: {'ok' if d['processes']['worker']['ok'] else 'not seen'}"
                 + (f" · job {d['processes']['job']['kind']} {d['processes']['job']['status']}" if d["processes"]["job"] else ""))
    for s in d["sources"]:
        lines.append(f"source {s['n']} ({s['kind']}, {s['mode']}): online={s['online']} exists={s['exists']} read={s['read']} "
                     f"write={s['write']} (needed={s['need_write']}) owner={s['uid']}:{s['gid']} free={_gb(s['free'])}")
    for t in d["targets"]:
        lines.append(f"target {t['n']} ({t['kind']}): exists={t['exists']} write={t['write']} owner={t['uid']}:{t['gid']} free={_gb(t['free'])}")
    lines.append("models: " + ", ".join(f"{m['key']}={'yes' if m['present'] else 'no'}" for m in d["models"]))
    i = d["integrity"]
    lines.append(f"databases (quick check): index={i['index']['result']} state={i['state']['result']}")
    ls = d["last_scan"]
    lines.append(f"last scan: {ls['status'] or '-'}, {ls['age_days'] if ls['age_days'] is not None else '-'} days ago")
    sb = d["selfbackup"]
    lines.append(f"own data backup: on={sb['on']} at {sb['time']} default_folder={sb['dir_is_default']} "
                 f"last={sb['age_days'] if sb['age_days'] is not None else '-'} days ago" + (" error" if sb["error"] else ""))
    b = d["backup"]
    lines.append(f"backup warning: configured={bool(b.get('configured'))} age_days={b.get('age_days')}")
    lines.append("connections: " + ", ".join(f"{c['key']}={'on' if c['on'] else 'off'}" for c in d["connections"]))
    return "\n".join(lines)


def to_json(con=None) -> str:
    return json.dumps(collect(con), default=str)
