# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Which analyses run: one switch per analysis, globally and optionally per source.

Every analysis has an id, the analyses it needs (switched on / off along automatically), the
model it downloads, reference numbers for the time per 1,000 pictures and the memory it needs,
and where its results are stored. The base analysis (file list, checksum, EXIF/date,
thumbnails) always runs.

What a switch does:
* off: the worker skips the analysis (in scans, the follow-up jobs and the nightly scan), its
  areas in the interface are greyed out. Results stay unless the user deletes them.
* per source: a source may differ from the global switch (marked like the work mode); the
  worker then skips (or processes) only the files of this source.
* on again: "catch up" runs only this analysis for the pictures it is missing (incremental).

Existing installations (from 0.16): every analysis that left results keeps running; nothing
that is already there is computed again (the work lists only pick what is missing).
"""
from __future__ import annotations

import json
import time

from .db import get_con, get_prefs, set_prefs, tx
from .i18n import M

# seconds per 1,000 pictures / memory in MB: reference values of a small home server (4 cores,
# no GPU), replaced by the measured rate of the last run where there is one
PARTS: list[dict] = [
    {"id": "base", "always": True, "deps": [], "model": None, "mb": 0, "sec": 240, "mem": 300,
     "jobs": ["scan"]},
    {"id": "exact", "deps": ["base"], "model": None, "mb": 0, "sec": 0, "mem": 0, "jobs": ["scan"]},
    {"id": "similar", "deps": ["base"], "model": None, "mb": 0, "sec": 3, "mem": 150, "jobs": ["scan", "analysis"],
     "delete": True},
    {"id": "broken", "deps": ["base"], "model": None, "mb": 0, "sec": 5, "mem": 150, "jobs": ["scan", "analysis"],
     "delete": True},
    {"id": "failed", "deps": ["base"], "model": None, "mb": 0, "sec": 2, "mem": 100, "jobs": ["scan", "analysis"]},
    {"id": "clip", "deps": ["base"], "model": "clip", "mb": 150, "sec": 150, "mem": 700,
     "jobs": ["classify", "tags", "analysis"], "delete": True},
    {"id": "junk", "deps": ["clip"], "model": None, "mb": 0, "sec": 1, "mem": 50, "jobs": ["classify", "learn"]},
    {"id": "ocr", "deps": ["clip"], "model": None, "mb": 0, "sec": 60, "mem": 250, "jobs": ["classify", "analysis"],
     "delete": True, "privacy": True},
    {"id": "sensitive", "deps": ["clip", "ocr"], "model": None, "mb": 0, "sec": 1, "mem": 50, "jobs": ["classify"],
     "privacy": True},
    {"id": "faces", "deps": ["base"], "model": "faces", "mb": 40, "sec": 400, "mem": 900, "jobs": ["faces", "analysis"],
     "delete": True},
    {"id": "places", "deps": ["base"], "model": "geonames", "mb": 3, "sec": 1, "mem": 80,
     "jobs": ["geonames", "events", "analysis"]},
    {"id": "dates", "deps": ["base"], "model": None, "mb": 0, "sec": 1, "mem": 50, "jobs": ["scan"]},
    {"id": "video", "deps": ["base", "clip"], "model": "clip", "mb": 0, "sec": 2500, "mem": 800, "recommended": False,
     "jobs": ["videoframes", "analysis"], "delete": True},
]
BY_ID = {p["id"]: p for p in PARTS}
IDS = [p["id"] for p in PARTS]
SWITCHABLE = [i for i in IDS if not BY_ID[i].get("always")]
# which analyses a page / tab of the interface needs (frontend: lib/analysis.js keeps the same list)
PAGES = {"broken": "broken", "people": "faces", "person": "faces", "dates": "dates", "similar": "clip"}
# suggestion categories: which analysis finds them
SUGG = {"meme": "junk", "screenshot": "junk", "greeting": "junk", "document": "junk", "whatsapp": "junk",
        "unsure": "junk", "failed": "failed", "poor": "failed", "sensitive": "sensitive"}


def recommended() -> dict[str, bool]:
    """The preset for new installations: everything except the video analysis."""
    return {i: BY_ID[i].get("recommended", True) for i in SWITCHABLE}


def dependents(pid: str) -> list[str]:
    """Analyses that need pid (directly or through others)."""
    out: list[str] = []
    todo = [pid]
    while todo:
        cur = todo.pop()
        for p in PARTS:
            if cur in p["deps"] and p["id"] not in out:
                out.append(p["id"])
                todo.append(p["id"])
    return out


def requirements(pid: str) -> list[str]:
    """Analyses pid needs (directly or through others), without the base."""
    out: list[str] = []
    todo = list(BY_ID[pid]["deps"])
    while todo:
        cur = todo.pop()
        if cur == "base" or cur in out:
            continue
        out.append(cur)
        todo.extend(BY_ID[cur]["deps"])
    return out


def resolve(on: dict[str, bool], pid: str, value: bool) -> tuple[dict[str, bool], list[str]]:
    """Switch pid; what it needs comes on with it, what needs it goes off with it.
    Returns the new switches and the analyses switched along automatically."""
    new = dict(on)
    new[pid] = bool(value)
    along = requirements(pid) if value else dependents(pid)
    changed = []
    for o in along:
        if new.get(o, True) != bool(value):
            new[o] = bool(value)
            changed.append(o)
    return new, changed


def _consistent(on: dict[str, bool]) -> dict[str, bool]:
    """A part whose requirements are off counts as off (e.g. after a per-source override)."""
    out = dict(on)
    for pid in IDS:
        if BY_ID[pid].get("always"):
            out[pid] = True
    changed = True
    while changed:
        changed = False
        for p in PARTS:
            if out.get(p["id"]) and not all(out.get(d, True) for d in p["deps"]):
                out[p["id"]] = False
                changed = True
    return out


# ---------------------------------------------------------------- switches
def switches(con=None, prefs: dict | None = None) -> dict[str, bool]:
    """Global switches (base always on). Before the first migration: everything on."""
    prefs = prefs or get_prefs(con or get_con())
    stored = prefs.get("analysis_on") or {}
    on = {i: bool(stored.get(i, True)) for i in SWITCHABLE}
    on["base"] = True
    return _consistent(on)


def overrides(con=None, prefs: dict | None = None) -> dict[str, dict[str, bool]]:
    prefs = prefs or get_prefs(con or get_con())
    raw = prefs.get("analysis_by_source") or {}
    return {str(k): {i: bool(v) for i, v in (d or {}).items() if i in SWITCHABLE} for k, d in raw.items() if d}


def for_source(sid, con=None, prefs: dict | None = None, base: dict | None = None) -> dict[str, bool]:
    """Effective switches of one source: the global ones (or base, e.g. the choice of a scan
    dialog) with the source's own values on top."""
    prefs = prefs or get_prefs(con or get_con())
    on = dict(base or switches(prefs=prefs))
    on.update(overrides(prefs=prefs).get(str(sid), {}))
    return _consistent(on)


