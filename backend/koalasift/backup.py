# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Warning before big actions without a recent backup (optional, never blocking).

Set up in the settings, either
  * "api": the full address of the status endpoint of a backup service's REST API that lists
    its runs as JSON (POST with {"selector": {}}, optional login, stored encrypted); the newest
    successful backup run counts, or
  * "path": a file or folder whose modification time (or that of its newest direct entry) counts
    as the time of the last backup (e.g. a marker file the backup tool touches).
Before applying the basket, "replace" and writing dates into originals the UI asks for the
status and adds a warning when the last backup is older than backup_days (default 2). Without
a setup there is no warning.
"""
from __future__ import annotations

import base64
import json
import os
import time
import urllib.request

from . import secretbox
from .db import get_con, get_prefs, set_prefs, tx

_cache: dict = {"at": 0.0, "key": None, "val": None}


def _cred(con, key: str) -> dict:
    r = con.execute("SELECT user, blob FROM st.credentials WHERE key=?", (key,)).fetchone()
    return {"user": r["user"] or "", "password": secretbox.decrypt(r["blob"] or "")} if r else {"user": "", "password": ""}


def save_cred(con, key: str, user: str | None, password: str | None) -> None:
    """Store a login; password None keeps the stored one, "" removes it."""
    with tx(con):
        old = con.execute("SELECT user, blob FROM st.credentials WHERE key=?", (key,)).fetchone()
        u = (user if user is not None else (old["user"] if old else "")) or ""
        b = secretbox.encrypt(password) if password else ("" if password == "" else (old["blob"] if old else ""))
        con.execute("INSERT INTO st.credentials(key, user, blob, at) VALUES(?,?,?,?) "
                    "ON CONFLICT(key) DO UPDATE SET user=excluded.user, blob=excluded.blob, at=excluded.at",
                    (key, u, b, time.time()))


def config(con=None) -> dict:
    con = con or get_con()
    p = get_prefs(con)
    r = con.execute("SELECT user, blob FROM st.credentials WHERE key='backup'").fetchone()
    return {"kind": p.get("backup_kind") or "", "url": p.get("backup_url") or "", "path": p.get("backup_path") or "",
            "days": p.get("backup_days"), "user": (r["user"] if r else "") or "",
            "has_password": bool(r and secretbox.is_set(r["blob"] or ""))}


def save(body: dict, con=None) -> dict:
    con = con or get_con()
    vals = {}
    if "kind" in body:
        kind = str(body.get("kind") or "")
        if kind not in ("", "api", "path"):
            raise ValueError("kind")
        vals["backup_kind"] = kind
    if "url" in body:
        u = str(body.get("url") or "").strip().rstrip("/")
        if u and not u.startswith(("http://", "https://")):
            raise ValueError("url")
        vals["backup_url"] = u
    if "path" in body:
        vals["backup_path"] = str(body.get("path") or "").strip()
    if "days" in body:
        vals["backup_days"] = max(0.5, min(365.0, float(body.get("days") or 2)))
    set_prefs(vals, con)
    if "user" in body or "password" in body:
        save_cred(con, "backup", body.get("user"), body.get("password"))
    _cache["at"] = 0
    return config(con)


def _runs(data) -> list:
    """The list of runs in the answer: the answer itself or its first list value."""
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        return next((v for v in data.values() if isinstance(v, list)), [])
    return []


def _run_time(op: dict) -> float | None:
    for k in ("unixTimeEndMs", "unixTimeStartMs"):
        try:
            return int(op[k]) / 1000.0
        except (KeyError, TypeError, ValueError):
            pass
    return None


def _api_last(url: str, user: str, password: str) -> float | None:
    """Newest successful backup run: status contains SUCCESS; when the runs carry a type
    (keys "operation..."), only backup runs count, not e.g. clean-ups of the repository."""
    req = urllib.request.Request(url, data=json.dumps({"selector": {}}).encode(),
                                 method="POST", headers={"Content-Type": "application/json"})
    if user or password:
        req.add_header("Authorization", "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode())
    with urllib.request.urlopen(req, timeout=8) as r:
        data = json.loads(r.read(20_000_000) or b"{}")
    best = None
    for op in _runs(data):
        if not isinstance(op, dict) or "SUCCESS" not in str(op.get("status", "")).upper():
            continue
        typed = [k for k in op if k.startswith("operation") and k != "operationId"]
        if typed and "operationBackup" not in typed:
            continue
        t = _run_time(op)
        if t is not None:
            best = t if best is None or t > best else best
    return best


def _path_last(path: str) -> float | None:
    try:
        st = os.stat(path)
    except OSError:
        return None
    t = st.st_mtime
    if os.path.isdir(path):
        try:
            for e in os.scandir(path):
                try:
                    t = max(t, e.stat(follow_symlinks=False).st_mtime)
                except OSError:
                    pass
        except OSError:
            pass
    return t


def status(con=None, force: bool = False) -> dict:
    con = con or get_con()
    c = config(con)
    out = {"configured": bool(c["kind"]), "kind": c["kind"], "days": c["days"], "last": None, "age_days": None,
           "stale": False, "error": ""}
    if not c["kind"]:
        return out
    key = json.dumps(c, sort_keys=True)
    if not force and _cache["key"] == key and time.time() - _cache["at"] < 60:
        return dict(_cache["val"])
    try:
        if c["kind"] == "api":
            if not c["url"]:
                raise ValueError("url")
            cred = _cred(con, "backup")
            last = _api_last(c["url"], cred["user"], cred["password"])
        else:
            if not c["path"]:
                raise ValueError("path")
            last = _path_last(c["path"])
            if last is None:
                out["error"] = "not_found"
        out["last"] = last
        if last is not None:
            out["age_days"] = round((time.time() - last) / 86400, 2)
        # no successful backup found counts as old
        out["stale"] = last is None or out["age_days"] > float(c["days"] or 2)
    except Exception as e:
        out["error"] = e.__class__.__name__
        out["stale"] = True
    _cache.update(at=time.time(), key=key, val=dict(out))
    return out
