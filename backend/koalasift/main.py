# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""FastAPI application: JSON API, image delivery, static frontend."""
from __future__ import annotations

import csv
import datetime as dt
import io
import json
import logging
import os
import posixpath
import threading
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from fastapi import Body, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from . import access, actions, albums, auth, i18n, bins, broken, classify, dupes, events, faces, geo, imaging, learn, models, cleanup_view, occ, organize, review_state, sources, suggest
import functools
from .catalog import Row, cache_slot, get_catalog, public
from .config import DEFAULT_PREFS, settings
from .db import get_con, get_prefs, init_db, set_prefs, tx
from .i18n import M, render, tr
from .paths import PathError, abs_path, norm_rel
from .scope import import_preselection, recompute_scope, set_mode_subtree, set_rule
from .version import VERSION

log = logging.getLogger("koalasift")
FRONTEND = Path(os.environ.get("KS_FRONTEND_DIR", "/app/frontend"))
COOKIE = "ks_session"

app = FastAPI(title="KoalaSift", version=VERSION, docs_url=None, redoc_url=None, openapi_url=None)


@app.on_event("startup")
def _startup() -> None:
    os.umask(0)  # data/ must stay deletable by the host user; library modes are set explicitly
    init_db()
    import_preselection()
    recompute_scope()
    try:                                  # switches per analysis, set once (0.17)
        from . import analysis
        analysis.migrate()
    except Exception:
        log.exception("analysis switches: migration failed")
    threading.Thread(target=_housekeeping, daemon=True, name="housekeeping").start()
    auth.signer()  # creates data/state/secret.key on first start
    from . import inbox
    inbox.ensure_baseline()
    if auth.setup_needed():
        log.warning("no user yet - the setup page is open until a user is created")


def _housekeeping() -> None:
    """Hourly, in the app (the worker reads the sources only): move replaced originals of 0.17
    previews out of data/replaced, retention of replaced originals, automatic emptying of the
    cleanup folders. Each step is skipped in the dry run where it would delete something."""
    from . import cleanup_loc, replaced
    time.sleep(20)
    while True:
        if not settings.read_only:
            for name, fn in (("migration of replaced originals", replaced.migrate),
                             ("retention of replaced originals", replaced.expire),
                             ("automatic emptying of the cleanup folders", cleanup_loc.expire)):
                try:
                    fn()
                except Exception:
                    log.exception("%s failed", name)
        time.sleep(3600)


# ---------------------------------------------------------------- auth
PUBLIC_PATHS = {"/api/login", "/api/health", "/api/setup"}


def _client_ip(request: Request) -> str:
    # with KS_TRUSTED_PROXIES set, uvicorn already replaced this by the X-Forwarded-For client
    return request.client.host if request.client else "?"


def _set_session(request: Request, response: Response, data: dict) -> None:
    # request.url.scheme honours X-Forwarded-Proto from trusted proxies only
    response.set_cookie(COOKIE, auth.make_token(data), httponly=True, samesite="strict",
                        secure=request.url.scheme == "https",
                        max_age=settings.session_hours * 3600, path="/")


def filtered(*keys: str):
    """Endpoint decorator: with ?src=<prefix> only entries of that source are returned, with
    ?media=image|video only photos or videos (keys = the lists in the result; 'total' follows
    the first one). media_counts: number per type before the media filter (all lists together)."""
    def deco(fn):
        @functools.wraps(fn)
        def wrapper(*a, **kw):
            res = fn(*a, **kw)
            if not isinstance(res, dict):
                return res
            lists = [k for k in keys if isinstance(res.get(k), list)]
            if sources.SRC.get() is not None:
                for k in lists:
                    res[k] = [x for x in res[k] if sources.in_filter(x.get("path", ""))]
            res["media_counts"] = sources.media_counts([x for k in lists for x in res[k]])
            if sources.MEDIA.get() is not None:
                for k in lists:
                    res[k] = [x for x in res[k] if sources.media_ok(x)]
            if (sources.SRC.get() is not None or sources.MEDIA.get() is not None) and "total" in res and keys[0] in lists:
                res["total"] = len(res[keys[0]])
            return res
        return wrapper
    return deco


# image requests (many per page) do not need the saved language
_NO_PREFS_PATHS = ("/assets/", "/api/thumb/", "/api/preview/", "/api/original/", "/api/face/",
                   "/api/cleanup/img")


def _saved_language() -> str:
    """The language chosen in the settings ("" = automatic)."""
    try:
        return str(get_prefs().get("language") or "")
    except Exception:       # before setup / first start the database may be empty
        return ""


@app.middleware("http")
async def auth_mw(request: Request, call_next):
    path = request.url.path
    src = request.query_params.get("src")
    sources.SRC.set(src if src is not None and src != "*" else None)
    media = request.query_params.get("media")
    sources.MEDIA.set(media if media in ("image", "video") else None)
    i18n.LANG.set(i18n.pick(request.headers.get("accept-language"),
                            None if path.startswith(_NO_PREFS_PATHS) else _saved_language()))
    if path.startswith("/api/"):
        # custom header on every state-changing call (incl. login/setup): forces a CORS preflight
        if request.method not in ("GET", "HEAD") and request.headers.get("x-koalasift") != "1":
            return JSONResponse({"detail": "missing header"}, status_code=403)
        if path not in PUBLIC_PATHS and not auth.session_user(request.cookies.get(COOKIE)):
            return JSONResponse({"detail": "login required",
                                 "setup": auth.setup_needed()}, status_code=401)
    resp = await call_next(request)
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("Referrer-Policy", "no-referrer")
    resp.headers.setdefault("X-Frame-Options", "DENY")
    if path.startswith("/api/"):
        resp.headers.setdefault("Cache-Control", "no-store")
    return resp


@app.get("/api/setup")
def setup_status():
    return {"needed": auth.setup_needed(), "min_password": auth.MIN_PASSWORD}


@app.post("/api/setup")
def setup(request: Request, response: Response, body: dict = Body(...)):
    """First-run setup; only available while no user exists."""
    if not auth.setup_needed():
        raise HTTPException(404, tr("main.setup_already_done"))
    try:
        data = auth.create_user(str(body.get("username", "")), str(body.get("password", "")),
                                str(body.get("password2", "")))
    except FileExistsError:
        raise HTTPException(404, tr("main.setup_already_done"))
    except ValueError as e:
        raise HTTPException(400, str(e))
    log.info("setup: user %r created from %s", data["username"], _client_ip(request))
    # a new installation: the scheduled incremental scan is on (existing installations keep it off)
    from . import inbox
    set_prefs({"auto_scan": True})
    set_prefs(inbox.arm(get_prefs()))           # first run at the next 03:30, not right away
    _set_session(request, response, data)
    return {"ok": True, "user": data["username"]}


@app.post("/api/login")
def login(request: Request, response: Response, body: dict = Body(...)):
    ip = _client_ip(request)
    wait = auth.throttle.blocked(ip)
    if wait:
        raise HTTPException(429, tr("main.too_many_attempts", n=max(1, round(wait / 60))))
    if auth.setup_needed():
        raise HTTPException(409, tr("main.no_user_yet"))
    if not auth.verify(str(body.get("username", "")), str(body.get("password", ""))):
        auth.throttle.fail(ip)
        log.warning("login failed from %s", ip)
        time.sleep(1)
        raise HTTPException(401, tr("main.wrong_credentials"))
    auth.throttle.ok(ip)
    _set_session(request, response, auth.load())
    return {"ok": True}


@app.post("/api/account/password")
def change_password(request: Request, response: Response, body: dict = Body(...)):
    ip = _client_ip(request)
    wait = auth.throttle.blocked(ip)
    if wait:
        raise HTTPException(429, tr("main.too_many_attempts", n=max(1, round(wait / 60))))
    data = auth.load()
    if not auth.verify(data["username"], str(body.get("current", ""))):
        auth.throttle.fail(ip)
        time.sleep(1)
        raise HTTPException(400, tr("main.wrong_current_password"))
    err = auth.check_new_password(str(body.get("password", "")), str(body.get("password2", "")))
    if err:
        raise HTTPException(400, err)
    data = auth.set_password(str(body["password"]))
    _set_session(request, response, data)  # this browser stays logged in, all others are logged out
    return {"ok": True}


@app.post("/api/logout")
def logout(response: Response):
    response.delete_cookie(COOKIE, path="/")
    return {"ok": True}


@app.get("/api/health")
def health():
    return {"ok": True, "version": VERSION, "default_language": i18n.default_language(),
            "source_url": settings.source_url, "license": "AGPL-3.0-or-later"}


def _cleanup_dirname() -> str:
    """Name of the cleanup folder shown in texts: the one all sources use, else the default."""
    from .paths import cleanup_name
    names = {cleanup_name(lib) for lib in settings.libraries}
    return names.pop() if len(names) == 1 else settings.cleanup_dirname


@app.get("/api/me")
def me():
    prefs = get_prefs()
    return {
        "user": (auth.load() or {}).get("username"), "version": VERSION, "layout": settings.layout,
        "nextcloud": settings.nextcloud,
        "libraries": [{"id": lib.sid, "name": lib.name, "prefix": lib.prefix, "kind": lib.kind,
                       "online": sources.online(lib), "writable": lib.writable, "mode": lib.mode}
                      for lib in settings.libraries],
        "dry_run": prefs["dry_run"], "first_write_ack": prefs["first_write_ack"],
        "work_mode": sources.work_mode(),
        "show_soon": prefs["show_soon"],
        "cleanup_dirname": _cleanup_dirname(),
        "wizard_done": prefs.get("wizard_done", False),
        # suggestion for the first source: the picture folder mounted at KS_LIBRARY_ROOT (/photos)
        "suggested_source": str(settings.library_root) if settings.library_root.is_dir()
        and str(settings.library_root) in sources.allowed_roots() else None,
        "host_library_path": settings.host_library_path,
        "language": prefs.get("language") or "", "lang": i18n.current(),
        "update_check": prefs.get("update_check") or "", "auto_scan": prefs.get("auto_scan"),
        "tour_done": prefs.get("tour_done", False), "map_on": bool(prefs.get("map_on") and prefs.get("map_ack")),
        "analysis": _analysis_on(),
    }


def _analysis_on() -> dict:
    """Per analysis: on globally or for at least one source (greys out areas in the interface)."""
    from . import analysis
    try:
        return {p: analysis.is_on(p) for p in analysis.IDS}
    except Exception:
        log.exception("analysis switches")
        return {}


def _need(pid: str) -> None:
    """409 with "Analysis '...' is switched off" for job starts of a switched-off analysis."""
    from . import analysis
    if not analysis.is_on(pid):
        raise HTTPException(409, i18n.render(analysis.refuse_text(pid)))


# ---------------------------------------------------------------- prefs
@app.get("/api/prefs")
def prefs_get():
    return get_prefs()


@app.put("/api/prefs")
def prefs_put(body: dict = Body(...)):
    clean: dict[str, Any] = {}
    for k, v in body.items():
        if k not in DEFAULT_PREFS or k in ("measured_rate", "face_backend", "work_mode", "album_export_path",
                                           "auto_scan_last", "inbox_since", "album_export_webdav", "update_last", "update_latest",
                                           "update_notes", "update_error", "tags_sig", "tag_terms_extra", "preselect_imported", "cleanup_dir") or k.startswith(("analysis_", "backup_", "selfbackup_", "mqtt_", "map_", "sensitive_folder")):
            # face model: /api/faces/backend; work mode: /api/work-mode; export target: /api/album-export;
            # backup warning: /api/backup; the rest is kept by KoalaSift itself
            continue
        d = DEFAULT_PREFS[k]
        try:
            clean[k] = bool(v) if isinstance(d, bool) else type(d)(v)
        except (TypeError, ValueError):
            raise HTTPException(400, tr("main.invalid_value", key=k))
    if "language" in clean and clean["language"] not in ("", *i18n.LANGS):
        raise HTTPException(400, tr("main.invalid_language"))
    if "workers" in clean:
        clean["workers"] = max(1, min(32, clean["workers"]))
    if "nice" in clean:
        clean["nice"] = max(0, min(19, clean["nice"]))
    if "similar_threshold" in clean:
        clean["similar_threshold"] = max(0, min(12, clean["similar_threshold"]))
    if "replace_min_similarity" in clean:
        clean["replace_min_similarity"] = max(0.5, min(1.0, clean["replace_min_similarity"]))
    if "events_gap_hours" in clean:
        clean["events_gap_hours"] = max(0.5, min(72.0, clean["events_gap_hours"]))
    if "events_gps_km" in clean:
        clean["events_gps_km"] = max(1.0, min(2000.0, clean["events_gps_km"]))
    if "events_min_items" in clean:
        clean["events_min_items"] = max(2, min(50, clean["events_min_items"]))
    if "video_frame_step" in clean:
        clean["video_frame_step"] = max(2.0, min(5.0, clean["video_frame_step"]))
    if "replaced_keep_days" in clean:
        clean["replaced_keep_days"] = max(0, min(3650, int(clean["replaced_keep_days"])))
    if "cleanup_keep_days" in clean:
        clean["cleanup_keep_days"] = max(0, min(3650, int(clean["cleanup_keep_days"])))
    if "auto_scan_time" in clean:
        from .inbox import parse_time
        hm = parse_time(clean["auto_scan_time"])
        if not hm:
            raise HTTPException(400, tr("main.invalid_value", key="auto_scan_time"))
        clean["auto_scan_time"] = f"{hm[0]:02d}:{hm[1]:02d}"
    if "update_check" in clean and clean["update_check"] not in ("", "on", "off"):
        raise HTTPException(400, tr("main.invalid_value", key="update_check"))
    out = set_prefs(clean)
    if clean.get("auto_scan") or "auto_scan_time" in clean:
        from . import inbox
        out = set_prefs(inbox.arm(get_prefs())) or out
    if clean.get("update_check") == "on":
        from . import updates
        threading.Thread(target=updates.check, daemon=True).start()
    return out


# ---------------------------------------------------------------- inbox, statistics, versions, backup
@app.get("/api/inbox")
def inbox_list(limit: int | None = 500):
    from . import inbox
    return inbox.listing(get_con(), limit)


@app.get("/api/inbox/count")
def inbox_count():
    from . import inbox, sources as src
    items = [f for f in inbox.new_files(get_con()) if src.in_filter(f["path"])]
    return {"n": len(items)}


@app.post("/api/inbox/seen")
def inbox_seen():
    """Everything in the inbox counts as seen from now on (nothing else changes)."""
    from . import inbox
    return {"since": inbox.mark_seen(get_con())}


# ---------------------------------------------------------------- capture date repair
def _date_writable(rel: str) -> bool:
    """May the original's modification time be set? Only in writable cleanup sources."""
    from .paths import is_preserved, library_of
    lib = library_of(rel)
    return (bool(lib) and bool(lib.writable) and not is_preserved(lib) and not settings.read_only
            and lib.kind != "webdav")          # WebDAV: only KoalaSift's mirror would change


@app.get("/api/dates")
def dates_list(kind: str = "missing", folder: str = "", camera: str = "", offset: int = 0, limit: int = 500):
    """Files with a questionable capture date (kind: missing | future | old | mismatch), the
    corrected ones (fixed) or all (for shifting a series; filter by folder and camera)."""
    from . import dates
    cat = get_catalog()
    folder = norm_rel(folder) if folder else ""
    counts = {k: 0 for k in (*dates.KINDS, "fixed")}
    cameras: dict[str, int] = {}
    rows = []
    for f in cat.files.values():
        if not sources.in_filter(f["path"]):
            continue
        iss, nd = dates.issues(f)
        for k in iss:
            counts[k] += 1
        if f.get("date_fixed"):
            counts["fixed"] += 1
        if folder and not (f["folder"] == folder or f["folder"].startswith(folder + "/")):
            continue
        cam = " ".join(x for x in (f.get("make"), f.get("model")) if x)
        if kind == "all":
            cameras[cam] = cameras.get(cam, 0) + 1
            if camera and cam != camera:
                continue
        elif kind == "fixed":
            if not f.get("date_fixed"):
                continue
        elif kind not in iss:
            continue
        rows.append((f, iss, nd, cam))
    counts["all"] = sum(1 for f in cat.files.values() if sources.in_filter(f["path"]))
    media_counts = sources.media_counts([f for f, *_ in rows])
    rows = [r for r in rows if sources.media_ok(r[0])]
    rows.sort(key=lambda r: (r[0].get("taken_at") or "", r[0]["path"]))
    items = [{**public(f), "issues": iss, "name_date": nd, "taken_orig": f.get("taken_orig"), "camera": cam,
              "writable": _date_writable(f["path"])} for f, iss, nd, cam in rows[offset: offset + limit]]
    return {"items": items, "total": len(rows), "counts": counts, "media_counts": media_counts,
            "cameras": sorted(({"name": k, "n": v} for k, v in cameras.items() if k), key=lambda c: -c["n"]),
            "dry_run": bool(get_prefs()["dry_run"])}