def is_on(pid: str, con=None) -> bool:
    """On globally or for at least one source (areas of the interface, job starts)."""
    prefs = get_prefs(con or get_con())
    try:
        from . import sources
        sids = [lib.sid for lib in sources.libraries()]
    except Exception:
        sids = []
    if sids:                                 # on for at least one source (its own value or the default)
        return any(for_source(sid, prefs=prefs).get(pid) for sid in sids)
    return bool(switches(prefs=prefs).get(pid))


class Filter:
    """Per path: does analysis pid run for this file? Cached per source prefix."""

    def __init__(self, pid: str, con=None, base: dict | None = None):
        from . import sources
        self.pid = pid
        self.prefs = get_prefs(con or get_con())
        self.base = _consistent({**switches(prefs=self.prefs), **(base or {})})
        self.glob = bool(self.base.get(pid))
        self.ov = overrides(prefs=self.prefs)
        self._sources = sources
        self._cache: dict = {}

    @property
    def any(self) -> bool:
        return self.glob or any(for_source(s, prefs=self.prefs, base=self.base).get(self.pid) for s in self.ov)

    def __call__(self, path: str) -> bool:
        if not self.ov:
            return self.glob
        lib = self._sources.library_of(path)
        sid = str(lib.sid) if lib and lib.sid is not None else ""
        if sid not in self._cache:
            self._cache[sid] = bool(for_source(sid, prefs=self.prefs, base=self.base).get(self.pid)) \
                if sid in self.ov else self.glob
        return self._cache[sid]


