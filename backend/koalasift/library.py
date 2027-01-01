# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Curated library ("Auswahl-Bibliothek"): copies of the pictures worth keeping from the
archive sources (mode "Preserve archive") in a new folder structure, in a folder of its own.

- Selection: every picture of an archive source is included unless it is marked "Skip"
  (review basket), broken, a weaker copy in a duplicate group, or a suggestion (meme,
  screenshot, ...) with a high score. Suggestions with a lower score are included but listed
  "to confirm". Unreviewed pictures are included. "Keep" always wins.
- Structure: a template like "{year}/{date} {event}" ({person}: the main person, or
  "Mehrere Personen" when several are in the picture and not exactly one is marked as main
  person). Folder and file names are cleaned for NTFS / exFAT / TVs (" - " instead of " · ").
- Sync: real copies only (no links), checked by SHA-256 after writing, time stamps kept;
  incremental by content (a picture already in the library is never copied again, also not
  from another source); files the user changed in the library are never overwritten, files
  the user deleted there are not copied again ("Restore missing" lists them first). When an
  original was replaced (broken picture -> intact copy) and the library copy is unchanged,
  the copy is updated; the old copy goes to the library's cleanup folder. Videos, live photo
  videos and sidecar files (.xmp / .aae) are copied along. Sources are never written.
- Nextcloud: when the library lies in a Nextcloud source, its folder (only that one) is
  queued for "occ files:scan".
One library for now; the database schema allows several.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import posixpath
import re
import shutil
import threading
import time

from .db import get_con, tx
from .i18n import M
from .i18n import render as tr_render

DEFAULT_TEMPLATE = "{year}/{date} {event}"
TEMPLATES = ("{year}/{date} {event}", "{year}/{date} {event}/{person}", "{person}/{year}/{date} {event}", "{year}/{month}")
TOKENS = ("year", "month", "date", "event", "place", "person")
SKIP_SCORE = 0.85              # suggestions at least this sure are skipped automatically
SIDECARS = (".xmp", ".aae")
CLEANUP = "_KoalaSift-Cleanup"
_BAD = re.compile(r'[\\/:*?"<>|\x00-\x1f\x7f]')
_RESERVED = re.compile(r"^(con|prn|aux|nul|com[1-9]|lpt[1-9])(\..*)?$", re.I)
_lock = threading.Lock()
_run: dict = {"running": False, "done": 0, "total": 0, "bytes": 0, "errors": [], "result": None, "started": None}


class LibraryError(ValueError):
    """Messages are i18n markers (M())."""


# ---------------------------------------------------------------- names
def clean_name(s: str, limit: int = 100) -> str:
    """One folder or file name that NTFS, exFAT, SMB shares and TVs accept: no reserved
    characters, no " · " (becomes " - "), no trailing dots or spaces, no device names."""
    s = s.replace(" · ", " - ").replace("·", "-")
    s = _BAD.sub("-", s)
    s = re.sub(r"\s+", " ", s).strip(" .")
    if _RESERVED.match(s):
        s = "_" + s
    if len(s) > limit:
        stem, ext = os.path.splitext(s)
        s = stem[: max(1, limit - len(ext))].rstrip(" .") + ext
    return s


def check_template(template: str) -> str:
    t = (template or "").strip().strip("/") or DEFAULT_TEMPLATE
    for name in re.findall(r"{([^}]*)}", t):
        if name not in TOKENS:
            raise LibraryError(M("library.bad_template", token=name))
    if ".." in t.split("/"):
        raise LibraryError(M("library.bad_template", token=".."))
    return t


def render(template: str, vals: dict) -> str:
    segs = []
    for part in template.split("/"):
        s = part
        for k in TOKENS:
            s = s.replace("{" + k + "}", vals.get(k) or "")
        s = clean_name(s)
        if s:
            segs.append(s)
    return "/".join(segs)