def _date_plan(body: dict):
    from . import dates
    cat = get_catalog()
    ids = [int(i) for i in body.get("ids") or []]
    files = [cat.files[i] for i in ids if i in cat.files]
    if not files:
        raise HTTPException(400, tr("dates.nothing_selected"))
    try:
        changes, skipped = dates.plan(files, str(body.get("op") or ""), float(body.get("delta_s") or 0),
                                      str(body.get("value") or ""))
    except ValueError as e:
        raise HTTPException(400, render(str(e)))
    for c in changes:
        c["writable"] = _date_writable(c["path"])
    for sk in skipped:
        sk["why"] = render(sk["why"])
    return changes, skipped


@app.post("/api/dates/preview")
def dates_preview(body: dict = Body(...)):
    """Before/after of a correction - nothing is saved."""
    changes, skipped = _date_plan(body)
    return {"changes": changes[:300], "total": len(changes), "skipped": skipped[:300], "n_skipped": len(skipped),
            "writable": sum(1 for c in changes if c["writable"]), "dry_run": bool(get_prefs()["dry_run"])}


@app.post("/api/dates/apply")
def dates_apply(body: dict = Body(...)):
    """Save a correction (database; the catalog shows it everywhere). write_original: also set
    the modification time of originals in cleanup sources (journal, undo) - not in a dry run,
    never in "Bewahren & Sortieren" sources."""
    from . import dates
    if body.get("confirm") is not True:
        raise HTTPException(400, tr("dates.confirm_needed"))
    changes, skipped = _date_plan(body)
    con = get_con()
    op = str(body.get("op"))
    n = dates.save(con, changes, op)
    write = bool(body.get("write_original"))
    dry = _dry(body)
    written, would, kept, errors, batch = 0, 0, 0, [], None
    if write:
        targets = [c for c in changes if c["writable"]]
        kept = len(changes) - len(targets)
        if dry:
            would = len(targets)
        elif targets:
            _write_guard(dry)
            batch = actions._new_batch(con, M("dates.batch_label", n=len(targets)), "redate")
            cat = get_catalog()
            for c in targets:
                f = cat.files.get(c["id"]) or {"id": c["id"], "path": c["path"], "sha256": c["sha256"]}
                try:
                    dates.write_mtime(con, f, c["after"], batch, {"name": M("dates.reason_name"), "shift": M("dates.reason_shift"), "set": M("dates.reason_set")}[op])
                    written += 1
                except (actions.ActionError, PathError, OSError, ValueError) as e:
                    errors.append({"id": c["id"], "path": c["path"], "error": render(str(e))})
    return {"saved": n, "skipped": len(skipped), "written": written, "would_write": would, "db_only": kept,
            "errors": errors, "batch_id": batch, "dry_run": dry}


@app.post("/api/dates/undo")
def dates_undo(body: dict = Body(...)):
    """Take corrections back: the read date counts again; a modification time set in the
    original is put back first (if that fails, the correction stays)."""
    con = get_con()
    cat = get_catalog()
    shas = {cat.files[int(i)]["sha256"] for i in body.get("ids") or [] if int(i) in cat.files}
    shas |= set(body.get("shas") or [])
    done, errors = 0, []
    for sha in shas:
        r = con.execute("SELECT * FROM st.date_fixes WHERE sha=?", (sha,)).fetchone()
        if not r:
            continue
        if r["action_id"]:
            a = con.execute("SELECT status FROM st.actions WHERE id=?", (r["action_id"],)).fetchone()
            if a and a["status"] == "done":
                try:
                    actions.undo_action(r["action_id"])
                except actions.ActionError as e:
                    errors.append({"path": r["path"], "error": str(e)})
                    continue
        with tx(con):
            con.execute("DELETE FROM st.date_fixes WHERE sha=?", (sha,))
        done += 1
    return {"undone": done, "errors": errors}


@app.get("/api/statistics")
def statistics_get(fresh: bool = False):
    from . import stats
    con = get_con()
    stats.snapshot(con)
    return {"library": stats.library(con), "progress": stats.progress(con), "install": stats.installation(con, fresh)}


@app.post("/api/statistics/clear-cache")
def statistics_clear_cache():
    from . import stats
    return {"freed": stats.clear_cache()}


@app.get("/api/updates")
def updates_get():
    from . import updates
    return updates.status()


@app.post("/api/updates/check")
def updates_check():
    from . import updates
    if get_prefs().get("update_check") != "on":
        raise HTTPException(400, tr("updates.off"))
    updates.check(force=True)
    return updates.status(background=False)


@app.get("/api/backup")
def backup_get():
    from . import backup
    return backup.config()


@app.put("/api/backup")
def backup_put(body: dict = Body(...)):
    from . import backup
    try:
        return backup.save(body)
    except (TypeError, ValueError) as e:
        raise HTTPException(400, tr("main.invalid_value", key=str(e) or "backup"))


@app.get("/api/backup/status")
def backup_status(fresh: bool = False):
    from . import backup
    return backup.status(force=fresh)


# ---------------------------------------------------------------- tree
def _scanned_counts(con) -> dict[str, list[int]]:
    agg: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for r in con.execute("SELECT folder, COUNT(*), SUM(integrity!='ok' AND IFNULL(severity, CASE WHEN integrity='gray_area' THEN 'suspect' ELSE 'certain' END)='certain') FROM files "
                         "WHERE status='present' AND scanned_at IS NOT NULL GROUP BY folder"):
        p = r[0]
        while True:
            agg[p][0] += r[1]
            agg[p][1] += r[2] or 0
            if not p or "/" not in p:
                break
            p = posixpath.dirname(p)
    return agg


@app.get("/api/access")
def access_issues():
    """Folders and files with missing rights found by the last listing / scan."""
    return access.items()


@app.get("/api/tree")
def tree(path: str | None = None):
    con = get_con()
    listed = con.execute("SELECT MAX(listed_at) FROM folder_stats").fetchone()[0]
    rules = {r["path"]: dict(r) for r in con.execute("SELECT * FROM st.folders")}
    scope = {r["folder"]: (r["included"], r["role"]) for r in con.execute("SELECT * FROM scope")}
    included_paths = [f for f, (inc, _) in scope.items() if inc]
    if path is None:
        rows = [con.execute("SELECT * FROM folder_stats WHERE path=?", (lib.prefix,)).fetchone()
                for lib in settings.libraries]
        rows = [r for r in rows if r]
    else:
        rows = con.execute("SELECT * FROM folder_stats WHERE parent=? ORDER BY name COLLATE NOCASE",
                           (norm_rel(path),)).fetchall()
    sc = _scanned_counts(con)
    out = []
    for r in rows:
        p = r["path"]
        inc, role = scope.get(p, (0, "original"))
        pre = p + "/" if p else ""
        partial = any(i.startswith(pre) for i in included_paths) if not inc else \
            any(not scope.get(f, (1,))[0] for f in scope if f.startswith(pre))
        rule = rules.get(p, {})
        lib = sources.library_of(p)
        out.append({
            "source": lib.name if lib else None, "source_root": bool(lib and p == lib.prefix),
            "online": sources.online(lib) if lib else False,
            "path": p, "name": r["name"], "n_direct": r["n_direct"], "bytes_direct": r["bytes_direct"],
            "n_total": r["n_total"], "bytes_total": r["bytes_total"], "n_subdirs": r["n_subdirs"],
            "included": bool(inc), "partial": bool(partial), "role": role,
            "rule_mode": rule.get("mode"), "rule_role": rule.get("role"),
            "scanned": sc.get(p, [0, 0])[0], "broken": sc.get(p, [0, 0])[1],
        })
    return {"listed_at": listed, "items": out}


@app.post("/api/folders/rule")
def folder_rule(body: dict = Body(...)):
    path = body.get("path", "")
    if "mode" in body:
        mode = body["mode"]
        if mode not in ("include", "exclude", None):
            raise HTTPException(400, "mode")
        if body.get("subtree"):
            set_mode_subtree(path, mode)
        else:
            set_rule(path, mode=mode)
    if "role" in body:
        role = body["role"]
        if role not in ("original", "backup", None):
            raise HTTPException(400, "role")
        set_rule(path, role=role)
    return {"ok": True}


@app.post("/api/folders/toggle")
def folder_toggle(body: dict = Body(...)):
    """Toggle inclusion with as few explicit rules as possible."""
    from .scope import effective, load_rules
    path = norm_rel(body.get("path", ""))
    con = get_con()
    modes, roles = load_rules(con)
    inc, _ = effective(path, modes, roles)
    own = modes.get(path)
    if inc:
        if own == "include":
            set_rule(path, mode=None)
            modes, roles = load_rules(con)
            if effective(path, modes, roles)[0]:
                set_rule(path, mode="exclude")
        else:
            set_rule(path, mode="exclude")
    else:
        if own == "exclude":
            set_rule(path, mode=None)
            modes, roles = load_rules(con)
            if not effective(path, modes, roles)[0]:
                set_rule(path, mode="include")
        else:
            set_rule(path, mode="include")
    return {"ok": True}


@app.post("/api/folders/select_all")
def select_all(body: dict = Body(...)):
    mode = "include" if body.get("all") else None
    con = get_con()
    with tx(con):
        con.execute("UPDATE st.folders SET mode=NULL")
        con.execute("DELETE FROM st.folders WHERE mode IS NULL AND role IS NULL")
    for lib in settings.libraries:
        set_rule(lib.prefix, mode=mode)
    return {"ok": True}


# ---------------------------------------------------------------- jobs
def _active_job(con):
    return con.execute("SELECT * FROM jobs WHERE status IN ('queued','running','paused') "
                       "ORDER BY id DESC LIMIT 1").fetchone()


@app.get("/api/jobs/current")
def job_current(kind: str = ""):
    """The active job (else the last one). kind: the newest job of that kind instead (a scan may be
    followed by the embeddings job at once, so "current" is no longer the scan)."""
    con = get_con()
    if kind:
        r = con.execute("SELECT * FROM jobs WHERE kind=? ORDER BY id DESC LIMIT 1", (kind,)).fetchone()
    else:
        r = _active_job(con) or con.execute("SELECT * FROM jobs ORDER BY id DESC LIMIT 1").fetchone()
    if not r:
        return {"job": None}
    d = dict(r)
    d["phase"], d["message"] = render(d["phase"]), render(d["message"])   # worker texts may be M() markers
    if d["status"] in ("running", "paused") and d["rate"] and d["total"]:
        d["eta_seconds"] = int(max(0, d["total"] - d["done"]) / max(d["rate"], 0.01))
    return {"job": d}


def _create_job(kind: str, params: dict | None = None) -> dict:
    con = get_con()
    with tx(con):
        if _active_job(con):
            raise HTTPException(409, tr("main.job_running"))
        now = time.time()
        cur = con.execute("INSERT INTO jobs(kind, status, params, created_at, updated_at) "
                          "VALUES(?, 'queued', ?, ?, ?)", (kind, json.dumps(params or {}), now, now))
    return {"id": cur.lastrowid}


@app.post("/api/jobs/list")
def job_list():
    return _create_job("list")


@app.post("/api/jobs/thumbs")
def job_thumbs():
    """'Rebuild all thumbnails' for the folder selection (runs in the worker)."""
    return _create_job("thumbs")


@app.get("/api/scan/estimate")
def scan_estimate():
    con = get_con()
    r = con.execute(
        "SELECT COALESCE(SUM(fs.n_direct),0) n, COALESCE(SUM(fs.bytes_direct),0) b FROM folder_stats fs "
        "JOIN scope s ON s.folder=fs.path AND s.included=1").fetchone()
    done = con.execute(
        "SELECT COUNT(*) n, COALESCE(SUM(f.size),0) b FROM files f JOIN scope s ON s.folder=f.folder "
        "AND s.included=1 WHERE f.status='present' AND f.scanned_at IS NOT NULL").fetchone()
    prefs = get_prefs(con)
    from .integrity import ANALYSIS_VER
    recheck = con.execute(
        "SELECT COUNT(*) FROM files f JOIN scope s ON s.folder=f.folder AND s.included=1 "
        "WHERE f.status='present' AND f.scanned_at IS NOT NULL AND IFNULL(f.analysis_ver,0) < ?",
        (ANALYSIS_VER,)).fetchone()[0]
    todo = max(0, r["n"] - done["n"])
    rate = prefs.get("measured_rate") or 0
    assumed = rate <= 0
    if assumed:
        rate = 2.5 * max(1, prefs["workers"])
    folders = con.execute("SELECT COUNT(*) FROM scope WHERE included=1").fetchone()[0]
    return {"images_in_scope": r["n"], "bytes_in_scope": r["b"], "already_indexed": done["n"],
            "to_scan": todo, "bytes_to_scan": max(0, r["b"] - done["b"]),
            "to_recheck": recheck,
            "seconds": int(todo / rate + recheck / (rate * 2)) if (todo or recheck) else 0, "rate": rate, "rate_assumed": assumed,
            "folders": folders, "workers": prefs["workers"]}


@app.post("/api/scan/start")
def scan_start(body: dict | None = Body(None)):
    """Start a scan. From the scan dialog: parts = the analyses of this run (the settings stay,
    unless save is set); the follow-up jobs (CLIP, faces, video frames) use the same choice."""
    from . import analysis
    con = get_con()
    if not con.execute("SELECT COUNT(*) FROM scope WHERE included=1").fetchone()[0]:
        raise HTTPException(400, tr("main.no_folder_selected"))
    params: dict = {}
    parts = (body or {}).get("parts")
    if isinstance(parts, dict):
        chosen = {k: bool(v) for k, v in parts.items() if k in analysis.SWITCHABLE}
        chosen = {k: v for k, v in analysis._consistent({**analysis.switches(con), **chosen}).items()
                  if k in analysis.SWITCHABLE}
        params["parts"] = chosen
        if (body or {}).get("save"):
            set_prefs({"analysis_on": chosen}, con)
    return _create_job("scan", params)


# ---------------------------------------------------------------- analyses (what is analysed)
@app.get("/api/analysis")
def analysis_get():
    from . import analysis
    return analysis.describe()


@app.put("/api/analysis")
def analysis_put(body: dict = Body(...)):
    """Switch one analysis: {"id", "on", "source"?}. What it needs comes on, what needs it goes
    off (returned as "changed"). Switching off keeps the results (delete: /api/analysis/delete)."""
    from . import analysis
    if isinstance(body.get("all"), dict):          # setup wizard: the whole choice at once
        on = analysis.switches()
        on.update({k: bool(v) for k, v in body["all"].items() if k in analysis.SWITCHABLE})
        on = {k: v for k, v in analysis._consistent(on).items() if k in analysis.SWITCHABLE}
        set_prefs({"analysis_on": on})
        return {"changed": [], **analysis.describe()}
    pid = str(body.get("id") or "")
    if pid not in analysis.SWITCHABLE:
        raise HTTPException(400, tr("analysis.unknown"))
    src = body.get("source")
    if src is not None and not sources.by_id(int(src)):
        raise HTTPException(404, tr("sources.not_found"))
    if body.get("reset") and src is not None:
        analysis.reset_source(str(int(src)))
        return {"changed": [], **analysis.describe()}
    res = analysis.set_switch(pid, bool(body.get("on")), None if src is None else str(int(src)))
    return {**res, **analysis.describe()}