def job_base(con, job_id: int | None) -> dict | None:
    """Switches chosen in the scan dialog for this job (and the jobs it queued), else None."""
    if not job_id:
        return None
    row = con.execute("SELECT params FROM jobs WHERE id=?", (job_id,)).fetchone()
    try:
        p = json.loads(row["params"] or "{}") if row else {}
    except (TypeError, ValueError):
        p = {}
    parts = p.get("parts")
    return {k: bool(v) for k, v in parts.items() if k in SWITCHABLE} if isinstance(parts, dict) else None


def filter_for(pid: str, job=None) -> Filter:
    con = job.con if job is not None else get_con()
    return Filter(pid, con, job_base(con, getattr(job, "id", None)) if job is not None else None)


def set_switch(pid: str, value: bool, source: str | None = None, con=None) -> dict:
    """Switch one analysis globally or for one source. A source value equal to the global one is
    dropped (the source follows the global switch again)."""
    if pid not in SWITCHABLE:
        raise KeyError(pid)
    con = con or get_con()
    prefs = get_prefs(con)
    glob = switches(prefs=prefs)
    if source is None:
        new, changed = resolve(glob, pid, value)
        new.pop("base", None)
        # a source with a value of its own keeps it, also when the global switch goes back and
        # forth (like the work mode, sources.set_work_mode)
        set_prefs({"analysis_on": new}, con)
        return {"changed": changed}
    ov = overrides(prefs=prefs)
    cur = for_source(source, prefs=prefs)
    new, changed = resolve(cur, pid, value)
    mine = {k: v for k, v in new.items() if k in SWITCHABLE and v != glob.get(k)}
    if mine:
        ov[str(source)] = mine
    else:
        ov.pop(str(source), None)
    set_prefs({"analysis_by_source": ov}, con)
    return {"changed": changed}


def reset_source(source: str, con=None) -> None:
    con = con or get_con()
    ov = overrides(con)
    ov.pop(str(source), None)
    set_prefs({"analysis_by_source": ov}, con)


# ---------------------------------------------------------------- migration
def _has(con, sql: str) -> bool:
    try:
        return con.execute(sql).fetchone() is not None
    except Exception:
        return False


def ran_before(con) -> dict[str, bool]:
    """Analyses that left results in an existing index (installations from before 0.17)."""
    from . import geo
    scanned = _has(con, "SELECT 1 FROM files WHERE scanned_at IS NOT NULL LIMIT 1")
    clip = _has(con, "SELECT 1 FROM ai_scan LIMIT 1") or _has(con, "SELECT 1 FROM file_tags LIMIT 1")
    ocr = _has(con, "SELECT 1 FROM sensitive_scan LIMIT 1")
    return {
        "exact": scanned, "similar": scanned, "broken": scanned, "failed": scanned, "dates": scanned,
        "clip": clip, "junk": clip, "ocr": ocr, "sensitive": ocr,
        "faces": _has(con, "SELECT 1 FROM face_scan LIMIT 1"),
        "places": geo.present() or _has(con, "SELECT 1 FROM events WHERE place IS NOT NULL LIMIT 1"),
        "video": _has(con, "SELECT 1 FROM video_scan LIMIT 1"),
    }