# ---------------------------------------------------------------- config
def _row(r) -> dict:
    from . import naming as NM
    try:
        nm = NM.normalize(json.loads(r["naming"])) if "naming" in r.keys() and r["naming"] else NM.normalize({})
    except (ValueError, NM.NamingError):
        nm = NM.normalize({})
    from . import exportopts as EO
    opts = EO.parse(r["export_opts"] if "export_opts" in r.keys() else None)
    return {"id": r["id"], "name": r["name"], "path": r["path"], "template": r["template"],
            "created_at": r["created_at"], "synced_at": r["synced_at"], "naming": nm, "export_opts": opts}


def get(con=None) -> dict | None:
    con = con or get_con()
    r = con.execute("SELECT * FROM st.libraries ORDER BY id LIMIT 1").fetchone()
    return _row(r) if r else None


def _source_of(path: str):
    from . import sources
    for lib in sources.libraries():
        root = lib.root.rstrip("/")
        if path == root or path.startswith(root + "/"):
            return lib
    return None


def _validate_path(path: str) -> str:
    from . import sources
    p = posixpath.normpath("/" + (path or "").strip().lstrip("/"))
    if p in ("/", "/."):
        raise LibraryError(M("library.path_missing"))
    roots = sources.allowed_roots()
    real = os.path.realpath(p)
    if not any(real == r or real.startswith(r.rstrip("/") + "/") for r in roots) or real in roots:
        raise LibraryError(M("library.path_outside", roots=", ".join(roots)))
    src = _source_of(real)
    if src is not None and src.mode == "preserve":
        raise LibraryError(M("library.path_in_archive", name=src.name))
    for lib in sources.libraries():           # never a folder that contains a source
        if lib.root.startswith(real.rstrip("/") + "/"):
            raise LibraryError(M("library.path_contains_source", name=lib.name))
    return real


def save(data: dict) -> dict:
    con = get_con()
    cur = get(con)
    path = _validate_path(data.get("path") or (cur or {}).get("path") or "")
    template = check_template(data.get("template") or (cur or {}).get("template") or DEFAULT_TEMPLATE)
    name = (data.get("name") or (cur or {}).get("name") or posixpath.basename(path) or "Library").strip()[:80]
    try:
        os.makedirs(path, exist_ok=True)
    except OSError as e:
        raise LibraryError(M("library.not_writable", path=path, error=str(e)[:120]))
    if not os.access(path, os.W_OK):
        raise LibraryError(M("library.not_writable", path=path, error="no write permission"))
    from . import naming as NM
    try:        # file names of the copies: same templates as the album export (default: original name)
        nm = NM.normalize(data["naming"] if data.get("naming") is not None else (cur or {}).get("naming"))
    except NM.NamingError as e:
        raise LibraryError(str(e)) from None
    nmj = json.dumps(nm, sort_keys=True)
    from . import exportopts as EO
    try:        # export options (HEIC -> JPEG, smaller, without GPS): same as the album export
        opts = EO.normalize(data["export_opts"] if data.get("export_opts") is not None else (cur or {}).get("export_opts"))
    except EO.OptionsError as e:
        raise LibraryError(str(e)) from None
    oj = json.dumps(opts, sort_keys=True)
    with tx(con):
        if cur:
            con.execute("UPDATE st.libraries SET name=?, path=?, template=?, naming=?, export_opts=? WHERE id=?",
                        (name, path, template, nmj, oj, cur["id"]))
        else:
            con.execute("INSERT INTO st.libraries(name, path, template, naming, export_opts, created_at) VALUES(?,?,?,?,?,?)",
                        (name, path, template, nmj, oj, time.time()))
    _exclude_from_scan(con, path)
    return get(con)


def names_preview(data: dict | None, n: int = 5) -> dict:
    """Live preview of a naming for the library: the new names of the first n pictures of the
    selection (without folders; conflicts among them get " (2)")."""
    from . import naming as NM
    from .catalog import get_catalog
    con = get_con()
    lib = get(con)
    try:
        nm = NM.normalize(data if data is not None else (lib or {}).get("naming"))
    except NM.NamingError as e:
        raise LibraryError(str(e)) from None
    cat = get_catalog()
    inc = [cat.files[it["id"]] for it in selection(con)["items"] if it["decision"] == "include"]
    nums = NM.numbers(inc, nm)
    ev_of = _event_of(con)
    taken: set = set()
    out = []
    for f in inc[:n]:
        ev = ev_of.get(f["sha256"]) or {}
        want = NM.name(f, nm, nums[f["id"]], {"album": (lib or {}).get("name") or "", "event": tr_render(ev.get("title") or ""),
                                              "place": ev.get("place") or ""})
        got = NM.unique(want, taken)
        taken.add(got.lower())
        out.append({"original": f["name"], "name": got, "conflict": got != want})
    return {"naming": nm, "items": out, "total": len(inc)}