@app.get("/api/analysis/plan")
def analysis_plan(parts: str = ""):
    """For the scan dialog: parts "id:1,id:0" (the dialog's choice) or the settings."""
    from . import analysis
    chosen = {}
    for kv in filter(None, parts.split(",")):
        k, _, v = kv.partition(":")
        if k in analysis.SWITCHABLE:
            chosen[k] = v not in ("0", "false", "")
    return analysis.plan(chosen=chosen or None)


@app.post("/api/analysis/catchup")
def analysis_catchup(body: dict = Body(...)):
    """After switching on: run only this analysis for the pictures it is missing."""
    from . import analysis
    pid = str(body.get("id") or "")
    if pid not in analysis.SWITCHABLE:
        raise HTTPException(400, tr("analysis.unknown"))
    _need(pid)
    kind = analysis.catchup_kind(pid)
    if kind is None:
        return {"ok": True, "instant": True}
    if not _folders_selected(get_con()):
        raise HTTPException(400, tr("main.no_folder_selected"))
    if pid in ("clip", "junk", "ocr", "sensitive", "video") and not classify.models_present():
        raise HTTPException(409, tr("main.classify_models_missing"))
    if pid == "faces" and not faces.models_present():
        raise HTTPException(409, tr("main.face_models_missing"))
    return _create_job(kind, {"part": pid})


@app.post("/api/analysis/delete")
def analysis_delete(body: dict = Body(...)):
    """Delete the stored results of a switched-off analysis (needs confirm: true). Decisions
    (persons, names, marks, albums) stay."""
    from . import analysis
    pid = str(body.get("id") or "")
    if pid not in analysis.SWITCHABLE or not analysis.BY_ID[pid].get("delete"):
        raise HTTPException(400, tr("analysis.unknown"))
    if body.get("confirm") is not True:
        raise HTTPException(400, tr("analysis.confirm_needed"))
    if analysis.is_on(pid):
        raise HTTPException(409, tr("analysis.still_on"))
    con = get_con()
    if _active_job(con):
        raise HTTPException(409, tr("main.job_running"))
    res = analysis.delete_results(pid, con)
    return res


@app.post("/api/jobs/control")
def job_control(body: dict = Body(...)):
    action = body.get("action")
    if action not in ("pause", "resume", "cancel"):
        raise HTTPException(400, "action")
    con = get_con()
    r = _active_job(con)
    if not r:
        raise HTTPException(404, tr("main.no_running_job"))
    with tx(con):
        if r["status"] == "queued" and action == "cancel":
            con.execute("UPDATE jobs SET status='cancelled', finished_at=? WHERE id=?",
                        (time.time(), r["id"]))
        else:
            con.execute("UPDATE jobs SET control=? WHERE id=?", (action, r["id"]))
    return {"ok": True}


# ---------------------------------------------------------------- stats
@app.get("/api/stats")
def stats():
    """Numbers for the overview. A part that fails (e.g. little memory) is left out
    (None + "partial") instead of failing the whole page; it is logged."""
    con = get_con()
    cat = get_catalog()
    prefs = get_prefs(con)
    partial = []
    try:
        groups = dupes.compute_groups(prefs["similar_threshold"], "all")
        exact = [g for g in groups if g["kind"] == "exact"]
        dup = {"groups": len(groups), "groups_exact": len(exact), "groups_similar": len(groups) - len(exact),
               "savings": sum(g["savings"] for g in groups), "savings_exact": sum(g["savings"] for g in exact)}
    except Exception:
        log.exception("stats: duplicate groups failed")
        partial.append("dupes")
        dup = {"groups": None, "groups_exact": None, "groups_similar": None, "savings": None, "savings_exact": None}
    try:
        br_counts = broken.list_broken("all")["counts"]
    except Exception:
        log.exception("stats: broken list failed")
        partial.append("broken")
        br_counts = None
    moved = con.execute(
        "SELECT COUNT(*), COALESCE(SUM(json_extract(extra,'$.size')),0) FROM st.actions "
        "WHERE kind='move' AND status IN ('done','purged')").fetchone()
    replaced = con.execute("SELECT COUNT(*) FROM st.actions WHERE kind='replace' "
                           "AND status IN ('done','purged')").fetchone()[0]
    total_idx = con.execute("SELECT COUNT(*) FROM files WHERE status='present' "
                            "AND scanned_at IS NOT NULL").fetchone()[0]
    return {
        "images": len(cat.files),
        "bytes": sum(f["size"] for f in cat.files.values()),
        "indexed_total": total_idx,
        "broken": br_counts,
        "broken_count_suspect": prefs["broken_count_suspect"],
        **dup,
        "removed": moved[0], "removed_bytes": moved[1], "replaced": replaced,
        "occ_pending": len(occ.pending()["paths"]),
        "dry_run": prefs["dry_run"],
        "partial": partial,
    }


# ---------------------------------------------------------------- sources
@app.get("/api/sources")
def sources_list():
    return {"items": [sources.public(lib) for lib in settings.libraries], "allowed_roots": sources.allowed_roots(),
            "id_file": sources.ID_FILE}


REASON_CODES = ("manual", "broken")


def _reason(body: dict, default: str) -> str:
    """Reason stored with an action: "@<code>" from the web interface becomes a text that is
    translated when it is shown; any other text is kept as it is."""
    r = body.get("reason") or ""
    if r.startswith("@") and r[1:] in REASON_CODES:
        return M(f"main.reason_code_{r[1:]}")
    return r or default


def _source_status(e: Exception) -> int:
    """403 for paths outside the allowed areas (sources.SourceForbidden), else 400."""
    return getattr(e, "status", 400)


@app.get("/api/fs/browse")
def fs_browse(path: str = ""):
    try:
        return sources.browse(path)
    except sources.SourceError as e:
        raise HTTPException(_source_status(e), str(e))


@app.post("/api/sources")
def sources_create(body: dict = Body(...)):
    try:
        out = sources.create(body)
    except sources.SourceError as e:
        raise HTTPException(_source_status(e), str(e))
    set_rule(out["prefix"], mode="include")        # selected, not scanned: the user starts "Scan folders"
    recompute_scope()
    return out


@app.post("/api/sources/webdav/test")
def sources_webdav_test(body: dict = Body(...)):
    """Connection test before a WebDAV source is added: list the folder (nothing is saved)."""
    from . import webdav
    try:
        c = webdav.Client(body.get("url") or "", body.get("user") or "", body.get("password") or "", timeout=20)
        c.test()
        top = c.propfind("", 1)
    except webdav.DavError as e:
        raise HTTPException(400, render(str(e)))
    return {"ok": True, "folders": sum(1 for e in top if e["dir"] and e["rel"]), "files": sum(1 for e in top if not e["dir"])}


@app.post("/api/sources/{sid}/webdav/list")
def sources_webdav_list(sid: int):
    """List the server again: folder tree in the mirror and the amount of data (before a scan)."""
    from . import webdav
    lib = sources.by_id(sid)
    if not lib or lib.kind != "webdav":
        raise HTTPException(404)
    try:
        r = webdav.mirror_tree(lib)
    except webdav.DavError as e:
        raise HTTPException(400, render(str(e)))
    r.pop("entries", None)
    return {**r, "cache_gb": get_prefs()["webdav_cache_gb"]}


@app.put("/api/sources/{sid}")
def sources_update(sid: int, body: dict = Body(...)):
    try:
        return sources.update(sid, body)
    except sources.SourceError as e:
        raise HTTPException(_source_status(e), str(e))


@app.get("/api/work-mode")
def work_mode_get():
    mode = sources.work_mode()
    return {"mode": mode, "differs": [{"id": lib.sid, "name": lib.name, "mode": lib.mode}
                                      for lib in settings.libraries if lib.mode != mode]}


@app.put("/api/work-mode")
def work_mode_put(body: dict = Body(...)):
    """Header switch "Clean up" / "Keep & Curate". apply=false only changes the default
    (setup assistant: the new source already has its mode)."""
    try:
        return sources.set_work_mode(str(body.get("mode") or ""), bool(body.get("apply", True)))
    except sources.SourceError as e:
        raise HTTPException(400, str(e))


@app.delete("/api/sources/{sid}")
def sources_remove(sid: int, purge: bool = False, central: bool = False, confirm: bool = False):
    """Remove a source. Default "Nur ausblenden": the source disappears, marks and decisions (by
    path) stay. purge=true (confirm=true needed): all data of this source is deleted from KoalaSift's
    data folder (purge.py); central=true also deletes the files KoalaSift put on the server for
    it (own folder for replaced originals, central cleanup folder). Files on the source: never."""
    try:
        if purge:
            if not confirm:
                raise HTTPException(400, tr("analysis.confirm_needed"))
            if central:                       # deletes files KoalaSift put on the server
                _write_guard(False)
            from . import purge as purge_mod
            out = purge_mod.run(sid, central=central)
        else:
            out = sources.remove(sid)
    except sources.SourceError as e:
        raise HTTPException(400, str(e))
    recompute_scope()
    return out


@app.get("/api/sources/{sid}/purge-plan")
def sources_purge_plan(sid: int):
    """What "Alle Daten dieser Quelle löschen" would remove (counts, sizes, exported copies kept)."""
    from . import purge as purge_mod
    try:
        return purge_mod.plan(sid)
    except sources.SourceError as e:
        raise HTTPException(400, str(e))


@app.get("/api/cleanup/places")
def cleanup_places():
    """Cleanup folder: global default, per source (own value marked), sizes per source."""
    from . import cleanup_loc
    prefs = get_prefs()
    out = []
    for lib in sources.libraries():
        if lib.kind == "webdav":
            continue
        out.append({"id": lib.sid, "name": lib.name, "kind": lib.kind, **cleanup_loc.public(lib)})
    return {"default": prefs.get("cleanup_dir") or "", "keep_days": int(prefs.get("cleanup_keep_days") or 0),
            "sources": out, "sizes": cleanup_loc.sizes()}


@app.post("/api/cleanup/location")
def cleanup_location(body: dict = Body(...)):
    """Change the cleanup folder of a source (source: id; dir: path, '' = on the source, null =
    follow the default) or the default (source: null). move: existing contents move along;
    preview: only the plan. The dry run applies to moving."""
    from . import cleanup_loc
    sid = body.get("source")
    d = body.get("dir")
    if body.get("move") and not body.get("preview"):
        _write_guard(False)
    try:
        return cleanup_loc.change(int(sid) if sid is not None else None, d if (d is not None or sid is None) else None,
                                  bool(body.get("move")), bool(body.get("preview")))
    except sources.SourceError as e:
        raise HTTPException(400, str(e))


@app.post("/api/cleanup/expire")
def cleanup_expire():
    """Run the retention rules now (replaced originals, automatic emptying); nothing in the dry run."""
    from . import cleanup_loc, replaced
    _write_guard(False)
    return {"replaced": replaced.expire(), "cleanup": cleanup_loc.expire()}


@app.get("/api/flow")
def flow():
    """Numbers for the workflow steps on the overview (within the folder selection):
    reviewed images, basket, suggestions, persons and what waits in the cleanup folder."""
    con = get_con()
    cat = get_catalog()
    # the numbers only change with the catalog (cache slots are reset on reload) or with the
    # state rows below: cached by a cheap signature (large libraries: ~0.9 s -> a few ms);
    # the cleanup folder is read from disk, so the cache also expires after a minute
    slot = cache_slot("flow")
    pr = get_prefs(con)
    sig = tuple(con.execute(_FLOW_SIG).fetchone()) + (pr.get("suggest_min_score"), _src_key(),
                                                      tuple(v for k, v in sorted(pr.items()) if k.startswith("fail_")))
    hit = slot.get("v")
    if hit and hit[0] == sig and time.time() - hit[1] < 60:
        return hit[2]
    out = _flow(con, cat)
    slot["v"] = (sig, time.time(), out)
    return out


_FLOW_SIG = ("SELECT (SELECT COUNT(*) || ':' || TOTAL(at) FROM st.file_flags), "
             "(SELECT COUNT(*) || ':' || TOTAL(at) FROM st.review_bin), "
             "(SELECT COUNT(*) || ':' || TOTAL(at) FROM st.face_person), "
             "(SELECT COUNT(*) || ':' || TOTAL(id) || ':' || TOTAL(length(IFNULL(name,'')) + length(IFNULL(mark,''))) FROM st.persons), "
             "(SELECT COUNT(*) || ':' || TOTAL(at) FROM face_scan), "
             "(SELECT COUNT(*) || ':' || TOTAL(at) FROM ai_scan), "
             "(SELECT COUNT(*) || ':' || IFNULL(MAX(id), 0) || ':' || TOTAL(status = 'done') FROM st.actions), "
             "(SELECT COUNT(*) || ':' || IFNULL(MAX(built_at), 0) FROM events), "
             "(SELECT COUNT(*) FROM st.albums), (SELECT COUNT(*) FROM st.sources)")


def _src_key():
    return sources.SRC.get()


def _flow(con, cat) -> dict:
    flagged = {p for (p,) in con.execute("SELECT path FROM st.file_flags WHERE flag='reviewed'")}
    binned = bins.paths(con)
    reviewed = sum(1 for f in cat.files.values() if f["path"] in flagged or f["path"] in binned)
    try:
        sg = suggest.compute(None, None)
        n_sugg = len(sg["items"]) + len(sg["whatsapp"])
    except Exception:                      # no classification yet
        n_sugg = None
    persons = sum(1 for p in _person_rows(con).values() if p["images"])
    try:
        cleanup = cleanup_view.listing()["total"]
    except Exception:
        cleanup = {"files": None, "bytes": None}
    n_events = con.execute("SELECT COUNT(*) FROM events").fetchone()[0]
    n_albums = con.execute("SELECT COUNT(*) FROM st.albums").fetchone()[0]
    return {"images": len(cat.files), "reviewed": reviewed, "bins": bins.counts(con),
            "suggestions": n_sugg, "persons": persons, "cleanup": cleanup,
            "events": n_events, "albums": n_albums}


# ---------------------------------------------------------------- files
@app.get("/api/files")
def files(folder: str = "", recursive: bool = False, offset: int = 0, limit: int = 20000,
          sort: str = "date", q: str = "", person: int | None = None):
    cat = get_catalog()
    if person:
        shas = faces.person_shas(get_con(), person)
        items = [f for f in cat.files.values() if f["sha256"] in shas
                 and (not folder or f["folder"] == norm_rel(folder) or f["folder"].startswith(norm_rel(folder) + "/"))]
    elif q.strip():
        needle = q.strip().lower()
        items = [f for f in cat.files.values() if needle in f["path"].lower()]
    else:
        folder = norm_rel(folder)
        items = [f for f in cat.files.values()
                 if f["folder"] == folder or (recursive and (folder == "" or f["folder"].startswith(folder + "/")))]
    if sort == "path":
        items.sort(key=lambda f: f["path"])
    else:
        items.sort(key=lambda f: (f.get("taken_at") or "", f["path"]), reverse=True)
    return {"total": len(items), "items": [public(f) for f in items[offset: offset + limit]]}


@app.get("/api/file/{fid}")
def file_detail(fid: int):
    con = get_con()
    r = con.execute("SELECT f.*, s.role, s.included FROM files f LEFT JOIN scope s "
                    "ON s.folder=f.folder WHERE f.id=?", (fid,)).fetchone()
    if not r:
        raise HTTPException(404)
    d = public(dict(r))
    d.update(included=bool(r["included"]), bpp=r["bpp"], orientation=r["orientation"],
             error=render(r["error"]))
    d["flags"] = [x[0] for x in con.execute("SELECT flag FROM st.file_flags WHERE path=?", (r["path"],))]
    return d


def _file_row(fid: int):
    r = get_con().execute("SELECT * FROM files WHERE id=?", (fid,)).fetchone()
    if not r:
        raise HTTPException(404)
    return r


@app.get("/api/thumb/{sha}.webp")
def thumb(sha: str):
    if not all(c in "0123456789abcdef" for c in sha) or len(sha) != 64:
        raise HTTPException(400)
    p = settings.thumbs_dir / imaging.thumb_relpath(sha)
    if not p.exists():
        raise HTTPException(404)
    return FileResponse(p, media_type="image/webp",
                        headers={"Cache-Control": "private, max-age=31536000, immutable"})