def migrate(con=None) -> dict | None:
    """Once: set the switches. An existing index keeps every analysis that ran so far (and the
    cheap scan parts); a new installation gets the recommended preset (the setup wizard may
    change it). Returns the switches when it ran."""
    con = con or get_con()
    prefs = get_prefs(con)
    if prefs.get("analysis_migrated"):
        return None
    if _has(con, "SELECT 1 FROM files LIMIT 1"):
        ran = ran_before(con)
        on = recommended()
        # what ran stays on; what never ran keeps its recommended value only for the cheap scan
        # parts; the heavy ones (models) stay as they were: off when they never ran
        for pid in SWITCHABLE:
            if ran.get(pid):
                on[pid] = True
            elif BY_ID[pid]["model"] or pid in ("ocr", "sensitive", "junk"):
                on[pid] = False
        # the content search was on by default before 0.17 (search_auto_embed): keep it, when the
        # CLIP model is there
        from . import classify
        if not on["clip"] and classify.models_present() and prefs.get("search_auto_embed"):
            on["clip"] = on["junk"] = True
    else:
        on = recommended()
    on = _consistent({**on, "base": True})
    on.pop("base", None)
    set_prefs({"analysis_on": on, "analysis_migrated": True}, con)
    return on


# ---------------------------------------------------------------- progress
_SCOPE = "FROM files f JOIN scope s ON s.folder=f.folder AND s.included=1 WHERE f.status='present'"


def _n(con, sql: str, args=()) -> int:
    try:
        return int(con.execute(sql, args).fetchone()[0] or 0)
    except Exception:
        return 0


def progress(con=None) -> dict[str, dict]:
    """Per analysis: done and total ("x of y pictures") in the current folder selection."""
    from . import classify, faces, integrity, sensitive, videoframes
    con = con or get_con()
    img = f"{_SCOPE} AND f.media='image'"
    total_files = _n(con, f"SELECT COUNT(*) {_SCOPE}")
    scanned = _n(con, f"SELECT COUNT(*) {_SCOPE} AND f.scanned_at IS NOT NULL")
    pics = _n(con, f"SELECT COUNT(DISTINCT f.sha256) {img} AND f.sha256 IS NOT NULL")
    clip = _n(con, f"SELECT COUNT(DISTINCT f.sha256) {img} AND f.sha256 IN (SELECT sha FROM ai_scan WHERE ver=?)",
              (classify.AI_VER,))
    try:
        backend = faces.current_backend(con)
    except Exception:
        backend = "opencv"
    fcs = _n(con, f"SELECT COUNT(DISTINCT f.sha256) {_SCOPE} AND f.sha256 IN (SELECT sha FROM face_scan "
                  "WHERE ver=? AND IFNULL(backend, 'insightface')=?)", (faces.FACE_VER, backend))
    vids = _n(con, f"SELECT COUNT(DISTINCT f.sha256) {_SCOPE} AND f.media='video' AND f.sha256 IS NOT NULL "
                   "AND f.duration > 0")
    vdone = _n(con, f"SELECT COUNT(DISTINCT f.sha256) {_SCOPE} AND f.media='video' AND f.sha256 IN "
                    "(SELECT sha FROM video_scan WHERE ver=?)", (videoframes.VER,))
    ocr = _n(con, f"SELECT COUNT(DISTINCT f.sha256) {img} AND f.sha256 IN (SELECT sha FROM sensitive_scan WHERE ver=?)",
             (sensitive.OCR_VER,))
    sim = _n(con, f"SELECT COUNT(*) {_SCOPE} AND f.phash IS NOT NULL AND f.sim_at IS NOT NULL")
    simt = _n(con, f"SELECT COUNT(*) {_SCOPE} AND f.phash IS NOT NULL")
    integ = _n(con, f"SELECT COUNT(*) {_SCOPE} AND f.scanned_at IS NOT NULL AND IFNULL(f.analysis_ver,0) >= ?",
               (integrity.ANALYSIS_VER,))
    sharp = _n(con, f"SELECT COUNT(*) {img} AND f.scanned_at IS NOT NULL AND f.q_luma IS NOT NULL")
    ev = _n(con, "SELECT COUNT(*) FROM events WHERE lat IS NOT NULL")
    evp = _n(con, "SELECT COUNT(*) FROM events WHERE lat IS NOT NULL AND place IS NOT NULL")
    return {
        "base": {"done": scanned, "total": total_files},
        "exact": {"done": scanned, "total": total_files},
        "similar": {"done": sim, "total": simt},
        "broken": {"done": integ, "total": total_files},
        "failed": {"done": sharp, "total": _n(con, f"SELECT COUNT(*) {img} AND f.scanned_at IS NOT NULL")},
        "clip": {"done": clip, "total": pics},
        "junk": {"done": clip, "total": pics},
        # the text check reads only the pictures the CLIP step finds suspicious: no total
        "ocr": {"done": ocr, "total": None},
        "sensitive": {"done": clip, "total": pics},
        "faces": {"done": fcs, "total": pics},
        "places": {"done": evp, "total": ev, "unit": "events"},
        "dates": {"done": scanned, "total": total_files},
        "video": {"done": vdone, "total": vids, "unit": "videos"},
    }