def forget() -> None:
    con = get_con()
    lib = get(con)
    if not lib:
        return
    with tx(con):
        con.execute("DELETE FROM st.library_items WHERE library_id=?", (lib["id"],))
        con.execute("DELETE FROM st.libraries WHERE id=?", (lib["id"],))


def _exclude_from_scan(con, path: str) -> None:
    """A library inside a source must not be scanned (its copies would show up as duplicates)."""
    src = _source_of(path)
    if src is None:
        return
    rel = path[len(src.root.rstrip("/")):].strip("/")
    idx = posixpath.join(src.prefix, rel) if src.prefix else rel
    with tx(con):
        con.execute("INSERT INTO st.folders(path, mode, role) VALUES(?, 'exclude', NULL) "
                    "ON CONFLICT(path) DO UPDATE SET mode='exclude'", (idx,))


# ---------------------------------------------------------------- persons
def set_main_person(pid: int, main: bool) -> None:
    con = get_con()
    with tx(con):
        con.execute("UPDATE st.persons SET main=? WHERE id=?", (1 if main else 0, pid))


def _persons(con) -> tuple[dict[str, list[int]], dict[int, dict]]:
    by_sha: dict[str, list[int]] = {}
    for r in con.execute("SELECT f.sha, fp.person_id FROM faces f JOIN st.face_person fp ON fp.face = f.sha || ':' || f.idx "
                         "WHERE fp.person_id IS NOT NULL AND fp.how != 'rejected'"):
        lst = by_sha.setdefault(r["sha"], [])
        if r["person_id"] not in lst:
            lst.append(r["person_id"])
    persons = {r["id"]: dict(r) for r in con.execute("SELECT id, name, mark, main FROM st.persons")}
    return by_sha, persons


def person_folder(pids: list[int], persons: dict[int, dict]) -> str:
    """Folder of the picture's person: the only (named) person, else the one marked as main
    person, else "Mehrere Personen". No persons: empty (segment dropped)."""
    named = [p for p in pids if p in persons and persons[p].get("name")]
    if not named:
        return ""
    if len(named) == 1:
        return persons[named[0]]["name"]
    main = [p for p in named if persons[p].get("main")]
    return persons[main[0]]["name"] if len(main) == 1 else M("library.several_persons")


