# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Module B: exact and similar duplicates, keep suggestion, bulk rules."""
from __future__ import annotations

from .catalog import cache_slot, get_catalog, has_camera, public
from .db import get_con
from .i18n import M, render, tr


def _uf_groups(edges, nodes) -> list[list[int]]:
    parent = {n: n for n in nodes}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for a, b in edges:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[ra] = rb
    groups: dict[int, list[int]] = {}
    for n in nodes:
        groups.setdefault(find(n), []).append(n)
    return [g for g in groups.values() if len(g) > 1]


def bitrate(f: dict) -> float:
    """Average bit rate of a video in bit/s (from size and duration), 0 if unknown."""
    d = f.get("duration") or 0
    return (f.get("size") or 0) * 8 / d if d else 0.0


def video_limit(threshold: int) -> int:
    """Largest mean frame distance that still counts as the same video, for the duplicate
    threshold the user set (6 = default -> VIDEO_MAX_DIST)."""
    from .video import VIDEO_MAX_DIST, VIDEO_STORE_DIST
    return min(VIDEO_STORE_DIST, round(threshold * VIDEO_MAX_DIST / 6))


def rank_key(f: dict):
    """Lower is better. Order from the requirements:
    intact > highest resolution > camera EXIF > folder role 'original' > oldest date.
    Videos: intact > highest resolution > highest bit rate > oldest date."""
    px = (f.get("width") or 0) * (f.get("height") or 0)
    if f.get("media") == "video":
        # same shape and types per position as the photo tuple below, so that mixed lists
        # (library selection: photos and videos) sort without comparing str with int
        return (0 if f.get("integrity") == "ok" else 1, -px, -round(bitrate(f) / 1000), 0,
                f.get("taken_at") or "9999", 0 if f.get("role") == "original" else 1,
                len(f["path"]), f["path"])
    return (
        0 if f.get("integrity") == "ok" else 1,
        -px,
        0 if has_camera(f) else 1,
        0 if f.get("role") == "original" else 1,
        f.get("taken_at") or "9999",
        -(f.get("size") or 0),
        len(f["path"]),
        f["path"],
    )


def _keep_reasons(best: dict, others: list[dict]) -> list[str]:
    r = []
    if best.get("integrity") == "ok" and any(o.get("integrity") != "ok" for o in others):
        r.append(M("dupes.intact"))
    bpx = (best.get("width") or 0) * (best.get("height") or 0)
    if any((o.get("width") or 0) * (o.get("height") or 0) < bpx for o in others):
        r.append(M("dupes.highest_res"))
    if best.get("media") == "video":
        if not any((o.get("width") or 0) * (o.get("height") or 0) < bpx for o in others) and \
                any(round(bitrate(o) / 1000) < round(bitrate(best) / 1000) for o in others):
            r.append(M("dupes.highest_bitrate"))
    elif has_camera(best) and any(not has_camera(o) for o in others):
        r.append(M("dupes.camera_exif"))
    if best.get("role") == "original" and any(o.get("role") != "original" for o in others):
        r.append(M("dupes.original_folder"))
    if best.get("taken_at") and any((o.get("taken_at") or "9999") > best["taken_at"] for o in others):
        r.append(M("dupes.oldest_date"))
    return r or [M("dupes.equal")]


def compute_groups(threshold: int, mode: str) -> list[dict]:
    slot = cache_slot("groups")
    key = (threshold, mode)
    if key in slot:
        return slot[key]
    cat = get_catalog()
    ids = set(cat.files)
    edges = []
    by_sha: dict[str, list[int]] = {}
    for i, f in cat.files.items():
        by_sha.setdefault(f["sha256"], []).append(i)
    for g in by_sha.values():
        for x in g[1:]:
            edges.append((g[0], x))
    pdist: dict[tuple[int, int], int] = {}
    if mode != "exact":
        con = get_con()
        vlim = video_limit(threshold)
        for a, b, p, d in con.execute(
                "SELECT a, b, pdist, ddist FROM sim_pairs WHERE pdist<=? AND ddist<=?",
                (max(threshold, vlim), max(threshold + 6, vlim))):
            if a in ids and b in ids:
                video = cat.files[a].get("media") == "video"
                if (p > vlim) if video else (p > threshold or d > threshold + 6):
                    continue
                edges.append((a, b))
                pdist[(a, b)] = p
    nodes = {n for e in edges for n in e}
    raw = _uf_groups(edges, nodes)
    gidx = {n: k for k, g in enumerate(raw) for n in g}
    gmax = [0] * len(raw)
    for (a, b), p in pdist.items():
        k = gidx.get(a)
        if k is not None and gmax[k] < p:
            gmax[k] = p
    groups = []
    for k, g in enumerate(raw):
        members = sorted((cat.files[i] for i in g), key=rank_key)
        shas = {m["sha256"] for m in members}
        kind = "exact" if len(shas) == 1 else "similar"
        if mode == "exact" and kind != "exact":
            continue
        if mode == "similar" and kind == "exact":
            continue
        maxd = gmax[k]
        best = members[0]
        groups.append({
            "key": min(g),
            "kind": kind,
            "media": "video" if best.get("media") == "video" else "image",
            "max_distance": 0 if kind == "exact" else maxd,
            "keep": best["id"],
            "keep_reasons": _keep_reasons(best, members[1:]),
            "ids": [m["id"] for m in members],
            "savings": sum(m["size"] for m in members[1:]),
        })
    groups.sort(key=lambda g: (-g["savings"], g["key"]))
    slot[key] = groups
    return groups


def _in(folder: str, prefix: str) -> bool:
    return folder == prefix or folder.startswith(prefix + "/") or prefix == ""


