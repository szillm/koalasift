# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""What lies in the cleanup folder (_KoalaSift-Cleanup, formerly _Aufräumen), for the page "Cleanup".

Every file below <library>/<cleanup folder>/<date>/ is listed; the journal tells where it came
from (original path, reason, time, which page). Replaced images also name the healthy copy
that now lies at the original path. Files without a journal entry (put there by hand) are
listed as "no log entry".

Previews are rendered from the file in the cleanup folder itself (cached in data/previews);
broken originals that cannot be decoded get a placeholder in the UI.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import posixpath
import threading

from . import actions, imaging
from .config import VIDEO_EXTS, settings
from .db import get_con, tx
from .i18n import render, tr
from .paths import PathError, abs_path, cleanup_root, is_in_cleanup, norm_rel

# source -> i18n key of its label
SOURCE_LABEL = {s: f"cleanup_view.source.{s}" for s in
                ("review", "suggestion", "person", "dupes", "broken", "manual", "basket")}
SIZES = {"s": 480, "l": 2048}
_render_lock = threading.Lock()


def _source_of(a: dict, extra: dict) -> str:
    if a["kind"] == "replace":
        return "replaced"
    s = extra.get("source")
    if s in SOURCE_LABEL:
        return s
    reason = a["reason"] or ""
    # actions from before the source was recorded (their reasons are plain German text)
    if reason.startswith("Durchklicken"):
        return "basket"
    if reason.startswith(("Dublette", "Massenregel")):
        return "dupes"
    if reason.startswith("Kaputt"):
        return "broken"
    if reason.startswith("Manuell"):
        return "manual"
    return "other"


def group_label(source: str) -> str:
    if source == "replaced":
        return tr("cleanup_view.group_replaced")
    if source == "unknown":
        return tr("cleanup_view.group_unknown")
    return tr("cleanup_view.group_removed", source=tr(SOURCE_LABEL.get(source, "cleanup_view.source.other")))


def _journal_by_dst(con) -> dict[str, dict]:
    out = {}
    for r in con.execute("SELECT * FROM st.actions WHERE status='done' AND kind IN ('move','replace') ORDER BY id"):
        d = dict(r)
        d["extra"] = json.loads(d["extra"] or "{}")
        out[d["dst"]] = d
    return out


def _file_rows(con, ids) -> dict[int, dict]:
    ids = [i for i in ids if i]
    out = {}
    for k in range(0, len(ids), 500):
        part = ids[k:k + 500]
        for r in con.execute(f"SELECT * FROM files WHERE id IN ({','.join('?' * len(part))})", part):
            out[r["id"]] = dict(r)
    return out


def _dims(row: dict | None) -> tuple:
    if not row:
        return None, None
    w, h = row.get("width"), row.get("height")
    if row.get("orientation") in (5, 6, 7, 8) and w and h:
        w, h = h, w
    return w, h


def listing(folder: str = "", source: str = "", since: str = "", until: str = "") -> dict:
    con = get_con()
    journal = _journal_by_dst(con)
    companions = {a["extra"].get("companion_dst") for a in journal.values() if a["extra"].get("companion_dst")}
    rows = _file_rows(con, [a["extra"].get("file_id") for a in journal.values()])
    folder = norm_rel(folder) if folder else ""
    lo = dt.date.fromisoformat(since) if since else None
    hi = dt.date.fromisoformat(until) if until else None
    items, groups = [], {}
    total = {"files": 0, "bytes": 0}
    n = 0
    for lib in settings.libraries:
        root_rel = cleanup_root(lib)
        root = abs_path(root_rel)
        if not root.is_dir():
            continue
        for dp, dn, fn in os.walk(root):
            dn.sort()
            for name in sorted(fn):
                full = os.path.join(dp, name)
                if os.path.islink(full):
                    continue
                rel = posixpath.join(root_rel, os.path.relpath(full, root).replace(os.sep, "/"))
                if rel in companions:
                    continue                      # shown together with its image
                st = os.lstat(full)
                day = rel[len(root_rel) + 1:].split("/", 1)[0]
                a = journal.get(rel)
                if a:
                    extra = a["extra"]
                    src = _source_of(a, extra)
                    row = rows.get(extra.get("file_id"))
                    w, h = _dims(extra.get("orig") if a["kind"] == "replace" else row)
                    it = {"orig": a["src"], "reason": render(a["reason"]), "ts": a["ts"], "kind": a["kind"],
                          "action_id": a["id"], "batch_id": a["batch_id"],
                          "copy_from": extra.get("copy_from"),
                          "copy_id": extra.get("file_id") if a["kind"] == "replace" else None,
                          "copy_sha": row.get("sha256") if row and a["kind"] == "replace" else None,
                          "copy_thumb": row.get("thumb") if row and a["kind"] == "replace" else None,
                          "companion": extra.get("companion_dst"), "width": w, "height": h}
                else:
                    src = "unknown"
                    it = {"orig": None, "reason": None, "ts": st.st_mtime, "kind": "unknown",
                          "action_id": None, "batch_id": None, "copy_from": None, "copy_id": None,
                          "copy_sha": None, "copy_thumb": None,
                          "companion": None, "width": None, "height": None}
                it["media"] = "video" if os.path.splitext(name)[1].lower() in VIDEO_EXTS else "image"
                d = dt.date.fromtimestamp(it["ts"])
                if folder and not (it["orig"] or "").startswith(folder + "/") and (it["orig"] or "") != folder:
                    continue
                if source and src != source:
                    continue
                if (lo and d < lo) or (hi and d > hi):
                    continue
                n += 1
                gkey = f"{day}|{src}"
                g = groups.setdefault(gkey, {"key": gkey, "day": day, "source": src,
                                             "label": group_label(src), "files": 0, "bytes": 0})
                g["files"] += 1
                g["bytes"] += st.st_size
                total["files"] += 1
                total["bytes"] += st.st_size
                items.append({**it, "id": n, "path": rel, "name": name, "folder": posixpath.dirname(rel),
                              "size": st.st_size, "day": day, "source": src, "group": gkey,
                              "group_label": f"{day} · {group_label(src)}"})
    items.sort(key=lambda i: (i["day"], i["ts"]), reverse=True)
    return {"items": items, "groups": sorted(groups.values(), key=lambda g: (g["day"], g["label"]), reverse=True),
            "total": total, "sources": sorted({g["source"] for g in groups.values()}), "dry": dry_plans(con)}