# ---------------------------------------------------------------- selection
def selection(con=None, with_items: bool = True) -> dict:
    """Decision for every picture and video of the archive sources (see module doc)."""
    from . import dupes, sources, suggest
    from .catalog import get_catalog, public, severity_of
    con = con or get_con()
    cat = get_catalog()
    arch = [lib for lib in sources.libraries() if lib.mode == "preserve"]
    prefixes = [lib.prefix for lib in arch]

    def in_archive(p: str) -> bool:
        return any(p.startswith(x + "/") if x else True for x in prefixes)

    files = [f for f in cat.files.values() if arch and in_archive(f["path"])]
    keep = {r[0] for r in con.execute("SELECT path FROM st.file_flags WHERE flag='keep'")}
    bins = {r[0]: r[1] for r in con.execute("SELECT path, bin FROM st.review_bin")}
    threshold = int(json.loads((con.execute("SELECT value FROM st.prefs WHERE key='similar_threshold'").fetchone()
                                or ["6"])[0]))
    # duplicates among the archive pictures only: the best one of a group is included, the
    # weaker ones skipped (a better copy in a clean-up source does not keep a picture out)
    weaker: set[int] = set()
    arch_ids = {f["id"] for f in files}
    for g in dupes.compute_groups(threshold, "all"):
        members = [i for i in g["ids"] if i in arch_ids]          # ids are sorted best first
        for i in members[1:]:
            weaker.add(i)
    sugg = {}
    if files:
        for it in suggest.compute(include_all=True)["items"]:
            sugg[it["id"]] = (it["score"], it["category"])
    out, counts = [], {"include": 0, "skip": 0, "confirm": 0, "files": 0, "bytes": 0}
    reasons: dict[str, int] = {}
    seen_sha: dict[str, int] = {}
    for f in sorted(files, key=dupes.rank_key):
        p = f["path"]
        confirm = False
        if p in keep or bins.get(p) == "keep":
            dec, why = "include", "kept"
        elif bins.get(p) == "remove":
            dec, why = "skip", "skip_marked"
        elif f.get("integrity") not in (None, "ok") and severity_of(f) == "certain":
            dec, why = "skip", "broken"
        elif f["id"] in weaker:
            dec, why = "skip", "duplicate"
        elif f["id"] in sugg and sugg[f["id"]][0] >= SKIP_SCORE:
            dec, why = "skip", "suggestion_" + sugg[f["id"]][1]
        else:
            dec, why = "include", "reviewed" if p in bins else "unreviewed"
            if f["id"] in sugg:
                confirm, why = True, "confirm_" + sugg[f["id"]][1]
        if dec == "include":
            if f["sha256"] in seen_sha:          # the same content twice: copied once
                dec, why = "skip", "same_content"
            else:
                seen_sha[f["sha256"]] = f["id"]
        counts[dec] += 1
        counts["confirm"] += int(confirm and dec == "include")
        reasons[why] = reasons.get(why, 0) + 1
        if dec == "include":
            counts["files"] += 1
            counts["bytes"] += f.get("size") or 0
        if with_items:
            out.append({**public(f), "decision": dec, "reason": why, "confirm": confirm})
    return {"items": out, "counts": counts, "reasons": reasons, "archives": [lib.name for lib in arch]}


# ---------------------------------------------------------------- plan
def _event_of(con) -> dict[str, dict]:
    from . import events
    titles = events.titles(con)
    evs = {r["id"]: events.public(dict(r), titles) for r in con.execute("SELECT * FROM events")}
    out = {}
    for r in con.execute("SELECT event_id, sha FROM event_files"):
        if r["event_id"] in evs:
            out[r["sha"]] = evs[r["event_id"]]
    return out


def _companions(f: dict) -> list[str]:
    """Live photo video and sidecar files next to a picture (index paths)."""
    from .paths import abs_path
    out = []
    if f.get("companion"):
        out.append(posixpath.join(f["folder"], f["companion"]))
    stem, _ = os.path.splitext(f["name"])
    try:
        names = os.listdir(abs_path(f["folder"]))
    except OSError:
        return out
    low = {n.lower(): n for n in names}
    for ext in SIDECARS:
        for cand in (stem + ext, f["name"] + ext):
            n = low.get(cand.lower())
            if n:
                out.append(posixpath.join(f["folder"], n))
    return out