def kept_ids() -> set[int]:
    from .actions import kept_paths
    kept = kept_paths()
    return {i for i, f in get_catalog().files.items() if f["path"] in kept}


# reasons stay markers in the cached groups (shared by all users); list_groups translates them
KEPT = M("dupes.kept_marked")


def protect(g: dict, kept: set[int]) -> dict:
    """A group with files marked Keep: those are never suggested for removal, and the
    suggested keeper is one of them. Returns a copy (the computed groups are cached)."""
    prot = [i for i in g["ids"] if i in kept]
    if not prot:
        return {**g, "protected": []}
    out = {**g, "protected": prot}
    if g["keep"] not in prot:
        out["keep"] = prot[0]                  # ids are sorted by rank: best kept file
        out["keep_reasons"] = [KEPT]
    elif KEPT not in g["keep_reasons"]:
        out["keep_reasons"] = [KEPT, *g["keep_reasons"]]
    return out


def list_groups(threshold: int, mode: str, folder: str | None, min_size: int, offset: int,
                limit: int, shas: set[str] | None = None) -> dict:
    cat = get_catalog()
    kept = kept_ids()
    groups = [protect(g, kept) for g in compute_groups(threshold, mode)]
    if shas is not None:          # person filter: groups with at least one picture of the person
        groups = [g for g in groups if any(cat.files[i]["sha256"] in shas for i in g["ids"])]
    if folder:
        groups = [g for g in groups if any(_in(cat.files[i]["folder"], folder) for i in g["ids"])]
    if min_size > 2:
        groups = [g for g in groups if len(g["ids"]) >= min_size]
    from .sources import SRC, in_filter
    if SRC.get() is not None:     # source filter: groups with at least one picture there (the rest may lie elsewhere)
        groups = [g for g in groups if any(in_filter(cat.files[i]["path"]) for i in g["ids"])]
    from .sources import MEDIA
    gmedia = lambda g: "video" if any((cat.files[i].get("media") or "image") == "video" for i in g["ids"]) else "image"  # noqa: E731
    nv = sum(1 for g in groups if gmedia(g) == "video")
    mcounts = {"all": len(groups), "image": len(groups) - nv, "video": nv}
    if MEDIA.get() is not None:   # media type filter of the page: groups of photos or of videos
        groups = [g for g in groups if gmedia(g) == MEDIA.get()]
    total = len(groups)
    page = groups[offset: offset + limit]
    out = []
    from . import quality
    con = get_con()
    for g in page:
        best, why = (None, [])
        if g.get("kind") == "similar":
            try:                                  # best picture of similar ones (quality.py), only a mark
                best, why = quality.best_of(con, [cat.files[i] for i in g["ids"]])
            except Exception:
                best, why = None, []
        out.append({**g, "keep_reasons": [render(r) for r in g["keep_reasons"]],
                    "best": best, "best_reasons": [render(r) for r in why],
                    "items": [public(cat.files[i]) for i in g["ids"]]})
    return {
        "total": total,
        "files": sum(len(g["ids"]) for g in groups),
        "savings": sum(g["savings"] for g in groups),
        "groups": out,
        "media_counts": mcounts,
    }


def rule_preview(threshold: int, mode: str, keep_folder: str, remove_folder: str) -> dict:
    """Groups that contain files in both folders: plan to remove the files in remove_folder."""
    if keep_folder == remove_folder:
        return {"groups": [], "remove": [], "bytes": 0}
    cat = get_catalog()
    kept = kept_ids()
    from .paths import is_preserved, library_of
    plan_groups, remove, skipped, preserved = [], [], 0, []
    from .sources import MEDIA
    want = MEDIA.get()
    for g in compute_groups(threshold, mode):
        if want is not None and ("video" if any((cat.files[i].get("media") or "image") == "video" for i in g["ids"]) else "image") != want:
            continue              # media type filter of the page (?media=): only groups of that type
        rm = [i for i in g["ids"] if _in(cat.files[i]["folder"], remove_folder)]
        skipped += sum(1 for i in rm if i in kept)
        rm = [i for i in rm if i not in kept]       # Keep wins over the rule
        keep = [i for i in g["ids"] if _in(cat.files[i]["folder"], keep_folder) and i not in rm]
        if rm and keep:
            plan_groups.append({"key": g["key"], "keep": keep, "remove": rm})
            for i in rm:     # archive sources: never moved, only marked as "Skip"
                (preserved if is_preserved(library_of(cat.files[i]["path"])) else remove).append(i)
    return {
        "groups": plan_groups,
        "remove": [public(cat.files[i]) for i in remove],
        "bytes": sum(cat.files[i]["size"] for i in remove),
        "skipped_kept": skipped,
        "preserved": preserved,
        "preserved_note": tr("main.preserved_skipped", n=len(preserved)) if preserved else "",
    }


def validate_removal(groups: list[dict]) -> list[int]:
    """Make sure each group keeps at least one present file. Returns ids to remove."""
    cat = get_catalog()
    kept = kept_ids()
    ids = []
    for g in groups:
        members = [i for i in g.get("ids", []) if i in cat.files]
        rm = [i for i in g.get("remove", []) if i in cat.files]
        if not rm:
            continue
        if not set(rm) <= set(members):
            raise ValueError(tr("dupes.invalid_selection", group=str(g.get("key"))))
        if not members or set(members) <= set(rm):
            raise ValueError(tr("dupes.keep_one", group=str(g.get("key"))))
        if set(rm) & kept:
            raise ValueError(tr("dupes.kept_not_removable", group=str(g.get("key"))))
        ids.extend(rm)
    return ids