def mark_run(con, ids, when: float | None = None) -> None:
    """The worker finished these analyses now (shown as "last run")."""
    prefs = get_prefs(con)
    last = dict(prefs.get("analysis_last") or {})
    t = when or time.time()
    for i in ids:
        last[i] = t
    set_prefs({"analysis_last": last}, con)


def last_runs(con=None) -> dict[str, float | None]:
    """Last run per analysis: recorded by the worker, else the last finished job of its kind."""
    con = con or get_con()
    rec = get_prefs(con).get("analysis_last") or {}
    out = {}
    for p in PARTS:
        t = rec.get(p["id"])
        if not t:
            kinds = [k for k in p["jobs"] if k != "analysis"]
            if kinds:
                q = ",".join("?" * len(kinds))
                r = con.execute(f"SELECT MAX(finished_at) FROM jobs WHERE status='done' AND kind IN ({q})",
                                kinds).fetchone()
                t = r[0] if r else None
        out[p["id"]] = t
    return out


# ---------------------------------------------------------------- plan (scan dialog)
def _rate(prefs: dict, pid: str) -> float | None:
    """Measured seconds per 1,000 pictures of the last runs, where KoalaSift has one."""
    key = {"base": "measured_rate", "clip": "ai_rate", "faces": "face_rate"}.get(pid)
    r = float(prefs.get(key) or 0) if key else 0
    return 1000.0 / r if r > 0 else None


def plan(con=None, chosen: dict | None = None) -> dict:
    """What a scan with these switches would do: per analysis pending pictures, estimated time
    and memory (the highest of the running steps, they run one after the other)."""
    from . import classify, faces
    con = con or get_con()
    prefs = get_prefs(con)
    on = _consistent({**switches(prefs=prefs), **(chosen or {}), "base": True})
    prog = progress(con)
    est_new = _n(con, "SELECT COALESCE(SUM(fs.n_direct),0) FROM folder_stats fs JOIN scope s "
                      "ON s.folder=fs.path AND s.included=1")
    new = max(0, est_new - prog["base"]["done"])
    rows, secs, mem = [], 0.0, 0
    for p in PARTS:
        pid = p["id"]
        pr = prog[pid]
        pending = new if pid == "base" else max(0, (pr["total"] or 0) - pr["done"]) + (new if pr["total"] is not None
                                                                                          and pid != "places" else 0)
        if pid in ("exact", "dates"):
            pending = 0                  # part of the base pass
        if pid == "ocr":
            pending = int(prog["clip"]["total"] - prog["clip"]["done"] + new) // 10 if on.get(pid) else 0
        per = _rate(prefs, pid) or p["sec"]
        t = pending * per / 1000.0 if on.get(pid) else 0.0
        model_ok = True
        if p["model"] == "clip":
            model_ok = classify.models_present()
        elif p["model"] == "faces":
            try:
                model_ok = faces.models_present()
            except Exception:
                model_ok = False
        elif p["model"] == "geonames":
            from . import geo
            model_ok = geo.present()
        if on.get(pid):
            secs += t
            mem = max(mem, p["mem"])
        rows.append({"id": pid, "on": bool(on.get(pid)), "pending": pending, "seconds": int(t),
                     "done": pr["done"], "total": pr["total"], "unit": pr.get("unit", "pictures"),
                     "model_ok": model_ok, "model": p["model"], "mb": p["mb"],
                     "measured": _rate(prefs, pid) is not None})
    return {"parts": rows, "seconds": int(secs), "mem_mb": mem, "new_estimate": new}