def _sha(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _items(con, lid: int) -> dict[str, dict]:
    return {r["sha"]: dict(r) for r in con.execute("SELECT * FROM st.library_items WHERE library_id=? AND kind='main'", (lid,))}


def _copy_state(root: str, it: dict) -> str:
    """ok | deleted (the user removed it) | modified (the user changed it)."""
    p = os.path.join(root, it["rel"])
    try:
        st = os.stat(p)
    except OSError:
        return "deleted"
    if st.st_size == it["size"] and abs(st.st_mtime - (it["mtime"] or 0)) < 1:
        return "ok"
    return "ok" if _sha(p) == it["copy_sha"] else "modified"


def plan(con=None, samples: int = 40) -> dict:
    """What a sync would do: new copies (with target paths), updates of replaced originals,
    respected deletions and changes, free space. Nothing is written."""
    from .catalog import get_catalog
    con = con or get_con()
    lib = get(con)
    if not lib:
        raise LibraryError(M("library.not_set"))
    cat = get_catalog()
    sel = selection(con)
    ev_of = _event_of(con)
    p_by_sha, persons = _persons(con)
    have = _items(con, lib["id"])
    by_src = {it["src_path"]: it for it in have.values()}
    taken = {r[0].lower() for r in con.execute("SELECT rel FROM st.library_items WHERE library_id=?", (lib["id"],))}
    root = lib["path"]
    new, updates, deleted, modified, unchanged = [], [], [], [], 0
    from . import naming as NM
    from . import exportopts as EO
    nm = lib["naming"]
    eo = lib["export_opts"]
    from . import sensitive
    hidden = sensitive.excluded_shas(con)        # marked sensitive: no new copies (unless allowed)
    n_sensitive = 0
    inc = [cat.files[it["id"]] for it in sel["items"] if it["decision"] == "include" and cat.files[it["id"]]["sha256"] not in hidden]
    nums = NM.numbers(inc, nm) if not NM.is_original(nm) else {}
    for it in sel["items"]:
        if it["decision"] != "include":
            continue
        f = cat.files[it["id"]]
        row = have.get(f["sha256"])
        if row:
            state = row["state"] if row["state"] in ("deleted", "modified") else _copy_state(root, row)
            if state == "deleted":
                deleted.append({"id": row["id"], "rel": row["rel"], "src": f["path"]})
            elif state == "modified":
                modified.append({"id": row["id"], "rel": row["rel"]})
            else:
                unchanged += 1
            continue
        old = by_src.get(f["path"])
        if old and old["sha"] != f["sha256"]:            # the original was replaced
            st = old["state"] if old["state"] in ("deleted", "modified") else _copy_state(root, old)
            if st == "ok":
                updates.append({"id": old["id"], "file_id": f["id"], "src": f["path"], "sha": f["sha256"],
                                "rel": old["rel"], "size": EO.estimate(f, eo), "fx": EO.fx(f)})
            continue
        if f["sha256"] in hidden:
            n_sensitive += 1
            continue
        ev = ev_of.get(f["sha256"])
        when = (f.get("taken_at") or "")[:10]
        vals = {"year": when[:4] or M("library.no_date"), "month": when[5:7], "date": when,
                "event": ev.get("folder_name") if ev else "", "place": (ev or {}).get("place") or "",
                "person": person_folder(p_by_sha.get(f["sha256"], []), persons)}
        vals = {k: tr_render(v) for k, v in vals.items()}
        folder = render(lib["template"], vals)
        if nums:
            name = NM.name(f, nm, nums[f["id"]], {"album": lib["name"], "event": vals["event"], "place": vals["place"],
                                                    "person": vals["person"]})
        else:
            name = clean_name(f["name"])
        name = EO.out_name(name, f, eo)
        rel = posixpath.join(folder, name) if folder else name
        rel = NM.unique(rel, taken, lambda x: os.path.lexists(os.path.join(root, x)))
        taken.add(rel.lower())
        # IMG_1.xmp -> <new stem>.xmp, IMG_1.jpg.xmp -> <new name>.xmp, IMG_1.MOV -> <new stem>.MOV
        comps = [{"src": c, "rel": NM.companion_rel(f["name"], c, rel)} for c in _companions(f)]
        new.append({"file_id": f["id"], "src": f["path"], "sha": f["sha256"], "rel": rel, "size": EO.estimate(f, eo),
                    "media": f.get("media") or "image", "companions": comps, "fx": EO.fx(f),
                    "converted": EO.needs(f, eo), "opts_skipped": EO.skipped(f, eo)})
    try:
        probe = root
        while not os.path.exists(probe) and probe != "/":
            probe = os.path.dirname(probe)
        free = shutil.disk_usage(probe).free
    except OSError:
        free = None
    need = sum(n["size"] for n in new) + sum(u["size"] for u in updates)
    folders: dict[str, int] = {}
    for n in new:
        top = "/".join(n["rel"].split("/")[:-1][:2])      # first two folder levels
        folders[top] = folders.get(top, 0) + 1
    tree = sorted(folders.items())[:samples]
    return {"library": lib, "new": new, "updates": updates, "deleted": deleted, "modified": modified,
            "counts": {"new": len(new), "updates": len(updates), "deleted": len(deleted), "modified": len(modified),
                       "unchanged": unchanged, "skipped": sel["counts"]["skip"], "confirm": sel["counts"]["confirm"],
                       "videos": sum(1 for n in new if n["media"] == "video"),
                       "companions": sum(len(n["companions"]) for n in new),
                       "converted": sum(1 for n in new if n["converted"]),
                       "opts_skipped": sum(1 for n in new if n["opts_skipped"]), "sensitive": n_sensitive},
            "export_opts": eo,
            "bytes": need, "free": free, "enough_space": free is None or free > need * 1.05 + 50 * 1024 * 1024,
            "sample": [n["rel"] for n in new[:samples]], "folders": [{"folder": k or "/", "n": v} for k, v in tree],
            "reasons": sel["reasons"]}


# ---------------------------------------------------------------- write
def _owner_of(path: str) -> tuple[int, int] | None:
    try:
        st = os.stat(path)
        return st.st_uid, st.st_gid
    except OSError:
        return None


def _copy(src_abs: str, dst_abs: str, sha: str | None, owner) -> tuple[str, int, float]:
    """Real copy (no link), time stamps kept, fsync, verified by SHA-256. Never overwrites."""
    os.makedirs(os.path.dirname(dst_abs), exist_ok=True)
    if owner:
        d = os.path.dirname(dst_abs)
        try:
            os.chown(d, *owner)
        except OSError:
            pass
    tmp = os.path.join(os.path.dirname(dst_abs), f".koalasift-tmp-{os.getpid()}-{int(time.time() * 1000)}")
    try:
        with open(src_abs, "rb") as fi, open(tmp, "xb") as fo:
            shutil.copyfileobj(fi, fo, 1 << 20)
            fo.flush()
            os.fsync(fo.fileno())
        shutil.copystat(src_abs, tmp)
        got = _sha(tmp)
        if sha and got != sha:
            raise OSError(f"checksum mismatch after copy ({got[:12]} != {sha[:12]})")
        if owner:
            try:
                os.chown(tmp, *owner)
            except OSError:
                pass
        if os.path.lexists(dst_abs):
            raise FileExistsError(dst_abs)
        os.rename(tmp, dst_abs)
        st = os.stat(dst_abs)
        return got, st.st_size, st.st_mtime
    finally:
        if os.path.lexists(tmp):
            os.unlink(tmp)


def _occ(con, lib: dict) -> None:
    src = _source_of(lib["path"])
    if src is None or src.kind != "nextcloud":
        return
    rel = lib["path"][len(src.root.rstrip("/")):].strip("/")
    idx = posixpath.join(src.prefix, rel, "x") if src.prefix else posixpath.join(rel, "x")
    from .actions import _occ_add
    _occ_add(con, idx)              # occ_pending stores the folder: only the library folder


def sync(dry_run: bool, only_restore: list[int] | None = None) -> dict:
    """Carry out the plan (or the restore of missing copies). Dry run: the plan only."""
    from .paths import abs_path
    from .catalog import get_catalog
    from . import exportopts as EO
    con = get_con()
    p = plan(con)
    lib = p["library"]
    if only_restore is not None:
        want = set(only_restore)
        p["new"], p["updates"] = [], []
        p["deleted"] = [d for d in p["deleted"] if d["id"] in want]
    else:
        p["deleted"] = []
    if dry_run:
        return {"dry_run": True, "plan": {k: v for k, v in p.items() if k != "library"}}
    if not p["enough_space"]:
        raise LibraryError(M("library.no_space"))
    if not _lock.acquire(blocking=False):
        raise LibraryError(M("library.busy"))
    try:
        root = lib["path"]
        owner = _owner_of(root)
        total = len(p["new"]) + len(p["updates"]) + len(p["deleted"])
        _run.update(running=True, done=0, total=total, bytes=0, errors=[], result=None, started=time.time())
        day = f"{dt.date.today():%Y-%m-%d}"
        copied = updated = restored = 0
        errors = []
        now = time.time()
        for n in p["new"]:
            try:
                sha, size, mtime = EO.write(str(abs_path(n["src"])), os.path.join(root, n["rel"]), n["fx"], lib["export_opts"],
                                            n["sha"], owner)
                with tx(con):
                    con.execute("INSERT OR REPLACE INTO st.library_items(library_id, sha, src_path, rel, copy_sha, size, mtime, "
                                "state, kind, copied_at) VALUES(?,?,?,?,?,?,?,'ok','main',?)",
                                (lib["id"], n["sha"], n["src"], n["rel"], sha, size, mtime, now))
                for c in n["companions"]:
                    try:
                        csha, csize, cmt = _copy(str(abs_path(c["src"])), os.path.join(root, c["rel"]), None, owner)
                        with tx(con):
                            con.execute("INSERT OR REPLACE INTO st.library_items(library_id, sha, src_path, rel, copy_sha, size, "
                                        "mtime, state, kind, copied_at) VALUES(?,?,?,?,?,?,?,'ok','companion',?)",
                                        (lib["id"], f"{n['sha']}:{c['rel'].rsplit('.', 1)[-1].lower()}", c["src"], c["rel"],
                                         csha, csize, cmt, now))
                    except (OSError, FileExistsError) as e:
                        errors.append({"src": c["src"], "error": str(e)[:200]})
                copied += 1
                _run["bytes"] += n["size"]
            except (OSError, FileExistsError, ValueError) as e:
                errors.append({"src": n["src"], "error": tr_render(str(e))[:200]})
            _run["done"] += 1
        for u in p["updates"]:
            old_abs = os.path.join(root, u["rel"])
            bak_rel = posixpath.join(CLEANUP, day, u["rel"])
            bak_abs = os.path.join(root, bak_rel)
            try:
                os.makedirs(os.path.dirname(bak_abs), exist_ok=True)
                if os.path.lexists(bak_abs):
                    stem, ext = os.path.splitext(bak_abs)
                    bak_abs = f"{stem}-{int(time.time())}{ext}"
                    bak_rel = os.path.relpath(bak_abs, root)
                os.rename(old_abs, bak_abs)               # old copy kept in the library's cleanup folder
                try:
                    sha, size, mtime = EO.write(str(abs_path(u["src"])), old_abs, u["fx"], lib["export_opts"], u["sha"], owner)
                except Exception:
                    os.rename(bak_abs, old_abs)
                    raise
                with tx(con):
                    con.execute("UPDATE st.library_items SET sha=?, copy_sha=?, size=?, mtime=?, state='ok', copied_at=? "
                                "WHERE id=?", (u["sha"], sha, size, mtime, now, u["id"]))
                _journal(con, "library_update", u["src"], posixpath.join(lib["path"], u["rel"]),
                         M("library.reason_updated"), {"old_copy": bak_rel, "library_id": lib["id"]})
                updated += 1
            except OSError as e:
                errors.append({"src": u["src"], "error": str(e)[:200]})
            _run["done"] += 1
        for d in p["deleted"]:
            r = con.execute("SELECT * FROM st.library_items WHERE id=?", (d["id"],)).fetchone()
            try:
                rel = r["rel"]
                dst = os.path.join(root, rel)
                if os.path.lexists(dst):
                    stem, ext = os.path.splitext(rel)
                    rel = f"{stem} (2){ext}"
                    dst = os.path.join(root, rel)
                src = d["src"]
                fs = get_catalog().by_sha.get(r["sha"]) or []
                f0 = get_catalog().files[fs[0]] if fs else {}
                sha, size, mtime = EO.write(str(abs_path(src)), dst, EO.fx(f0), lib["export_opts"], r["sha"], owner)
                with tx(con):
                    con.execute("UPDATE st.library_items SET rel=?, copy_sha=?, size=?, mtime=?, state='ok', src_path=?, "
                                "copied_at=? WHERE id=?", (rel, sha, size, mtime, src, now, d["id"]))
                restored += 1
            except (OSError, FileExistsError) as e:
                errors.append({"src": d["src"], "error": str(e)[:200]})
            _run["done"] += 1
        # remember what the user did in the library (deleted / changed copies)
        with tx(con):
            if only_restore is None:
                for d in plan_states(con, lib):
                    con.execute("UPDATE st.library_items SET state=? WHERE id=?", (d[1], d[0]))
            con.execute("UPDATE st.libraries SET synced_at=? WHERE id=?", (time.time(), lib["id"]))
        if copied or updated or restored:
            _journal(con, "library_sync", None, lib["path"], M("library.reason_sync", n=copied, u=updated, r=restored),
                     {"copied": copied, "updated": updated, "restored": restored, "errors": len(errors), "library_id": lib["id"]})
            _occ(con, lib)
        res = {"dry_run": False, "copied": copied, "updated": updated, "restored": restored, "errors": errors,
               "counts": p["counts"]}
        _run.update(running=False, result=res)
        return res
    finally:
        _run["running"] = False
        _lock.release()


def plan_states(con, lib: dict) -> list[tuple[int, str]]:
    """Copies the user deleted or changed since the last sync (state to store)."""
    out = []
    for r in con.execute("SELECT * FROM st.library_items WHERE library_id=? AND kind='main' AND state='ok'", (lib["id"],)):
        st = _copy_state(lib["path"], dict(r))
        if st != "ok":
            out.append((r["id"], st))
    return out


def _journal(con, kind: str, src: str | None, dst: str | None, reason: str, extra: dict) -> None:
    with tx(con):
        cur = con.execute("INSERT INTO st.batches(ts, label, kind) VALUES(?,?,?)", (time.time(), reason, kind))
        con.execute("INSERT INTO st.actions(batch_id, ts, kind, src, dst, reason, status, extra) VALUES(?,?,?,?,?,?,'done',?)",
                    (cur.lastrowid, time.time(), kind, src, dst, reason, json.dumps(extra)))


def missing(con=None) -> list[dict]:
    """Copies the user deleted in the library (not copied again unless restored)."""
    con = con or get_con()
    lib = get(con)
    if not lib:
        return []
    from .catalog import get_catalog
    cat = get_catalog()
    out = []
    for r in con.execute("SELECT * FROM st.library_items WHERE library_id=? AND kind='main' ORDER BY rel", (lib["id"],)):
        st = r["state"] if r["state"] != "ok" else _copy_state(lib["path"], dict(r))
        if st != "deleted":
            continue
        ids = cat.by_sha.get(r["sha"], [])
        out.append({"id": r["id"], "rel": r["rel"], "src": r["src_path"], "available": bool(ids),
                    "file_id": ids[0] if ids else None, "thumb": cat.files[ids[0]].get("thumb") if ids else None,
                    "sha256": r["sha"]})
    return out


def status() -> dict:
    con = get_con()
    lib = get(con)
    n = {"copies": 0, "deleted": 0, "modified": 0}
    if lib:
        for r in con.execute("SELECT state, COUNT(*) FROM st.library_items WHERE library_id=? AND kind='main' GROUP BY state",
                             (lib["id"],)):
            n["copies" if r[0] == "ok" else r[0]] = n.get("copies" if r[0] == "ok" else r[0], 0) + r[1]
    return {"library": lib, "counts": n, "run": {k: v for k, v in _run.items()}, "templates": list(TEMPLATES),
            "tokens": list(TOKENS)}


def copy_of(sha: str) -> dict | None:
    """Library copy of a content (for "show in the library")."""
    con = get_con()
    lib = get(con)
    if not lib:
        return None
    r = con.execute("SELECT * FROM st.library_items WHERE library_id=? AND sha=? AND kind='main'", (lib["id"], sha)).fetchone()
    if not r:
        return None
    return {"rel": r["rel"], "path": posixpath.join(lib["path"], r["rel"]), "state": r["state"], "library": lib["name"]}


def originals(rel: str) -> dict:
    """Originals of a library copy (all files with the same content, every source)."""
    from .catalog import get_catalog, public
    con = get_con()
    lib = get(con)
    if not lib:
        raise LibraryError(M("library.not_set"))
    r = con.execute("SELECT * FROM st.library_items WHERE library_id=? AND rel=?", (lib["id"], rel.strip("/"))).fetchone()
    if not r:
        raise LibraryError(M("library.not_in_library"))
    cat = get_catalog()
    sha = r["sha"].split(":")[0]
    return {"rel": r["rel"], "src_path": r["src_path"], "originals": [public(cat.files[i]) for i in cat.by_sha.get(sha, [])]}