_preview_lock = threading.Lock()


def _prune_previews() -> None:
    limit = get_prefs()["preview_cache_mb"] * 1024 * 1024
    files = []
    total = 0
    for dp, _dn, fn in os.walk(settings.previews_dir):
        for n in fn:
            p = os.path.join(dp, n)
            try:
                st = os.stat(p)
            except OSError:
                continue
            files.append((st.st_atime, st.st_size, p))
            total += st.st_size
    if total <= limit:
        return
    for _at, size, p in sorted(files):
        try:
            os.unlink(p)
        except OSError:
            pass
        total -= size
        if total <= limit * 0.9:
            break


_preview_counter = [0]


@app.get("/api/preview/{fid}")
def preview(fid: int, v: str = "", size: str = ""):
    """Medium preview. The UI adds ?v=<content hash>: only such a URL may be cached for good,
    so after replace / undo the new content gets a new URL. size=m: phone size (1280 px, the
    swipe view - less data over mobile networks)."""
    r = _file_row(fid)
    if not r["sha256"]:
        raise HTTPException(404)
    small = size == "m"
    p = (settings.previews_dir / "m" if small else settings.previews_dir) / r["sha256"][:2] / f"{r['sha256']}.webp"
    if not p.exists():
        src = abs_path(r["path"])
        if r["status"] != "present" or not src.exists():
            raise HTTPException(404)
        with _preview_lock:
            if not p.exists():
                try:
                    imaging.render_preview(str(src), str(p), 1280 if small else 2048)
                except Exception:   # undecodable original: the UI shows its placeholder
                    p.unlink(missing_ok=True)
                    raise HTTPException(415, tr("main.not_displayable"))
        _preview_counter[0] += 1
        if _preview_counter[0] % 200 == 0:
            threading.Thread(target=_prune_previews, daemon=True).start()
    cache = ("private, max-age=31536000, immutable" if v and r["sha256"].startswith(v) and len(v) >= 12
             else "private, no-cache")
    return FileResponse(p, media_type="image/webp", headers={"Cache-Control": cache})


VIDEO_TYPES = {".mp4": "video/mp4", ".m4v": "video/mp4", ".mov": "video/quicktime", ".3gp": "video/3gpp",
               ".webm": "video/webm", ".mkv": "video/x-matroska", ".avi": "video/x-msvideo", ".mts": "video/mp2t"}


@app.get("/api/original/{fid}")
def original(fid: int, v: str = ""):
    r = _file_row(fid)
    src = abs_path(r["path"])
    if r["status"] != "present" or not src.is_file():
        raise HTTPException(404)
    if (r["media"] if "media" in r.keys() else "image") == "video":
        # streamed as it is; FileResponse answers Range requests (206), so the browser can seek
        mt = VIDEO_TYPES.get(os.path.splitext(r["path"])[1].lower(), "application/octet-stream")
        return FileResponse(src, media_type=mt, headers={"Cache-Control": "private, no-cache"})
    if r["format"] in ("JPEG", "PNG", "WEBP", "GIF", "MPO"):
        mt = {"JPEG": "image/jpeg", "MPO": "image/jpeg", "PNG": "image/png", "WEBP": "image/webp",
              "GIF": "image/gif"}[r["format"]]
        cache = "private, max-age=3600" if v and (r["sha256"] or "").startswith(v) and len(v) >= 12 else "private, no-cache"
        return FileResponse(src, media_type=mt, headers={"Cache-Control": cache})
    return Response(imaging.render_full_jpeg(str(src)), media_type="image/jpeg")


# ---------------------------------------------------------------- module A
@app.get("/api/broken")
@filtered("items")
def broken_list(kind: str = "all", folder: str | None = None, person: int | None = None):
    r = broken.list_broken(kind, folder)
    if person:
        shas = faces.person_shas(get_con(), person)
        r["items"] = [i for i in r["items"] if i["sha256"] in shas]
        r["person_filtered"] = True
    return r


@app.get("/api/broken/{fid}/candidates")
def broken_candidates(fid: int):
    cat = get_catalog()
    if fid not in cat.files:
        raise HTTPException(404)
    return {"file": public(cat.files[fid]),
            "candidates": broken.candidates(cat, fid, limit=8, include_rejected=True),
            "min_similarity": get_prefs()["replace_min_similarity"]}


def _write_guard(dry_run: bool) -> None:
    if not dry_run and not get_prefs()["first_write_ack"]:
        raise HTTPException(428, "first_write_ack")


def _dry(body: dict) -> bool:
    return bool(get_prefs()["dry_run"]) or bool(body.get("dry_run"))


@app.post("/api/actions/replace")
def act_replace(body: dict = Body(...)):
    dry = _dry(body)
    _write_guard(dry)
    try:
        return actions.replace_file(int(body["broken_id"]), int(body["candidate_id"]),
                                    _reason(body, M("main.reason_replaced")), dry,
                                    confirm_unsure=bool(body.get("confirm_unsure")))
    except actions.NeedsConfirm as e:
        raise HTTPException(409, str(e))
    except (actions.ActionError, PathError) as e:
        raise HTTPException(400, str(e))


@app.post("/api/actions/replace_bulk")
def act_replace_bulk(body: dict = Body(...)):
    """'Replace all preselected': only images whose best copy reaches the threshold
    (tab "With replacement"). Unsure cases are skipped - they are always confirmed one by one."""
    dry = _dry(body)
    _write_guard(dry)
    only = {int(i) for i in body.get("ids") or []}
    allb = broken.list_broken("all", norm_rel(body["folder"]) if body.get("folder") else None)["items"]
    todo, skipped = [], []
    for it in allb:
        if only and it["id"] not in only:
            continue
        if not sources.media_ok(it):            # media type filter of the page (?media=)
            continue
        if it["accepted"] or it["severity"] != "certain" or not it["best"]:
            continue
        (skipped if it["best"]["rejected"] else todo).append(it)
    plans, done, errors, batches = [], [], [], []
    for it in todo:
        try:
            r = actions.replace_file(it["id"], it["best"]["id"], M("main.reason_replaced_bulk"), dry)
            (plans if dry else done).append(r["plan"])
            if r.get("batch_id"):
                batches.append(r["batch_id"])
        except (actions.ActionError, PathError) as e:
            errors.append({"id": it["id"], "path": it["path"], "error": str(e)})
    return {"dry_run": dry, "plan": plans, "done": done, "errors": errors, "batches": batches,
            "skipped_unsure": [{"id": i["id"], "path": i["path"], "similarity": i["best"]["similarity"]} for i in skipped]}


@app.post("/api/actions/remove")
def act_remove(body: dict = Body(...)):
    dry = _dry(body)
    _write_guard(dry)
    ids = [int(i) for i in body.get("ids", [])]
    if not ids:
        raise HTTPException(400, tr("main.no_files_selected"))
    source = body.get("source") if body.get("source") in actions.SOURCES else None
    return actions.remove_files(ids, _reason(body, M("main.reason_removed")),
                                body.get("label") or M("main.label_remove", n=len(ids)), dry, source=source)


@app.post("/api/actions/flag")
def act_flag(body: dict = Body(...)):
    flag = body.get("flag")
    if flag not in ("broken_ok", "reviewed", "keep"):
        raise HTTPException(400, "flag")
    n = actions.set_flag([int(i) for i in body.get("ids", [])], flag, bool(body.get("on", True)))
    return {"ok": True, "count": n}


@app.post("/api/actions/{aid}/undo")
def act_undo(aid: int):
    try:
        return actions.undo_action(aid)
    except (actions.ActionError, PathError) as e:
        raise HTTPException(400, str(e))


@app.post("/api/batches/{bid}/undo")
def batch_undo(bid: int):
    return actions.undo_batch(bid)


def _render_actions(rows: list[dict]) -> list[dict]:
    """Stored reasons, errors and batch labels may be M() markers: show them in the reader's language."""
    for d in rows:
        for k in ("reason", "error", "batch_label"):
            if k in d:
                d[k] = render(d[k])
    return rows


@app.get("/api/actions")
def act_list(limit: int = 200, offset: int = 0):
    con = get_con()
    total = con.execute("SELECT COUNT(*) FROM st.actions").fetchone()[0]
    return {"total": total, "items": _render_actions(actions.actions_list(limit, offset))}


@app.post("/api/notices")
def notice_add(body: dict = Body(...)):
    """Store a UI note for the log. A merged note ("5 images replaced") updates the last
    entry of its group instead of adding a new one."""
    kind = str(body.get("kind") or "info")[:16]
    text = str(body.get("text") or "")[:500]
    sub = str(body.get("sub") or "")[:500]
    grp = str(body.get("group") or "")[:200]
    if not text:
        raise HTTPException(400, tr("main.no_text"))
    con = get_con()
    with tx(con):
        last = con.execute("SELECT id, grp, ts FROM st.notices ORDER BY id DESC LIMIT 1").fetchone()
        if body.get("merged") and last and last["grp"] == grp and time.time() - last["ts"] < 60:
            con.execute("UPDATE st.notices SET text=?, sub=?, count=count+1, ts=? WHERE id=?",
                        (text, sub, time.time(), last["id"]))
        else:
            con.execute("INSERT INTO st.notices(ts, kind, text, sub, grp) VALUES(?,?,?,?,?)",
                        (time.time(), kind, text, sub, grp))
        # keep the table small
        con.execute("DELETE FROM st.notices WHERE id <= (SELECT MAX(id) FROM st.notices) - 5000")
    return {"ok": True}


@app.get("/api/notices")
def notice_list(limit: int = 300):
    con = get_con()
    rows = con.execute("SELECT id, ts, kind, text, sub, count FROM st.notices ORDER BY id DESC LIMIT ?",
                       (max(1, min(limit, 5000)),)).fetchall()
    return {"items": [{**dict(r), "text": render(r["text"]), "sub": render(r["sub"])} for r in rows],
            "total": con.execute("SELECT COUNT(*) FROM st.notices").fetchone()[0]}