def describe(con=None) -> dict:
    """Everything the settings page shows."""
    from . import sources
    con = con or get_con()
    prefs = get_prefs(con)
    glob = switches(prefs=prefs)
    prog = progress(con)
    last = last_runs(con)
    ov = overrides(prefs=prefs)
    parts = []
    for p in PARTS:
        pid = p["id"]
        parts.append({"id": pid, "on": bool(glob.get(pid)), "always": bool(p.get("always")),
                      "deps": [d for d in p["deps"] if d != "base"], "needed_by": dependents(pid),
                      "model": p["model"], "mb": p["mb"], "sec": int(_rate(prefs, pid) or p["sec"]),
                      "mem": p["mem"], "recommended": p.get("recommended", True),
                      "deletable": bool(p.get("delete")), "privacy": bool(p.get("privacy")),
                      "progress": prog[pid], "last_run": last.get(pid), "any_on": is_on(pid, con)})
    srcs = []
    for lib in sources.libraries(con):
        eff = for_source(lib.sid, prefs=prefs)
        srcs.append({"id": lib.sid, "name": lib.name, "on": eff,
                     "differs": sorted(k for k in SWITCHABLE if eff.get(k) != glob.get(k)),
                     "own": ov.get(str(lib.sid), {})})
    return {"parts": parts, "sources": srcs, "recommended": recommended()}


# ---------------------------------------------------------------- delete results
def delete_results(pid: str, con=None) -> dict:
    """Remove the stored results of one analysis (only analyses that store results of their own).
    Decisions of the user (persons and their names, marks, albums) are never touched."""
    if not BY_ID.get(pid, {}).get("delete"):
        raise KeyError(pid)
    from .config import settings
    import shutil
    con = con or get_con()
    n = 0
    with tx(con):
        if pid == "similar":
            n = con.execute("DELETE FROM sim_pairs").rowcount
            con.execute("UPDATE files SET sim_at=NULL")
        elif pid == "broken":
            n = con.execute("DELETE FROM repl_search").rowcount
            n += con.execute("DELETE FROM cand_sim").rowcount
        elif pid == "clip":
            n = con.execute("DELETE FROM ai_scan").rowcount
            con.execute("DELETE FROM file_tags")
            con.execute("DELETE FROM st.prefs WHERE key='tags_sig'")
        elif pid == "ocr":
            n = con.execute("DELETE FROM sensitive_scan").rowcount
        elif pid == "faces":
            # like a switch of the face model: boxes kept in face_old, assignments parked, so the
            # named persons find their faces again when the pictures are processed once more
            n = con.execute("SELECT COUNT(*) FROM faces").fetchone()[0]
            con.execute("DELETE FROM face_old")
            con.execute("INSERT OR REPLACE INTO face_old(sha, idx, x, y, w, h) SELECT sha, idx, x, y, w, h FROM faces")
            con.execute("UPDATE st.face_person SET face='~' || face WHERE face NOT LIKE '~%'")
            con.execute("UPDATE st.persons SET cover='~' || cover WHERE cover IS NOT NULL AND cover NOT LIKE '~%'")
            con.execute("DELETE FROM faces")
            con.execute("DELETE FROM face_scan")
        elif pid == "video":
            n = con.execute("DELETE FROM video_frames").rowcount
            con.execute("DELETE FROM video_scan")
    if pid == "faces":
        shutil.rmtree(settings.thumbs_dir / "faces", ignore_errors=True)
    if pid == "clip":
        try:
            from . import learn
            learn._PCACHE.update(key=None, p={})
        except Exception:
            pass
    return {"deleted": int(n)}


# ---------------------------------------------------------------- catch up
CATCHUP = {"similar", "broken", "failed", "clip", "junk", "ocr", "sensitive", "faces", "places", "video"}


def catchup_kind(pid: str) -> str | None:
    """None: nothing to do (results are part of the base pass, e.g. exact duplicates)."""
    return "analysis" if pid in CATCHUP else None


def name_of(pid: str) -> str:
    """Translatable name of an analysis (keys analysis.name.<id>)."""
    return M(f"analysis.name.{pid}")


def refuse_text(pid: str) -> str:
    return M("analysis.off", name=name_of(pid))