def dry_plans(con=None) -> dict:
    """Moves a dry run would do (shown separately as "would be moved")."""
    con = con or get_con()
    out = []
    for r in con.execute("SELECT * FROM st.dry_plans ORDER BY ts DESC"):
        d = dict(r)
        f = con.execute("SELECT * FROM files WHERE id=?", (d["file_id"],)).fetchone()
        if not f or f["status"] != "present" or f["path"] != d["src"]:
            continue                               # done in the meantime or gone
        w, h = _dims(dict(f))
        d["reason"] = render(d.get("reason"))
        out.append({**d, "id": f["id"], "name": posixpath.basename(d["src"]), "folder": posixpath.dirname(d["src"]),
                    "path": d["src"], "sha256": f["sha256"], "thumb": f["thumb"], "width": w, "height": h,
                    "source_label": tr("cleanup_view.replaced") if d["kind"] == "replace"
                    else tr(SOURCE_LABEL.get(d["source"] or "", "cleanup_view.removed"))})
    return {"items": out, "bytes": sum(i["size"] or 0 for i in out)}


def clear_dry() -> int:
    con = get_con()
    with tx(con):
        return con.execute("DELETE FROM st.dry_plans").rowcount


def image(path: str, size: str) -> str:
    """Rendered preview (WebP) of a file in the cleanup folder; raises PathError/OSError."""
    rel = norm_rel(path)
    if not is_in_cleanup(rel):
        raise PathError(tr("cleanup_view.not_in_cleanup"))
    src = abs_path(rel)
    if src.is_symlink() or not src.is_file():
        raise PathError(tr("cleanup_view.file_not_found"))
    st = src.stat()
    key = hashlib.sha1(f"{rel}|{st.st_size}|{st.st_mtime_ns}|{size}".encode()).hexdigest()
    dst = settings.previews_dir / "cleanup" / key[:2] / f"{key}.webp"
    if not dst.exists():
        with _render_lock:
            if not dst.exists():
                imaging.render_preview(str(src), str(dst), SIZES.get(size, 480))
    return str(dst)


def restore(paths: list[str], replaced_ok: bool, dry_run: bool) -> dict:
    """Back to the original path via the journal (undo of the move / replacement)."""
    con = get_con()
    journal = _journal_by_dst(con)
    plan, errors, done = [], [], []
    for p in paths:
        p = norm_rel(p)
        a = journal.get(p)
        if not a:
            errors.append({"path": p, "error": tr("cleanup_view.no_log_entry")})
            continue
        if a["kind"] == "replace" and not replaced_ok:
            errors.append({"path": p, "error": tr("cleanup_view.replaced_confirm"),
                           "needs_confirm": True})
            continue
        plan.append({"path": p, "orig": a["src"], "kind": a["kind"], "action_id": a["id"]})
    if dry_run:
        return {"dry_run": True, "plan": plan, "errors": errors}
    for x in plan:
        try:
            actions.undo_action(x["action_id"])
            done.append(x)
        except actions.ActionError as e:
            errors.append({"path": x["path"], "error": str(e)})
    return {"dry_run": False, "done": done, "errors": errors}