@app.get("/api/actions/export.{fmt}")
def act_export(fmt: str):
    rows = _render_actions(actions.actions_list(limit=10_000_000))
    if fmt == "json":
        return Response(json.dumps(rows, ensure_ascii=False, indent=1), media_type="application/json",
                        headers={"Content-Disposition": "attachment; filename=koalasift-protokoll.json"})
    if fmt != "csv":
        raise HTTPException(404)
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";")
    w.writerow(["id", tr("main.csv_batch"), tr("main.csv_time"), tr("main.csv_kind"), tr("main.csv_source"),
                tr("main.csv_target"), tr("main.csv_reason"), tr("main.csv_status"), tr("main.csv_error")])
    for r in rows:
        w.writerow([r["id"], r["batch_id"], time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(r["ts"])),
                    r["kind"], r["src"], r["dst"], r["reason"], r["status"], r["error"] or ""])
    return Response("\ufeff" + buf.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": "attachment; filename=koalasift-protokoll.csv"})


# ---------------------------------------------------------------- module B
@app.get("/api/dupes")
def dupes_list(mode: str = "all", threshold: int | None = None, folder: str | None = None,
               min_size: int = 2, offset: int = 0, limit: int = 50, person: int | None = None):
    t = get_prefs()["similar_threshold"] if threshold is None else max(0, min(12, threshold))
    shas = faces.person_shas(get_con(), person) if person else None
    return dupes.list_groups(t, mode, folder, min_size, offset, limit, shas=shas)


@app.post("/api/dupes/apply")
def dupes_apply(body: dict = Body(...)):
    dry = _dry(body)
    _write_guard(dry)
    try:
        ids = dupes.validate_removal(body.get("groups", []))
    except ValueError as e:
        raise HTTPException(400, str(e))
    if not ids:
        raise HTTPException(400, tr("main.nothing_to_do"))
    return actions.remove_files(ids, _reason(body, M("main.reason_duplicate")), body.get("label") or
                                M("main.label_remove_duplicates", n=len(ids)), dry, source="dupes")


@app.post("/api/dupes/rule/preview")
def dupes_rule_preview(body: dict = Body(...)):
    t = int(body.get("threshold", get_prefs()["similar_threshold"]))
    return dupes.rule_preview(t, body.get("mode", "all"), norm_rel(body.get("keep_folder", "")),
                              norm_rel(body.get("remove_folder", "")))


@app.post("/api/dupes/rule/apply")
def dupes_rule_apply(body: dict = Body(...)):
    dry = _dry(body)
    _write_guard(dry)
    t = int(body.get("threshold", get_prefs()["similar_threshold"]))
    keep, rm = norm_rel(body.get("keep_folder", "")), norm_rel(body.get("remove_folder", ""))
    pv = dupes.rule_preview(t, body.get("mode", "all"), keep, rm)
    ids = [f["id"] for f in pv["remove"]] + pv["preserved"]   # archive files are refused, marked "Skip"
    if not ids:
        raise HTTPException(400, tr("main.rule_no_files"))
    return actions.remove_files(ids, M("main.reason_bulk_rule", keep=keep, remove=rm),
                                M("main.label_bulk_rule", n=len(ids)), dry, source="dupes")


# ---------------------------------------------------------------- cleanup / occ
@app.get("/api/cleanup")
def cleanup_list():
    return {"items": actions.list_cleanup()}


# ---------------------------------------------------------------- curated library
def _lib_call(fn, *a, **kw):
    from . import library
    try:
        return fn(*a, **kw)
    except library.LibraryError as e:
        raise HTTPException(400, tr_marker(str(e)))


def tr_marker(s: str) -> str:
    from .i18n import render
    return render(s)


@app.get("/api/library")
def library_status():
    from . import library
    return library.status()


@app.post("/api/library/naming/preview")
def library_naming_preview(body: dict = Body(default={})):
    """Live preview of the file names of the library copies (same templates as the album export)."""
    from . import library
    return _lib_call(library.names_preview, body.get("naming"))


@app.put("/api/library")
def library_save(body: dict = Body(...)):
    from . import library
    return _lib_call(library.save, body)


@app.delete("/api/library")
def library_forget():
    """Forget the library target and its records; the copied files stay where they are."""
    from . import library
    library.forget()
    return {"ok": True}


@app.get("/api/library/selection")
def library_selection(decision: str = "", reason: str = "", offset: int = 0, limit: int = 200):
    from . import library
    sel = _lib_call(library.selection)
    items = [i for i in sel["items"] if (not decision or i["decision"] == decision)
             and (not reason or i["reason"] == reason or (reason == "confirm" and i["confirm"]))]
    mcounts = sources.media_counts(items)
    items = [i for i in items if sources.media_ok(i)]
    return {"counts": sel["counts"], "reasons": sel["reasons"], "archives": sel["archives"], "total": len(items),
            "items": items[offset:offset + max(1, min(limit, 1000))], "media_counts": mcounts}


@app.post("/api/library/plan")
def library_plan():
    from . import library
    p = _lib_call(library.plan)
    return {k: v for k, v in p.items() if k not in ("new",)} | {"new": p["new"][:200]}


@app.post("/api/library/sync")
def library_sync(body: dict = Body(default={})):
    from . import library
    dry = _dry(body)
    if not dry:
        _write_guard(dry)
    r = _lib_call(library.sync, dry)
    if dry:
        r["plan"]["new"] = r["plan"]["new"][:200]
    return r


@app.get("/api/library/missing")
def library_missing():
    from . import library
    return {"items": library.missing()}


@app.post("/api/library/restore")
def library_restore(body: dict = Body(...)):
    from . import library
    dry = _dry(body)
    if not dry:
        _write_guard(dry)
    ids = [int(i) for i in body.get("ids") or []]
    if not ids:
        raise HTTPException(400, tr("library.nothing_selected"))
    return _lib_call(library.sync, dry, only_restore=ids)


@app.get("/api/library/originals")
def library_originals(rel: str):
    from . import library
    return _lib_call(library.originals, rel)


@app.get("/api/file/{fid}/library")
def file_library(fid: int):
    from . import library
    r = _file_row(fid)
    return {"copy": library.copy_of(r["sha256"]) if r["sha256"] else None}


@app.get("/api/cleanup/replaced")
def cleanup_replaced():
    """Replaced originals per source (kept in .koalasift/replaced on the source or its own folder;
    undo = restore). Offline drives are listed from the action log, marked not connected."""
    from . import replaced
    return replaced.list_kept()


@app.post("/api/cleanup/replaced/delete")
def cleanup_replaced_delete(body: dict = Body(...)):
    """Delete replaced originals for good (confirm: true; the dry run applies). Only the kept files."""
    if body.get("confirm") is not True:
        raise HTTPException(400, tr("analysis.confirm_needed"))
    dry = _dry(body)
    _write_guard(dry)
    try:
        ids = [int(x) for x in body.get("action_ids") or []]
    except (TypeError, ValueError):
        raise HTTPException(400, tr("main.invalid_value", key="action_ids"))
    if not ids:
        raise HTTPException(400, tr("main.invalid_value", key="action_ids"))
    try:
        from . import replaced
        return replaced.delete_kept(ids, dry)
    except replaced.ReplacedError as e:
        raise HTTPException(400, render(str(e)))


@app.get("/api/cleanup/items")
@filtered("items")
def cleanup_items(folder: str = "", source: str = "", since: str = "", until: str = ""):
    """Everything in the cleanup folder with origin, reason, time and size, grouped by day and kind."""
    try:
        return cleanup_view.listing(folder, source, since, until)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get("/api/cleanup/img")
def cleanup_img(path: str, s: str = "s"):
    try:
        p = cleanup_view.image(path, s)
    except PathError as e:
        raise HTTPException(404, str(e))
    except Exception:   # broken original that cannot be decoded: the UI shows a placeholder
        raise HTTPException(415, tr("main.not_displayable"))
    return FileResponse(p, media_type="image/webp", headers={"Cache-Control": "private, max-age=86400"})


@app.post("/api/cleanup/restore")
def cleanup_restore(body: dict = Body(...)):
    dry = _dry(body)
    _write_guard(dry)
    paths = body.get("paths") or []
    if not paths:
        raise HTTPException(400, tr("main.no_files_selected"))
    return cleanup_view.restore(paths, bool(body.get("replaced_ok")), dry)


@app.post("/api/cleanup/dry/clear")
def cleanup_dry_clear():
    return {"ok": True, "cleared": cleanup_view.clear_dry()}


@app.post("/api/cleanup/purge")
def cleanup_purge(body: dict = Body(...)):
    dry = _dry(body)
    _write_guard(dry)
    try:
        return actions.purge(body.get("paths", []), body.get("confirm", ""), dry)
    except (actions.ActionError, PathError) as e:
        raise HTTPException(400, str(e))


@app.get("/api/occ")
def occ_get():
    return occ.pending()


@app.post("/api/occ/clear")
def occ_clear():
    occ.clear()
    return {"ok": True}


@app.post("/api/occ/run")
def occ_run():
    try:
        return {"results": occ.run_via_ssh()}
    except RuntimeError as e:
        raise HTTPException(400, str(e))


# ---------------------------------------------------------------- frontend
if (FRONTEND / "assets").is_dir():
    app.mount("/assets", StaticFiles(directory=FRONTEND / "assets"), name="assets")


def _folders_selected(con) -> int:
    return con.execute("SELECT COUNT(*) FROM scope WHERE included=1").fetchone()[0]


# ---------------------------------------------------------------- "keep"
VIDEO_FILTERS = ("all", "short", "screen", "whatsapp", "similar")


@app.get("/api/videos")
@filtered("items")
def videos_list(filter: str = "all", folder: str = ""):
    """Videos of the current selection with their hints (very short, screen recording,
    WhatsApp, in a duplicate group); counts per filter for the tabs."""
    from .dupes import compute_groups
    from .suggest import video_hints
    if filter not in VIDEO_FILTERS:
        raise HTTPException(400, "filter")
    cat = get_catalog()
    vids = [f for f in cat.files.values() if f.get("media") == "video"
            and (not folder or f["folder"] == folder or f["folder"].startswith(folder + "/"))]
    in_group = {i for g in compute_groups(get_prefs()["similar_threshold"], "all") for i in g["ids"]}
    items, counts = [], {k: 0 for k in VIDEO_FILTERS}
    for f in vids:
        h = video_hints(f)
        h["similar"] = f["id"] in in_group
        if sources.SRC.get() is None or sources.in_filter(f["path"]):
            counts["all"] += 1
            for k in ("short", "screen", "whatsapp", "similar"):
                counts[k] += int(h[k])
        if filter == "all" or h[filter]:
            items.append({**public(f), "hints": h})
    items.sort(key=lambda x: (x.get("taken_at") or "9999", x["path"]))
    return {"items": items, "total": len(items), "counts": counts}


@app.get("/api/kept")
@filtered("items")
def kept_list():
    """All images marked "keep" (in the current folder selection), newest mark first."""
    con = get_con()
    by_path = {f["path"]: f for f in get_catalog().files.values()}
    items, hidden = [], 0
    for path, at in con.execute("SELECT path, at FROM st.file_flags WHERE flag='keep' ORDER BY at DESC"):
        f = by_path.get(path)
        if f is None:
            hidden += 1
            continue
        items.append({**public(f), "kept_at": at})
    return {"items": items, "total": len(items), "hidden": hidden,
            "in_basket_keep": bins.counts(con)["keep"]}


@app.post("/api/kept/remove")
def kept_remove(body: dict = Body(...)):
    """Lift the mark: the images may be suggested and removed again. Whether they count as
    reviewed is a separate mark (see "Reviewed") and stays as it is."""
    ids = [int(i) for i in body.get("ids", [])]
    if not ids:
        raise HTTPException(400, tr("main.no_images_selected"))
    n = actions.set_flag(ids, "keep", False)
    return {"ok": True, "count": n}


# ---------------------------------------------------------------- "reviewed" and review reset
@app.get("/api/reviewed")
@filtered("items")
def reviewed_list(folder: str = "", person: int | None = None, cat: str = "", sub: str = "",
                  since: str = "", until: str = ""):
    try:
        return review_state.listing(folder, person, cat, sub, since, until)
    except ValueError as e:
        raise HTTPException(400, str(e))


def _reset_args(body: dict) -> tuple[dict, bool]:
    scope = body.get("scope") or {}
    if not isinstance(scope, dict):
        raise HTTPException(400, tr("main.invalid_scope"))
    return scope, bool(body.get("include_keep", False))


@app.post("/api/reviewed/preview")
def reviewed_preview(body: dict = Body(...)):
    """How many marks a reset would remove (nothing is changed)."""
    scope, keep = _reset_args(body)
    try:
        return review_state.preview(scope, keep)
    except (ValueError, KeyError) as e:
        raise HTTPException(400, str(e))


@app.post("/api/reviewed/reset")
def reviewed_reset(body: dict = Body(...)):
    """Back into review mode: remove 'reviewed' (and with include_keep also 'keep')
    for a scope. Files, cleanup folder and basket stay untouched; undo via the log."""
    scope, keep = _reset_args(body)
    try:
        return review_state.reset(scope, keep)
    except (ValueError, KeyError) as e:
        raise HTTPException(400, str(e))


# ---------------------------------------------------------------- models and caches
@app.get("/api/models")
def models_list():
    env = {k: os.environ.get(k) for k in ("HOME", "XDG_CACHE_HOME", "HF_HOME", "INSIGHTFACE_HOME",
                                          "TORCH_HOME", "PIP_CACHE_DIR", "TMPDIR")}
    return {"items": models.listing(), "cache_env": env}


@app.delete("/api/models/{key}")
def models_delete(key: str):
    if key not in (*models.MODELS, "cache"):
        raise HTTPException(404)
    job = _active_job(get_con())
    if job and key in models.MODELS and job["kind"] in models.MODELS[key]["jobs"]:
        raise HTTPException(409, tr("main.model_in_use"))
    return {"ok": True, "freed": models.delete(key)}


# ---------------------------------------------------------------- Organize: events
def _event_rows(con) -> list[dict]:
    """Events with the members that are still in the selection (copies count once)."""
    cat = get_catalog()
    titles = events.titles(con)
    present = set(cat.by_sha)
    members: dict[int, list[str]] = defaultdict(list)
    for r in con.execute("SELECT event_id, sha FROM event_files"):
        if r["sha"] in present:
            members[r["event_id"]].append(r["sha"])
    sugg: dict[int, int] = defaultdict(int)
    for r in con.execute("SELECT event_id, COUNT(*) n FROM event_suggest GROUP BY event_id"):
        sugg[r["event_id"]] = r["n"]
    names = {r["id"]: r["name"] for r in con.execute("SELECT id, name FROM st.persons")}
    from . import tags as tags_
    tag_of: dict[str, list[str]] = defaultdict(list)
    removed = {(r[0], r[1]) for r in con.execute("SELECT sha, tag FROM st.tag_removed")}
    for r in con.execute("SELECT sha, tag FROM file_tags"):
        if (r[0], r[1]) not in removed:
            tag_of[r[0]].append(r[1])
    tlabels = tags_.label_map(con) if tag_of else {}
    out = []
    for r in con.execute("SELECT * FROM events ORDER BY start_at DESC"):
        e = events.public(dict(r), titles)
        shas = members.get(e["id"], [])
        if not shas:
            continue
        e["n"] = len(shas)
        cover = e["cover"] if e["cover"] in present else shas[0]
        f = cat.files[cat.by_sha[cover][0]]
        e["cover"], e["cover_thumb"], e["cover_id"] = cover, f.get("thumb"), f["id"]
        e["persons"] = [{"id": pid, "name": names.get(pid), "n": n} for pid, n in json.loads(r["persons"] or "[]")
                        if pid in names]
        e["suggestions"] = sugg.get(e["id"], 0)
        tc = Counter(tg for sh in shas for tg in tag_of.get(sh, ()))
        top = [(k, tlabels.get(k, k), k) for k, n in tc.most_common(6) if n >= max(2, len(shas) // 5)]
        e["name_suggestion"] = events.name_suggestion(dict(r), top)
        e["_shas"] = shas
        out.append(e)
    return out


@app.get("/api/events/status")
def events_status():
    con = get_con()
    r = con.execute("SELECT COUNT(*) n, MAX(built_at) at FROM events").fetchone()
    cat = get_catalog()        # one snapshot: the catalog may be reloaded meanwhile
    undated = sum(1 for s, ids in cat.by_sha.items()
                  if ids[0] in cat.files and not cat.files[ids[0]].get("taken_at"))
    # same count as the list: events that still have members in the current selection
    return {"built": r["at"] is not None, "built_at": r["at"], "events": len(_event_rows(con)),
            "geonames": geo.present(), "geonames_url": geo.URL, "clip": classify.models_present(),
            "suggestions": con.execute("SELECT COUNT(DISTINCT sha) FROM event_suggest").fetchone()[0],
            "undated": undated, "folders_selected": _folders_selected(con),
            "albums": con.execute("SELECT COUNT(*) FROM st.albums").fetchone()[0]}


@app.post("/api/events/build")
def events_build():
    if not _folders_selected(get_con()):
        raise HTTPException(400, tr("main.no_folder_selected"))
    return _create_job("events")


@app.post("/api/events/geonames")
def events_geonames():
    _need("places")
    if geo.present():
        return {"ok": True, "present": True}
    return _create_job("geonames")


@app.get("/api/events")
@filtered("items")
def events_list():
    items = _event_rows(get_con())
    cat = get_catalog()
    for e in items:
        e.pop("_shas")
        f = cat.files.get(e["cover_id"])
        e["path"] = f["path"] if f else ""      # for the source filter
    return {"items": items, "total": len(items)}


@app.get("/api/events/{eid}")
def event_detail(eid: int):
    con = get_con()
    e = next((x for x in _event_rows(con) if x["id"] == eid), None)
    if not e:
        raise HTTPException(404)
    how = {r["sha"]: r["how"] for r in con.execute("SELECT sha, how FROM event_files WHERE event_id=?", (eid,))}
    kept, skipped = albums.kept_paths(con), albums.skipped_paths(con)     # filter "only kept" / no albums for sorted-out
    items = []
    for sha in e.pop("_shas"):
        f = albums._file_of(sha)
        if f:
            items.append({**public(f), "event_how": how.get(sha), "kept": f["path"] in kept, "skipped": f["path"] in skipped})
    items.sort(key=lambda f: (f.get("taken_at") or "9", f["path"]))
    sugg = []
    for r in con.execute("SELECT sha, conf, why FROM event_suggest WHERE event_id=? ORDER BY conf DESC", (eid,)):
        f = albums._file_of(r["sha"])
        if f:
            sugg.append({**public(f), "conf": r["conf"], "why": json.loads(r["why"] or "[]")})
    return {**e, "items": items, "suggested": sugg}


@app.put("/api/events/{eid}")
def event_rename(eid: int, body: dict = Body(...)):
    try:
        events.rename(get_con(), eid, str(body.get("title") or ""))
    except KeyError:
        raise HTTPException(404)
    return {"ok": True}


@app.post("/api/events/{eid}/suggestions")
def event_suggestion(eid: int, body: dict = Body(...)):
    decision = {"confirm": "confirmed", "reject": "rejected"}.get(body.get("decision"))
    if not decision or not body.get("sha"):
        raise HTTPException(400, "decision")
    try:
        events.decide(get_con(), eid, str(body["sha"]), decision)
    except KeyError:
        raise HTTPException(404)
    return {"ok": True}


# ---------------------------------------------------------------- Organize: albums
@app.get("/api/albums")
def albums_list():
    items = albums.listing(get_con())
    return {"items": items, "total": len(items)}


@app.post("/api/albums")
def albums_create(body: dict = Body(...)):
    con = get_con()
    shas: list[str] = []
    if body.get("event_id"):
        e = next((x for x in _event_rows(con) if x["id"] == int(body["event_id"])), None)
        if not e:
            raise HTTPException(404)
        shas = e["_shas"]
    try:
        aid = albums.create(con, str(body.get("name") or ""), shas, [int(i) for i in body.get("ids") or []])
    except ValueError:
        raise HTTPException(400, tr("main.album_name_missing"))
    return {"id": aid}


@app.get("/api/albums/proposals")
def album_proposals():
    """Suggested albums (events, places, persons): created only on confirmation or drop."""
    return {"items": albums.proposals(get_con())}


@app.post("/api/albums/proposal")
def album_from_proposal(body: dict = Body(...)):
    """Create a suggested album: with ids only those pictures (dropped onto the suggestion),
    else all pictures of the event / place / person. Sorted-out pictures are left out."""
    con = get_con()
    kind, key = body.get("kind"), str(body.get("key") or "")
    name = str(body.get("name") or "").strip()
    try:
        shas = albums.proposal_shas(con, kind, key) if not body.get("ids") else []
    except (TypeError, ValueError):
        raise HTTPException(400, tr("main.invalid_value", key="kind"))
    ids = [int(i) for i in body.get("ids") or []]
    cat = get_catalog()
    skipped = albums.skipped_paths(con)
    if ids:
        keep_ids = [i for i in ids if (f := cat.files.get(i)) and f["path"] not in skipped]
        out_ids = [i for i in ids if i not in keep_ids]
    else:
        paths_of = {}
        for f in cat.files.values():
            paths_of.setdefault(f["sha256"], []).append(f["path"])
        out_ids = []
        shas = [s_ for s_ in shas if not all(p in skipped for p in paths_of.get(s_, []))]
        keep_ids = []
    try:
        aid = albums.create(con, name, shas, keep_ids)
    except ValueError:
        raise HTTPException(400, tr("main.album_name_missing"))
    n = con.execute("SELECT COUNT(*) FROM st.album_items WHERE album_id=?", (aid,)).fetchone()[0]
    return {"id": aid, "n": n, "skipped_ids": out_ids}


@app.get("/api/albums/{aid}")
def album_detail(aid: int):
    d = albums.detail(get_con(), aid)
    if not d:
        raise HTTPException(404)
    return d


@app.put("/api/albums/{aid}")
def album_rename(aid: int, body: dict = Body(...)):
    """Rename and / or set the shortcut (keyslot 1-9, null = none)."""
    con = get_con()
    if not con.execute("SELECT 1 FROM st.albums WHERE id=?", (aid,)).fetchone():
        raise HTTPException(404)
    if "name" in body:
        try:
            albums.rename(con, aid, str(body.get("name") or ""))
        except ValueError:
            raise HTTPException(400, tr("main.album_name_missing"))
    if "keyslot" in body:
        try:
            albums.set_keyslot(con, aid, body.get("keyslot"))
        except (TypeError, ValueError):
            raise HTTPException(400, tr("main.invalid_value", key="keyslot"))
    return {"ok": True}


@app.delete("/api/albums/{aid}")
def album_delete(aid: int):
    albums.delete(get_con(), aid)
    return {"ok": True}


@app.post("/api/albums/{aid}/items")
def album_items(aid: int, body: dict = Body(...)):
    con = get_con()
    if not con.execute("SELECT 1 FROM st.albums WHERE id=?", (aid,)).fetchone():
        raise HTTPException(404)
    add = [int(i) for i in body.get("add") or []]
    if body.get("event") is not None:           # a whole event dropped onto the album
        for (sha,) in con.execute("SELECT sha FROM event_files WHERE event_id=?", (int(body["event"]),)):
            f = albums._file_of(sha)
            if f and f["id"] not in add:
                add.append(f["id"])
    skipped_ids: list[int] = []
    if add and body.get("check_skipped"):        # album sidebar: sorted-out pictures do not go into albums
        cat = get_catalog()
        sk = albums.skipped_paths(con)
        skipped_ids = [i for i in add if (f := cat.files.get(i)) and f["path"] in sk]
        add = [i for i in add if i not in skipped_ids]
    r = albums.change(con, aid, add, [int(i) for i in body.get("remove") or []])
    r["skipped_ids"] = skipped_ids
    return r


@app.put("/api/albums/{aid}/order")
def album_order(aid: int, body: dict = Body(...)):
    """Manual order (drag and drop in the album view): file ids in the new order."""
    con = get_con()
    if not con.execute("SELECT 1 FROM st.albums WHERE id=?", (aid,)).fetchone():
        raise HTTPException(404)
    return {"n": albums.reorder(con, aid, [int(i) for i in body.get("ids") or []])}


@app.post("/api/albums/{aid}/suggestion")
def album_take_suggestion(aid: int, body: dict = Body(...)):
    """Add the pictures of a suggestion (event or place) - only on the user's click."""
    con = get_con()
    if not con.execute("SELECT 1 FROM st.albums WHERE id=?", (aid,)).fetchone():
        raise HTTPException(404)
    kind = body.get("kind")
    if kind not in ("event", "place"):
        raise HTTPException(400, tr("main.invalid_value", key="kind"))
    ids = albums.suggestion_ids(con, aid, kind, body.get("key"))
    return albums.change(con, aid, ids, [])


@app.get("/api/file/{fid}/albums")
def file_albums(fid: int):
    return {"albums": albums.of_file(get_con(), fid)}


# ---------------------------------------------------------------- album export (folders)
def _export_call(fn, *a, **kw):
    from . import library
    try:
        return fn(*a, **kw)
    except library.LibraryError as e:
        raise HTTPException(400, tr_marker(str(e)))


@app.get("/api/album-export")
def album_export_status():
    from . import album_export
    return album_export.status()


@app.put("/api/album-export")
def album_export_save(body: dict = Body(...)):
    from . import album_export
    return _export_call(album_export.save, body)


@app.post("/api/album-export/preview")
def album_export_preview(body: dict = Body(default={})):
    from . import album_export
    p = _export_call(album_export.plan, body.get("albums") or None)
    p["new"] = p["new"][:200]
    return p


@app.get("/api/albums/{aid}/naming")
def album_naming_get(aid: int):
    """File names of the exported copies of this album (live preview of the first five)."""
    from . import album_export
    return _export_call(album_export.names_preview, aid, None)


@app.put("/api/albums/{aid}/naming")
def album_naming_put(aid: int, body: dict = Body(...)):
    from . import album_export
    if not get_con().execute("SELECT 1 FROM st.albums WHERE id=?", (aid,)).fetchone():
        raise HTTPException(404)
    _export_call(album_export.save_naming, aid, body.get("naming") or {})
    return _export_call(album_export.names_preview, aid, None)


@app.get("/api/albums/{aid}/export-options")
def album_options_get(aid: int):
    """Export options of this album (HEIC -> JPEG, smaller, without GPS); copies only."""
    from . import album_export
    if not get_con().execute("SELECT 1 FROM st.albums WHERE id=?", (aid,)).fetchone():
        raise HTTPException(404)
    return album_export.options_info(get_con(), aid)


@app.put("/api/albums/{aid}/export-options")
def album_options_put(aid: int, body: dict = Body(...)):
    from . import album_export
    if not get_con().execute("SELECT 1 FROM st.albums WHERE id=?", (aid,)).fetchone():
        raise HTTPException(404)
    return _export_call(album_export.save_options, aid, body.get("options") or {})


@app.post("/api/albums/{aid}/naming/preview")
def album_naming_preview(aid: int, body: dict = Body(...)):
    """Live preview of a naming that is not saved yet."""
    from . import album_export
    return _export_call(album_export.names_preview, aid, body.get("naming") or {})


@app.post("/api/albums/{aid}/export-folder")
def album_export_new_folder(aid: int):
    """"Export into a new folder" (after the naming changed: copies already written stay)."""
    from . import album_export
    if not get_con().execute("SELECT 1 FROM st.albums WHERE id=?", (aid,)).fetchone():
        raise HTTPException(404)
    return {"folder": album_export.new_folder(get_con(), aid)}


@app.post("/api/album-export/run")
def album_export_run(body: dict = Body(default={})):
    """Write the album folders (with the dry run switch on: only the plan)."""
    from . import album_export
    dry = _dry(body)
    if not dry:
        _write_guard(dry)
    return _export_call(album_export.run, dry, body.get("albums") or None)


# ---------------------------------------------------------------- Organize: folder structure
@app.get("/api/structure/options")
def structure_options():
    prefs = get_prefs()
    libs = [sources.public(lib) for lib in settings.libraries]
    return {"sources": libs, "template": prefs.get("organize_template") or organize.DEFAULT_TEMPLATE,
            "default_template": organize.DEFAULT_TEMPLATE, "tokens": list(organize.TOKENS),
            "source": prefs.get("organize_source") or "", "base": prefs.get("organize_base") or ""}


def _structure_plan(body: dict) -> dict:
    try:
        return organize.plan(str(body.get("source") or ""), str(body.get("base") or ""),
                             str(body.get("template") or ""), body.get("events") or None)
    except organize.PlanError as e:
        raise HTTPException(400, render(str(e.args[0])))


@app.post("/api/structure/preview")
def structure_preview(body: dict = Body(...)):
    p = _structure_plan(body)
    set_prefs({"organize_template": p["template"], "organize_source": p["source"],
               "organize_base": str(body.get("base") or "")})
    return p


@app.post("/api/structure/apply")
def structure_apply(body: dict = Body(...)):
    dry = _dry(body)
    _write_guard(dry)
    p = _structure_plan(body)
    if dry:
        return {"dry_run": True, **p}
    if not p["moves"]:
        raise HTTPException(400, tr("main.nothing_to_organize"))
    res = actions.organize_files(p["moves"], organize.target_folders(p),
                                 M("main.label_organize", n=len(p["moves"])))
    return {**res, "counts": p["counts"], "skips": p["skips"]}


# ---------------------------------------------------------------- module C: suggestions
@app.get("/api/suggest/status")
def suggest_status():
    con = get_con()
    prefs = get_prefs(con)
    todo = classify.todo(con)
    scope_shas = {f["sha256"] for f in get_catalog().files.values()}
    done = sum(1 for r in con.execute("SELECT sha FROM ai_scan WHERE ver=?", (classify.AI_VER,)) if r[0] in scope_shas)
    rate = prefs.get("ai_rate") or 0
    assumed = rate <= 0
    if assumed:
        rate = 8.0 * max(1, prefs["ai_workers"])
    return {"models": classify.models_present(), "model_url": classify.BASE_URL, "model_mb": 150,
            "images_in_scope": len(scope_shas), "done": done, "to_process": len(todo),
            "seconds": int(len(todo) / rate), "rate": rate, "rate_assumed": assumed,
            "min_score": prefs["suggest_min_score"], "folders_selected": _folders_selected(con)}


@app.post("/api/suggest/models")
def suggest_models():
    if classify.models_present():
        return {"ok": True, "present": True}
    return _create_job("clipmodels")


@app.post("/api/suggest/start")
def suggest_start():
    _need("clip")
    if not classify.models_present():
        raise HTTPException(409, tr("main.classify_models_missing"))
    if not get_con().execute("SELECT COUNT(*) FROM scope WHERE included=1").fetchone()[0]:
        raise HTTPException(400, tr("main.no_folder_selected"))
    return _create_job("classify")


@app.get("/api/suggest")
@filtered("items")
def suggest_list(cat: str = "", sub: str = "", folder: str | None = None, person: int | None = None,
                 offset: int = 0, limit: int = 5000, level: str = ""):
    shas = faces.person_shas(get_con(), person) if person else None
    r = suggest.compute(norm_rel(folder) if folder else None, shas)
    wa = r.pop("whatsapp")
    if cat == "whatsapp":
        items = [i for i in wa if not sub or i["sub"] == sub]
    else:
        items = [i for i in r["items"] if (not cat or i["category"] == cat)
                 and (not level or i.get("level") == level)]
    return {**r, "total": len(items), "items": items[offset: offset + limit]}


# ---------------------------------------------------------------- learning detection (learn.py)
@app.get("/api/learn/status")
def learn_status():
    return learn.status(get_con())


@app.post("/api/learn/example")
def learn_example(body: dict = Body(...)):
    """{id, category, positive, source?}: one decision as example; positive=null removes it."""
    f = get_catalog().files.get(int(body.get("id") or 0))
    if not f:
        raise HTTPException(404, tr("actions.file_not_found"))
    if not learn.learn_cat(str(body.get("category") or "")):
        raise HTTPException(400, "category")
    con = get_con()
    with tx(con):
        if body.get("positive") is None:
            learn.remove_example(con, f["sha256"], body["category"])
            return {"ok": True, "removed": True}
        r = learn.add_example(con, f["sha256"], body["category"], bool(body["positive"]),
                              str(body.get("source") or "decision"))
    return {"ok": True, **r}


@app.post("/api/learn/train")
def learn_train():
    con = get_con()
    with tx(con):
        row = con.execute("SELECT id FROM jobs WHERE kind='learn' AND status IN ('queued','running')").fetchone()
        if row:
            return {"id": row[0], "already": True}
        now = time.time()
        cur = con.execute("INSERT INTO jobs(kind, status, params, created_at, updated_at) VALUES('learn','queued','{}',?,?)",
                          (now, now))
    return {"id": cur.lastrowid}


@app.post("/api/learn/reset")
def learn_reset(body: dict = Body(default={})):
    cat = body.get("category") or None
    if cat and not learn.learn_cat(cat):
        raise HTTPException(400, "category")
    con = get_con()
    with tx(con):
        n = learn.reset(con, cat)
    return {"ok": True, "removed": n}


@app.get("/api/learn/uncertain")
def learn_uncertain(cat: str = "meme", limit: int = 60):
    """The pictures the detection is least sure about, first: a click on yes/no teaches most there."""
    c = learn.learn_cat(cat)
    if not c:
        raise HTTPException(400, "category")
    con = get_con()
    cat_ = get_catalog()
    done = {r[0] for r in con.execute("SELECT sha FROM st.learn_examples WHERE category=?", (c,))}
    files: dict[str, dict] = {}
    for f in cat_.files.values():
        if f["sha256"] not in done and sources.in_filter(f["path"]):
            files.setdefault(f["sha256"], f)
    got, total, has_model = learn.uncertain(con, c, list(files), max(1, min(500, limit)))
    items = [{**public(files[s_]), "p": round(p, 3)} for s_, p in got]
    return {"items": items, "total": total, "model": has_model, "category": c}


# ---------------------------------------------------------------- review mode
@app.get("/api/review")
def review_list(folder: str = "", recursive: bool = True, person: int | None = None, cat: str = "",
                sub: str = "", unreviewed: bool = False, sort: str = "date", offset: int = 0,
                limit: int | None = None, kept: bool = False, noalbum: bool = False, year: str = "",
                event: int | None = None, place: str = "", scene: str = "", inbox: bool = False, bbox: str = "",
                tag: str = ""):
    """Images for review mode, filtered by folder, person, suggestion category
    (or the WhatsApp cluster with an optional sub group) and 'not reviewed yet' (no
    'reviewed' flag and not in one of the two review basket columns).
    offset/limit: one page of the (sorted) list - large libraries are loaded page by page
    (limit=0: only the numbers). The source filter (top bar) is applied before counting."""
    con = get_con()
    cat_ = get_catalog()
    folder = norm_rel(folder) if folder else ""
    shas = faces.person_shas(con, person) if person else None
    if cat:
        r = suggest.compute(folder or None, shas)
        if cat == "whatsapp":
            ids = {i["id"]: i for i in r["whatsapp"] if not sub or i["sub"] == sub}
        else:
            ids = {i["id"]: i for i in r["items"] if i["category"] == cat or cat == "any"}
        items = [Row({**cat_.files[i], "_s": ids[i]}) for i in ids]
    else:
        items = [f for f in cat_.files.values()
                 if (not folder or f["folder"] == folder or (recursive and f["folder"].startswith(folder + "/")))
                 and (shas is None or f["sha256"] in shas)]
    flags: dict[str, set[str]] = {}
    # only 'reviewed' counts as seen; 'keep' (protection) is a separate mark
    for p, fl in con.execute("SELECT path, flag FROM st.file_flags WHERE flag='reviewed'"):
        flags.setdefault(p, set()).add(fl)
    binned = bins.paths(con)
    items = [f for f in items if sources.in_filter(f["path"])]      # source filter (top bar)
    if tag:                                                           # automatic tag (tags.py)
        from . import tags
        key = tags.match_key(con, tag) or tag
        tshas = tags.shas_with(con, key)
        items = [f for f in items if f["sha256"] in tshas]
    if bbox:                                                          # map: pictures inside a drawn rectangle
        from . import mapview
        bb = mapview.parse_bbox(bbox)
        if bb is None:
            raise HTTPException(400, tr("main.invalid_value", key="bbox"))
        items = [f for f in items if mapview.in_bbox(f, bb)]
    items = _review_more_filters(con, items, kept, noalbum, year, event, place, scene)
    if inbox:                                                         # inbox: new since last time
        from . import inbox as inbox_
        newp = inbox_.new_paths(con)
        items = [f for f in items if f["path"] in newp]
    mcounts = sources.media_counts(items)
    items = [f for f in items if sources.media_ok(f)]
    total_all = len(items)
    seen = lambda f: f["path"] in flags or f["path"] in binned  # noqa: E731
    if unreviewed:
        items = [f for f in items if not seen(f)]
    if sort == "path":
        items.sort(key=lambda f: f["path"])
    elif cat == "whatsapp":
        order = {k: n for n, k in enumerate(suggest.WA_SUBS)}
        items.sort(key=lambda f: (order.get(f["_s"]["sub"], 9), -(f["_s"].get("score") or 0), f["path"]))
    else:
        items.sort(key=lambda f: (f.get("taken_at") or "", f["path"]), reverse=True)
    offset = max(0, offset)
    end = len(items) if limit is None else offset + max(0, limit)
    page = items[offset:end]
    # series (film strip) over the neighbours of the page, so a series that starts before
    # the page keeps its numbers; series ids stay unique across pages (first index)
    lo = offset
    while lo > 0 and _related(items[lo - 1], items[lo]):
        lo -= 1
    hi = min(len(items), end)
    while 0 < hi < len(items) and _related(items[hi - 1], items[hi]):
        hi += 1
    series = _series(items, lo, hi)
    _series_best(con, items, series)
    out = []
    for k, f in enumerate(page, start=offset):
        d = public(f)
        d["reviewed"] = seen(f)
        d["bin"] = binned.get(f["path"])
        if "_s" in f:
            s_ = f["_s"]
            d.update(category=s_.get("category"), score=s_.get("score"), reasons=s_.get("reasons", []),
                     sub=s_.get("sub"), wa_reasons=s_.get("wa_reasons"))
        if k in series:
            d.update(series[k])
        out.append(d)
    return {"items": out, "total": len(items), "offset": offset, "total_unfiltered": total_all,
            "reviewed": sum(1 for f in items if seen(f)), "media_counts": mcounts}


def _review_more_filters(con, items: list, kept: bool, noalbum: bool, year: str, event: int | None, place: str,
                         scene: str = "") -> list:
    """Filters for sorting into albums: only kept / included pictures ("Keep" mark or the keep
    column of the basket), pictures in no album yet, year, event, scene, place."""
    if kept:
        k = {p for (p,) in con.execute("SELECT path FROM st.file_flags WHERE flag='keep'")}
        k |= {p for (p,) in con.execute("SELECT path FROM st.review_bin WHERE bin='keep'")}
        items = [f for f in items if f["path"] in k]
    if noalbum:
        inalb = {s_ for (s_,) in con.execute("SELECT DISTINCT sha FROM st.album_items")}
        items = [f for f in items if f["sha256"] not in inalb]
    if year:
        items = [f for f in items if (f.get("taken_at") or "")[:4] == year]
    if scene:
        shas = {s_ for (s_,) in con.execute("SELECT ef.sha FROM event_files ef JOIN events e ON e.id = ef.event_id "
                                            "WHERE e.scene = ?", (scene,))}
        items = [f for f in items if f["sha256"] in shas]
    if event is not None or place:
        if event is not None:
            shas = {s_ for (s_,) in con.execute("SELECT sha FROM event_files WHERE event_id=?", (event,))}
        else:
            shas = {s_ for (s_,) in con.execute("SELECT ef.sha FROM event_files ef JOIN events e ON e.id = ef.event_id "
                                                "WHERE e.place = ?", (place,))}
        items = [f for f in items if f["sha256"] in shas]
    return items


@app.get("/api/review/facets")
def review_facets():
    """Choices for the review filters year / event / place (with counts, one per content)."""
    con = get_con()
    cat = get_catalog()
    years: dict[str, int] = defaultdict(int)
    for sha, ids in cat.by_sha.items():
        f = cat.files.get(ids[0])
        if f and f.get("taken_at"):
            years[f["taken_at"][:4]] += 1
    rows = _event_rows(con)
    evs = [{"id": e["id"], "title": e["title"], "n": e["n"], "place": e.get("place") or ""} for e in rows]
    places: dict[str, int] = defaultdict(int)
    scenes: dict[str, list] = {}
    for e in rows:
        if e.get("place"):
            places[e["place"]] += e["n"]
        if e.get("scene"):
            sc = scenes.setdefault(e["scene"], [e.get("scene_label") or e["scene"], 0])
            sc[1] += e["n"]
    return {"years": [{"year": y, "n": n} for y, n in sorted(years.items(), reverse=True)],
            "events": evs, "places": [{"place": p, "n": n} for p, n in sorted(places.items())],
            "scenes": [{"scene": k, "label": v[0], "n": v[1]} for k, v in sorted(scenes.items(), key=lambda kv: kv[1][0])]}


def _ts(v):
    try:
        return dt.datetime.fromisoformat(v).timestamp() if v else None
    except (TypeError, ValueError):
        return None


def _related(a: dict, b: dict, max_gap: float = 10, max_dist: int = 8) -> bool:
    """Neighbours in the review mode order belong to one series when they were taken
    within a few seconds or look nearly the same (perceptual hash)."""
    ta, tb = _ts(a.get("taken_at")), _ts(b.get("taken_at"))
    if ta is not None and tb is not None and abs(ta - tb) <= max_gap:
        return True
    pa, pb = a.get("phash"), b.get("phash")
    if pa is not None and pb is not None:
        return ((pa ^ pb) & 0xFFFFFFFFFFFFFFFF).bit_count() <= max_dist
    return False


def _series(items: list, lo: int = 0, hi: int | None = None) -> dict[int, dict]:
    """Film strip: consecutive related images (items[lo:hi], lo/hi at series borders) get a
    series id (index of its first image + 1), size and position."""
    hi = len(items) if hi is None else hi
    out: dict[int, dict] = {}
    start = lo
    for i in range(lo + 1, hi + 1):
        if i < hi and _related(items[i - 1], items[i]):
            continue
        if i - start >= 2:
            for k in range(start, i):
                out[k] = {"series": start + 1, "series_n": i - start, "series_pos": k - start + 1}
        start = i
    return out



def _series_best(con, items: list, series: dict[int, dict]) -> None:
    """Mark the best picture of each series (quality.py): series_best + short reasons."""
    from . import quality
    groups: dict[int, list[int]] = {}
    for k, s_ in series.items():
        groups.setdefault(s_["series"], []).append(k)
    for ks in groups.values():
        try:
            best, why = quality.best_of(con, [items[k] for k in ks])
        except Exception:
            continue
        for k in ks:
            if items[k]["id"] == best:
                series[k] = {**series[k], "series_best": True, "best_reasons": [render(r) for r in why]}


# ---------------------------------------------------------------- review basket
@app.get("/api/bins")
@filtered("remove", "keep")
def bins_list(person: int | None = None):
    return bins.listing(person)


@app.get("/api/bins/counts")
def bins_counts():
    return bins.counts()


SOURCES = ("review", "suggestion", "person", "similar")


@app.post("/api/bins/put")
def bins_put(body: dict = Body(...)):
    b = body.get("bin")
    if b not in (*bins.BINS, None):
        raise HTTPException(400, "bin")
    src = body.get("source") if body.get("source") in SOURCES else None
    ids = [int(i) for i in body.get("ids", [])]
    n = bins.put(ids, b, src)
    lc = learn.learn_cat(str(body.get("learn") or ""))
    if lc and b in ("keep", "remove"):        # a decision in a suggestion list is an example
        con = get_con()
        cat_ = get_catalog()
        with tx(con):
            for i in ids:
                if f := cat_.files.get(i):
                    learn.add_example(con, f["sha256"], lc, b == "remove")
    return {"ok": True, "count": n}


@app.post("/api/bins/person")
def bins_person(body: dict = Body(...)):
    """All images of a person into a bin (preview=true only counts)."""
    if body.get("bin") not in bins.BINS:
        raise HTTPException(400, "bin")
    pid = int(body.get("person", 0))
    if not get_con().execute("SELECT 1 FROM st.persons WHERE id=?", (pid,)).fetchone():
        raise HTTPException(404, tr("main.person_not_found"))
    return bins.put_person(pid, body["bin"], bool(body.get("preview")))


@app.post("/api/bins/apply")
def bins_apply(body: dict = Body(...)):
    dry = _dry(body)
    _write_guard(dry)
    ids = [int(i) for i in body.get("ids", [])]
    if not ids:
        raise HTTPException(400, tr("main.no_images_selected"))
    return bins.apply(ids, dry)


@app.post("/api/bins/finish")
def bins_finish(body: dict = Body(default={})):
    ids = body.get("ids")
    return {"ok": True, "count": bins.finish_keep([int(i) for i in ids] if ids else None)}


# ---------------------------------------------------------------- module D: faces / persons
MARKS = ("keep", "unimportant", "neutral")


@app.get("/api/faces/status")
def faces_status():
    con = get_con()
    prefs = get_prefs(con)
    backend = faces.current_backend(con)
    todo = faces.todo(con, backend)
    scope_shas = {f["sha256"] for f in get_catalog().files.values()}
    done = con.execute("SELECT sha FROM face_scan WHERE ver=? AND IFNULL(backend, 'insightface')=?",
                       (faces.FACE_VER, backend)).fetchall()
    rate = prefs.get("face_rate") or 0
    assumed = rate <= 0
    if assumed:
        rate = 1.0 * max(1, prefs["face_workers"])
    return {
        "backend": backend, "backends": {b: faces.models_present(b) for b in faces.BACKENDS},
        "models": faces.models_present(backend), "model_url": "\n".join(faces.model_urls(backend)),
        "model_mb": faces.MODEL_MB[backend],
        "images_in_scope": len(scope_shas),
        "done": sum(1 for r in done if r[0] in scope_shas),
        "to_process": len(todo), "seconds": int(len(todo) / rate), "rate": rate, "rate_assumed": assumed,
        "faces": con.execute("SELECT COUNT(*) FROM faces").fetchone()[0],
        "persons": con.execute("SELECT COUNT(*) FROM st.persons").fetchone()[0],
        "workers": prefs["face_workers"],
        "folders_selected": _folders_selected(con),
    }


@app.post("/api/faces/models")
def faces_models():
    if faces.models_present():
        return {"ok": True, "present": True}
    return _create_job("models")


@app.post("/api/faces/backend")
def faces_backend(body: dict = Body(...)):
    """Choose the face model. Switching removes the faces of the old model; persons keep their
    names and marks and get their faces back by position on the next face run."""
    new = body.get("backend")
    if new not in faces.BACKENDS:
        raise HTTPException(400, tr("main.invalid_value", key="backend"))
    con = get_con()
    job = _active_job(con)
    if job and job["kind"] in ("faces", "models"):
        raise HTTPException(409, tr("main.model_in_use"))
    with tx(con):
        res = faces.switch_backend(con, new)
    return res | {"models": faces.models_present(new)}


@app.post("/api/faces/start")
def faces_start():
    _need("faces")
    if not faces.models_present():
        raise HTTPException(409, tr("main.face_models_missing"))
    if not get_con().execute("SELECT COUNT(*) FROM scope WHERE included=1").fetchone()[0]:
        raise HTTPException(400, tr("main.no_folder_selected"))
    return _create_job("faces")


def _person_rows(con) -> dict[int, dict]:
    """Persons with their faces in the current selection; cover = chosen face or best face."""
    scope = {f["sha256"] for f in get_catalog().files.values()}
    persons = {r["id"]: {**dict(r), "faces": 0, "images": set(), "cover_face": None, "_best": -1.0}
               for r in con.execute("SELECT * FROM st.persons")}
    for r in con.execute("SELECT f.id, f.sha, f.idx, f.score, p.person_id FROM faces f "
                         "JOIN st.face_person p ON p.face = f.sha || ':' || f.idx WHERE p.how != 'rejected'"):
        pr = persons.get(r["person_id"])
        if pr is None or r["sha"] not in scope:
            continue
        pr["faces"] += 1
        pr["images"].add(r["sha"])
        rank = 9.0 if pr["cover"] == f"{r['sha']}:{r['idx']}" else r["score"]
        if rank > pr["_best"]:
            pr["cover_face"], pr["_best"] = r["id"], rank
    return persons


def _person_public(p: dict) -> dict:
    by_sha = get_catalog().by_sha       # images = files in the selection (copies count, like in the views)
    return {"id": p["id"], "name": p["name"], "mark": p["mark"], "faces": p["faces"], "main": bool(p.get("main")),
            "images": sum(len(by_sha.get(s, ())) for s in p["images"]), "cover_face": p["cover_face"]}


@app.get("/api/persons")
def persons_list(show: str = "all", min_images: int = 1):
    con = get_con()
    out = [_person_public(p) for p in _person_rows(con).values() if len(p["images"]) >= min_images]
    if show == "named":
        out = [p for p in out if p["name"]]
    elif show == "unnamed":
        out = [p for p in out if not p["name"]]
    elif show in MARKS:
        out = [p for p in out if p["mark"] == show]
    out.sort(key=lambda p: (p["name"] is None, -p["images"], (p["name"] or "").lower()))
    return {"items": out}


@app.get("/api/persons/{pid}")
def person_detail(pid: int):
    con = get_con()
    p = _person_rows(con).get(pid)
    if not p:
        raise HTTPException(404)
    cat = get_catalog()
    items = [f for f in cat.files.values() if f["sha256"] in p["images"]]
    items.sort(key=lambda f: (f.get("taken_at") or "", f["path"]), reverse=True)
    return {**_person_public(p), "items": [public(f) for f in items]}


@app.get("/api/persons/{pid}/faces")
def person_faces(pid: int, limit: int = 500):
    con = get_con()
    scope = {}
    for f in get_catalog().files.values():
        scope.setdefault(f["sha256"], f["id"])
    out = []
    for r in con.execute("SELECT f.id, f.sha, f.idx, f.score, p.how FROM faces f JOIN st.face_person p "
                         "ON p.face = f.sha || ':' || f.idx WHERE p.person_id=? AND p.how != 'rejected' "
                         "ORDER BY f.score DESC", (pid,)):
        if r["sha"] in scope:
            out.append({"face": r["id"], "key": f"{r['sha']}:{r['idx']}", "file_id": scope[r["sha"]],
                        "score": r["score"], "how": r["how"]})
    return {"items": out[:limit], "total": len(out)}


@app.put("/api/persons/{pid}")
def person_update(pid: int, body: dict = Body(...)):
    con = get_con()
    if not con.execute("SELECT 1 FROM st.persons WHERE id=?", (pid,)).fetchone():
        raise HTTPException(404)
    with tx(con):
        if "name" in body:
            name = (str(body["name"] or "").strip() or None)
            if name and len(name) > 80:
                raise HTTPException(400, tr("main.name_too_long"))
            con.execute("UPDATE st.persons SET name=? WHERE id=?", (name, pid))
        if "mark" in body:
            if body["mark"] not in MARKS:
                raise HTTPException(400, "mark")
            con.execute("UPDATE st.persons SET mark=? WHERE id=?", (body["mark"], pid))
        if "main" in body:          # main person (curated library: folder for pictures with several persons)
            con.execute("UPDATE st.persons SET main=? WHERE id=?", (1 if body["main"] else 0, pid))
        if "cover" in body:
            r = con.execute("SELECT sha, idx FROM faces WHERE id=?", (int(body["cover"]),)).fetchone()
            if r:
                con.execute("UPDATE st.persons SET cover=? WHERE id=?", (f"{r['sha']}:{r['idx']}", pid))
    return person_detail(pid) | {"items": None}


@app.post("/api/persons/merge")
def persons_merge(body: dict = Body(...)):
    """Merge source persons into target. The target keeps its name (or takes the first source name)."""
    con = get_con()
    target = int(body["target"])
    sources = [int(x) for x in body.get("sources", []) if int(x) != target]
    t = con.execute("SELECT * FROM st.persons WHERE id=?", (target,)).fetchone()
    if not t or not sources:
        raise HTTPException(400, tr("main.merge_target_missing"))
    with tx(con):
        for sid in sources:
            s = con.execute("SELECT * FROM st.persons WHERE id=?", (sid,)).fetchone()
            if not s:
                continue
            if not t["name"] and s["name"]:
                con.execute("UPDATE st.persons SET name=? WHERE id=?", (s["name"], target))
                t = con.execute("SELECT * FROM st.persons WHERE id=?", (target,)).fetchone()
            if t["mark"] == "neutral" and s["mark"] != "neutral":
                con.execute("UPDATE st.persons SET mark=? WHERE id=?", (s["mark"], target))
                t = con.execute("SELECT * FROM st.persons WHERE id=?", (target,)).fetchone()
            con.execute("UPDATE st.face_person SET person_id=? WHERE person_id=? AND how != 'rejected'",
                        (target, sid))
            con.execute("DELETE FROM st.face_person WHERE person_id=? AND how='rejected'", (sid,))
            con.execute("DELETE FROM st.persons WHERE id=?", (sid,))
    return {"ok": True, "target": target}


@app.post("/api/persons/{pid}/faces/remove")
def person_faces_remove(pid: int, body: dict = Body(...)):
    """'Not this person': the faces leave the person and are not assigned automatically again."""
    con = get_con()
    keys = []
    for fid in body.get("faces", []):
        r = con.execute("SELECT sha, idx FROM faces WHERE id=?", (int(fid),)).fetchone()
        if r:
            keys.append(f"{r['sha']}:{r['idx']}")
    with tx(con):
        for k in keys:
            con.execute("UPDATE st.face_person SET how='rejected', at=? WHERE face=? AND person_id=?",
                        (time.time(), k, pid))
    return {"ok": True, "removed": len(keys)}


@app.post("/api/file/{fid}/rebuild")
def file_rebuild(fid: int):
    """'Rebuild thumbnail' in the big view: index entry, thumbnail and preview from the original."""
    try:
        out = actions.rebuild_file(get_con(), fid)
    except actions.ActionError as e:
        raise HTTPException(400, str(e))
    return {**out, "file": file_detail(fid)}


@app.post("/api/maintenance/repair_replaced")
def maintenance_repair_replaced():
    return actions.repair_replaced()


@app.get("/api/file/{fid}/faces")
def file_faces(fid: int):
    con = get_con()
    r = _file_row(fid)
    out = []
    for f in con.execute("SELECT f.id, f.idx, f.x, f.y, f.w, f.h, f.score, p.person_id, p.how, ps.name, ps.mark "
                         "FROM faces f LEFT JOIN st.face_person p ON p.face = f.sha || ':' || f.idx "
                         "AND p.how != 'rejected' LEFT JOIN st.persons ps ON ps.id = p.person_id "
                         "WHERE f.sha=? ORDER BY f.idx", (r["sha256"],)):
        out.append(dict(f))
    scanned = con.execute("SELECT 1 FROM face_scan WHERE sha=?", (r["sha256"],)).fetchone() is not None
    return {"items": out, "scanned": scanned}


@app.get("/api/face/{face_id}.webp")
def face_thumb(face_id: int):
    r = get_con().execute("SELECT thumb FROM faces WHERE id=?", (face_id,)).fetchone()
    if not r or not r["thumb"]:
        raise HTTPException(404)
    p = settings.thumbs_dir / r["thumb"]
    if not p.exists():
        raise HTTPException(404)
    return FileResponse(p, media_type="image/webp", headers={"Cache-Control": "private, max-age=86400"})


# ---------------------------------------------------------------- 0.15: search, sensitive, MQTT, map, diagnose, own backup, index upkeep
def _words(key: str) -> set[str]:
    """A typed confirm word counts in every interface language (the page may show another one)."""
    from .i18n import LANGS, _dict
    return {_dict(lang).get(key, "").lower() for lang in LANGS} - {""} | {tr(key).lower()}


def _call(fn, *a, **kw):
    """Errors of the code below carry an i18n marker (ValueError subclasses) -> 400."""
    try:
        return fn(*a, **kw)
    except HTTPException:
        raise
    except ValueError as e:
        raise HTTPException(400, tr_marker(str(e)))


@app.get("/api/search")
def search_get(q: str = "", media: str = "", year: str = "", source: str = "", kept: bool = False, limit: int = 300):
    """Content search with the local CLIP model (German terms are translated)."""
    from . import analysis, classify, search
    if not classify.models_present() or not analysis.is_on("clip"):   # switched off: results only hidden
        return {"q": q, "items": [], "total": 0, "years": [], **search.status(), "off": not analysis.is_on("clip")}
    if len(q.strip()) < 2:
        return {"q": q, "items": [], "total": 0, "years": [], **search.status()}
    if media not in ("", "image", "video"):
        raise HTTPException(400, tr("main.invalid_value", key="media"))
    return search.search(q.strip()[:200], media=media, year=year[:4], source=source, kept=kept, limit=max(1, min(2000, limit)))


@app.get("/api/similar")
def similar_get(ids: str = "", min_sim: float = 0.8, limit: int = 300, media: str = ""):
    """"More like this": the most similar pictures to one or several (mean of their CLIP vectors)."""
    from . import search
    try:
        id_list = [int(x) for x in ids.split(",") if x.strip()][:200]
    except ValueError:
        raise HTTPException(400, tr("main.invalid_value", key="ids"))
    if not id_list:
        raise HTTPException(400, tr("main.no_images_selected"))
    if media not in ("", "image", "video"):
        raise HTTPException(400, tr("main.invalid_value", key="media"))
    _need("clip")
    return search.similar(id_list, max(0.3, min(0.99, float(min_sim))), max(1, min(2000, limit)), media)


# ---------------------------------------------------------------- automatic tags (tags.py)
@app.get("/api/tags")
def tags_list():
    from . import tags
    return {"items": tags.counts(get_con())}


@app.get("/api/tags/terms")
def tags_terms():
    from . import tags
    con = get_con()
    extra = get_prefs(con).get("tag_terms_extra") or []
    return {"standard": len(tags.TERMS), "extra": extra, "total": len(tags.terms(con))}


@app.put("/api/tags/terms")
def tags_terms_put(body: dict = Body(...)):
    """Own terms ("Deutsch = english" per line); the tags are computed again by the worker."""
    from . import classify, tags
    lines = body.get("extra")
    if not isinstance(lines, list):
        raise HTTPException(400, tr("main.invalid_value", key="extra"))
    con = get_con()
    parsed = tags.parse_extra(lines)
    set_prefs({"tag_terms_extra": [f"{de} = {en}" if de != en else de for de, en in parsed]}, con)
    if classify.models_present():
        with tx(con):
            if not con.execute("SELECT 1 FROM jobs WHERE kind='tags' AND status IN ('queued','running')").fetchone():
                now = time.time()
                con.execute("INSERT INTO jobs(kind, status, params, created_at, updated_at) VALUES('tags','queued','{}',?,?)",
                            (now, now))
    return tags_terms()


@app.get("/api/files/{fid}/tags")
def file_tags(fid: int):
    from . import tags
    f = get_catalog().files.get(fid)
    if not f:
        raise HTTPException(404, tr("actions.file_not_found"))
    return {"items": tags.of_sha(get_con(), f["sha256"])}


@app.delete("/api/files/{fid}/tags/{tag}")
def file_tag_remove(fid: int, tag: str):
    from . import tags
    f = get_catalog().files.get(fid)
    if not f:
        raise HTTPException(404, tr("actions.file_not_found"))
    con = get_con()
    with tx(con):
        tags.remove(con, f["sha256"], tag[:80])
    return {"items": tags.of_sha(con, f["sha256"])}


@app.get("/api/videoframes/status")
def videoframes_status():
    from . import videoframes
    return videoframes.status(get_con())


@app.post("/api/videoframes/start")
def videoframes_start():
    """Make videos searchable: frame vectors every few seconds (job "videoframes")."""
    from . import classify
    _need("video")
    if not classify.models_present():
        raise HTTPException(409, tr("main.classify_models_missing"))
    return _create_job("videoframes")


@app.get("/api/search/status")
def search_status():
    from . import search
    return search.status()


@app.post("/api/search/embed")
def search_embed():
    """Compute the missing image embeddings now (job "classify"; needs the CLIP model)."""
    from . import classify
    _need("clip")
    if not classify.models_present():
        raise HTTPException(400, tr("worker.clip_models_missing"))
    return _create_job("classify")


@app.get("/api/sensitive")
def sensitive_get(level: str = "", cat: str = ""):
    from . import sensitive
    if level not in ("", "certain", "suspect") or (cat and cat not in sensitive.CATS):
        raise HTTPException(400, tr("main.invalid_value", key="level"))
    return sensitive.compute(level=level, cat=cat)


@app.post("/api/sensitive/mark")
def sensitive_mark(body: dict = Body(...)):
    """state: "sensitive" (mark), "not" (is not sensitive), null (take the decision back)."""
    from . import sensitive
    state = body.get("state")
    if state not in ("sensitive", "not", None):
        raise HTTPException(400, tr("main.invalid_value", key="state"))
    cat = body.get("cat") or ""
    if cat and cat not in sensitive.CATS:
        raise HTTPException(400, tr("main.invalid_value", key="cat"))
    n = sensitive.mark([int(i) for i in body.get("ids") or []], state, cat)
    return {"n": n}


@app.post("/api/sensitive/protect")
def sensitive_protect(body: dict = Body(...)):
    """Move into the protected folder (cleanup sources; journal, undo, dry run) and mark."""
    from . import sensitive
    return _call(sensitive.protect, [int(i) for i in body.get("ids") or []], bool(get_prefs()["dry_run"]))


@app.put("/api/sensitive/settings")
def sensitive_settings(body: dict = Body(...)):
    from . import sensitive
    vals = {}
    if "folder" in body:
        vals["sensitive_folder"] = _call(sensitive.check_folder, str(body.get("folder") or ""))
    if "export" in body:
        vals["sensitive_export"] = bool(body.get("export"))
    for k in ("ocr_min", "clip_suspect", "clip_certain"):
        if k in body:
            try:
                vals["sensitive_" + k] = max(0.0, min(1.0, float(body[k])))
            except (TypeError, ValueError):
                raise HTTPException(400, tr("main.invalid_value", key=k))
    set_prefs(vals)
    return sensitive.status(get_con())


@app.get("/api/mqtt")
def mqtt_get():
    from . import mqtt
    p = get_prefs()
    return {**mqtt.config(), "last_ok": p.get("mqtt_last_ok") or None, "last_error": tr_marker(p.get("mqtt_last_error") or "")}


@app.put("/api/mqtt")
def mqtt_put(body: dict = Body(...)):
    from . import mqtt
    out = _call(mqtt.save, body)
    if out["on"]:
        threading.Thread(target=lambda: _quiet(mqtt.publish, force=True), daemon=True).start()
    return out


def _quiet(fn, *a, **kw):
    try:
        return fn(*a, **kw)
    except Exception:
        log.exception("background call failed")


@app.post("/api/mqtt/test")
def mqtt_test(body: dict = Body(default={})):
    from . import mqtt
    return _call(mqtt.test, body or None)


@app.post("/api/mqtt/publish")
def mqtt_publish_now():
    from . import mqtt
    return {"sent": mqtt.publish(force=True)}


@app.get("/api/map")
def map_get():
    from . import geo, mapview
    return {**mapview.config(), "places": geo.present()}


@app.put("/api/map")
def map_put(body: dict = Body(...)):
    """on needs ack (the notice confirmed in the UI); provider osm | custom with tile_url."""
    from . import mapview
    vals = {}
    if "provider" in body:
        if body["provider"] not in ("osm", "custom"):
            raise HTTPException(400, tr("main.invalid_value", key="provider"))
        vals["map_provider"] = body["provider"]
    if "tile_url" in body:
        vals["map_tile_url"] = _call(mapview.check_url, str(body.get("tile_url") or ""))
    if "attribution" in body:
        vals["map_attribution"] = str(body.get("attribution") or "")[:200]
    if vals.get("map_provider") == "custom" and not (vals.get("map_tile_url") or get_prefs().get("map_tile_url")):
        raise HTTPException(400, tr("map.bad_url"))
    if "on" in body:
        on = bool(body["on"])
        if on and not (body.get("ack") or get_prefs().get("map_ack")):
            raise HTTPException(400, tr("map.ack_needed"))
        vals["map_on"] = on
        if on:
            vals["map_ack"] = True
    set_prefs(vals)
    return mapview.config()


@app.get("/api/map/tile/{z}/{x}/{y}.png")
def map_tile(z: int, x: int, y: int):
    from . import mapview
    try:
        data, ctype, src = mapview.tile(z, x, y)
    except mapview.MapError as e:
        raise HTTPException(404 if "bad_tile" in str(e) else 409, tr_marker(str(e)))
    return Response(data, media_type=ctype, headers={"Cache-Control": "private, max-age=86400", "X-KS-Tile": src})


@app.get("/api/map/points")
def map_points(media: str = "", year: str = "", source: str = "", kept: bool = False):
    from . import mapview
    return mapview.points(media=media, year=year[:4], source=source, kept=kept)


@app.get("/api/map/place")
def map_place(lat: float, lon: float):
    from . import mapview
    return {"place": mapview.place(lat, lon)}


@app.get("/api/privacy")
def privacy_get():
    """All connections to other computers, with switch and state (page "How it works")."""
    from . import diagnose
    conns = diagnose.connections()
    for c in conns:
        if c.get("error"):
            c["error"] = tr_marker(c["error"])
    return {"connections": conns}


@app.get("/api/diagnose")
def diagnose_get():
    from . import diagnose
    d = diagnose.collect()
    if d.get("selfbackup", {}).get("error"):
        d["selfbackup"]["error"] = tr_marker(d["selfbackup"]["error"])
    for c in d.get("connections", []):
        if c.get("error"):
            c["error"] = tr_marker(c["error"])
    return d


@app.post("/api/diagnose/integrity")
def diagnose_integrity(body: dict = Body(default={})):
    from . import diagnose
    return diagnose.integrity(full=bool((body or {}).get("full", True)))


@app.get("/api/diagnose/report")
def diagnose_report():
    from . import diagnose
    return {"text": diagnose.report()}


@app.get("/api/selfbackup")
def selfbackup_get():
    from . import selfbackup
    st = selfbackup.status()
    st["error"] = tr_marker(st.get("error") or "")
    return {**st, "items": selfbackup.listing()}


@app.put("/api/selfbackup")
def selfbackup_put(body: dict = Body(...)):
    from . import inbox, selfbackup
    vals = {}
    if "on" in body:
        vals["selfbackup_on"] = bool(body["on"])
    if "time" in body:
        hm = inbox.parse_time(str(body.get("time") or ""))
        if not hm:
            raise HTTPException(400, tr("main.invalid_value", key="time"))
        vals["selfbackup_time"] = f"{hm[0]:02d}:{hm[1]:02d}"
    if "dir" in body:
        vals["selfbackup_dir"] = _call(selfbackup.check_dir, str(body.get("dir") or ""))
    set_prefs(vals)
    if vals.get("selfbackup_on") or "selfbackup_time" in vals:
        set_prefs(selfbackup.arm(get_prefs()))
    return selfbackup.status()


@app.post("/api/selfbackup/create")
def selfbackup_create():
    from . import selfbackup
    return _call(selfbackup.create)


@app.get("/api/selfbackup/preview")
def selfbackup_preview(name: str):
    from . import selfbackup
    return _call(selfbackup.preview, name)


@app.post("/api/selfbackup/restore")
def selfbackup_restore(body: dict = Body(...)):
    """Needs confirm = the word shown in the dialog. Saves the current state first; app and
    worker restart afterwards (the page reloads)."""
    from . import selfbackup
    if (body.get("confirm") or "").strip().lower() not in _words("selfbackup.confirm_word"):
        raise HTTPException(400, tr("selfbackup.confirm_wrong", word=tr("selfbackup.confirm_word")))
    r = _call(selfbackup.restore, str(body.get("name") or ""))
    if not os.environ.get("KS_NO_RESTART"):
        threading.Timer(1.5, lambda: os._exit(0)).start()
    return {**r, "restarting": not os.environ.get("KS_NO_RESTART")}


@app.get("/api/orphans")
def orphans_get():
    """Present entries whose file is gone (checked on disk; can take a moment)."""
    from . import reconcile
    o = reconcile.orphans()
    o.pop("ids", None)
    return {**o, "counts": reconcile.counts()}


@app.post("/api/orphans/clean")
def orphans_clean():
    from . import reconcile
    return reconcile.clean_orphans()


@app.get("/api/index/reset")
def index_reset_preview():
    from . import reconcile
    return {**reconcile.reset_preview(), "keep": list(reconcile.KEEP), "word": tr("reconcile.confirm_word")}


@app.post("/api/index/reset")
def index_reset(body: dict = Body(...)):
    from . import reconcile
    typed = str(body.get("confirm") or "").strip()
    word = typed if typed.lower() in _words("reconcile.confirm_word") else tr("reconcile.confirm_word")
    return _call(reconcile.reset, list(body.get("keep") or []), typed, word)


@app.get("/{full_path:path}")
def spa(full_path: str):
    if full_path.startswith("api/"):
        raise HTTPException(404)
    f = FRONTEND / full_path
    if full_path and f.is_file() and FRONTEND in f.resolve().parents:
        return FileResponse(f)
    index = FRONTEND / "index.html"
    if index.exists():
        return FileResponse(index, headers={"Cache-Control": "no-cache"})
    return PlainTextResponse(tr("main.frontend_not_built"), status_code=503)
