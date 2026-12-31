# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Organize, part 3: folder structure.

The user picks a target (a source and a base folder in it, e.g. "Pictures") and a template
(default "{year}/{date} {event}"). KoalaSift plans one move per picture of each event into
<base>/<template>/<file name> and shows the plan with everything it skips; nothing happens
until the user applies it, and with the dry run on applying shows the plan only.

Moves stay inside one source (a rename on the same drive: owner, mode and time are kept),
only pictures from folders with the role "Original" are moved (backups stay where they
are), live photo partners move along, and one apply is one batch in the action log that
can be undone as a whole (actions.organize_files / actions.undo_batch).
"""
from __future__ import annotations

import posixpath
import re

from . import events, sources
from .catalog import get_catalog
from .db import get_con
from .i18n import M
from .paths import abs_path, is_in_cleanup, norm_rel
from .scope import effective, load_rules

DEFAULT_TEMPLATE = "{year}/{date} {event}"
TOKENS = ("year", "month", "date", "event", "place")
_BAD = re.compile(r'[\\/:*?"<>|\x00-\x1f]')


class PlanError(ValueError):
    """Messages are i18n markers (M())."""


def clean_segment(s: str) -> str:
    """One folder name: no path separators or characters Windows refuses, no leading/trailing
    dots or spaces, "·" from event titles becomes "-"."""
    s = _BAD.sub("-", s.replace(" · ", " - ").replace("·", "-"))
    s = re.sub(r"\s+", " ", s).strip(" .")
    return s[:100]


def render(template: str, ev: dict) -> str:
    """Relative folder for an event; empty segments (e.g. no place) are dropped."""
    start = ev["start"][:10]
    vals = {"year": start[:4], "month": start[5:7], "date": start, "event": ev.get("folder_name") or "",
            "place": ev.get("place") or ""}
    segs = []
    for part in template.replace("\\", "/").split("/"):
        try:
            s = part.format(**vals)
        except (KeyError, IndexError, ValueError):
            raise PlanError(M("organize.bad_template"))
        s = clean_segment(s)
        if s:
            segs.append(s)
    return "/".join(segs)


def check_template(template: str) -> str:
    template = (template or "").strip() or DEFAULT_TEMPLATE
    names = set(re.findall(r"{([^{}]*)}", template))
    if not names or not names <= set(TOKENS) or ".." in template or template.startswith("/"):
        raise PlanError(M("organize.bad_template"))
    return template


def plan(prefix: str, base: str, template: str, event_ids: list[int] | None = None) -> dict:
    con = get_con()
    template = check_template(template)
    lib = sources.by_prefix(prefix)
    if lib is None:
        raise PlanError(M("organize.no_source"))
    base_rel = norm_rel(posixpath.join(lib.prefix, base.strip().strip("/"))) if base.strip("/ ") else lib.prefix
    if is_in_cleanup(base_rel):
        raise PlanError(M("organize.base_in_cleanup"))
    modes, roles = load_rules(con)
    if not effective(base_rel, modes, roles)[0]:
        raise PlanError(M("organize.base_not_selected", folder=base_rel or lib.name))
    ok, why = sources.check(lib)
    if not ok:
        raise PlanError(M("organize.source_offline", name=lib.name, why=why))
    if lib.mode == "preserve":            # archive: its folders are never rearranged
        raise PlanError(M("organize.source_preserved", name=lib.name))

    cat = get_catalog()
    titles = events.titles(con)
    evs = [events.public(dict(r), titles) for r in con.execute("SELECT * FROM events ORDER BY start_at")]
    if event_ids:
        want = {int(i) for i in event_ids}
        evs = [e for e in evs if e["id"] in want]
    members: dict[int, list[str]] = {}
    for r in con.execute("SELECT event_id, sha FROM event_files"):
        members.setdefault(r["event_id"], []).append(r["sha"])

    moves, skips = [], []
    reserved: set[str] = set()
    seen: set[int] = set()
    for ev in evs:
        folder = render(template, ev)
        target_dir = posixpath.join(base_rel, folder) if base_rel else folder
        for sha in members.get(ev["id"], []):
            for fid in cat.by_sha.get(sha, []):
                if fid in seen:
                    continue
                seen.add(fid)
                f = cat.files[fid]
                item = {"file_id": fid, "src": f["path"], "event_id": ev["id"], "event": ev["title"],
                        "thumb": f.get("thumb"), "sha256": f["sha256"]}
                if sources.library_of(f["path"]) != lib:
                    skips.append({**item, "reason": "other_source"})
                    continue
                if f.get("role") == "backup":
                    skips.append({**item, "reason": "backup"})
                    continue
                dst = posixpath.join(target_dir, f["name"])
                item["dst"] = dst
                if dst == f["path"]:
                    skips.append({**item, "reason": "already"})
                    continue
                if not lib.writable:
                    skips.append({**item, "reason": "read_only"})
                    continue
                comp = None
                if f.get("companion"):
                    c = posixpath.join(f["folder"], f["companion"])
                    if abs_path(c).exists():
                        comp = c
                comp_dst = posixpath.join(target_dir, f["companion"]) if comp else None
                if dst in reserved or abs_path(dst).exists() or (comp_dst and (comp_dst in reserved or abs_path(comp_dst).exists())):
                    skips.append({**item, "reason": "conflict"})
                    continue
                reserved.add(dst)
                if comp_dst:
                    reserved.add(comp_dst)
                moves.append({**item, "companion": comp, "companion_dst": comp_dst})
    counts: dict[str, int] = {"moves": len(moves), "events": len({m["event_id"] for m in moves})}
    for s in skips:
        counts[s["reason"]] = counts.get(s["reason"], 0) + 1
    return {"source": lib.prefix, "base": base_rel, "template": template, "moves": moves, "skips": skips,
            "counts": counts}


def target_folders(p: dict) -> set[str]:
    """Folders the moves of a plan write into (all below the selected base folder)."""
    return {posixpath.dirname(m["dst"]) for m in p["moves"]}
