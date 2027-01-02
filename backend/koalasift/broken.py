# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Module A: broken images and matching healthy copies.

A replacement is only offered if there is real evidence that it is the same picture:

* image comparison: the intact part of the broken image (minus a margin at the break) is
  compared tile by tile with the same part of the candidate. Every tile has to match, so a
  burst shot with a different pose or face fails even if the scene is the same.
* file comparison: for files that cannot be decoded at all, the bytes are compared. A copy
  with bit errors shares almost all bytes with the healthy file; two different JPEGs share
  well under 2 %.

File name, capture time and region hashes only pre-select candidates; they never suffice
on their own. Different aspect ratios are never the same picture.
"""
from __future__ import annotations

import os
import threading
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from .catalog import Catalog, cache_slot, get_catalog, public, severity_of
from .config import settings
from .db import get_con, get_prefs, i64_to_u64
from .i18n import current as current_lang
from .i18n import tr
from .imaging import orient
from .paths import abs_path

FAMILY = {"JPEG": "jpeg", "MPO": "jpeg", "PNG": "png", "HEIF": "heif", "WEBP": "webp", "GIF": "gif"}
PRESELECT_MIN = 20       # pre-selection score (name / time / region hash)
VERIFY_MAX = 12          # visually verify at most this many pre-selected candidates
MIN_REGION = 0.15        # intact part must cover at least 15 % of the image
CMP_W = 96               # comparison width of the intact region (from the 400 px thumbnail)
TILES = 6                # tiles per side; the worst tile decides
BORDER_TRIM = 0.04       # margin at the break that is ignored (garbage rows near the damage)
SIM_VER = "v2"           # bump when the similarity measure changes (cache key)
BYTES_MIN = 4096
BYTES_MAX = 256 * 1024 * 1024      # larger broken files are not compared byte by byte
BYTES_CHUNK = 4 * 1024 * 1024
_vec_cache: dict = {}
_vec_lock = threading.Lock()


def _flags(path_flag: str) -> set[tuple[str, str]]:
    con = get_con()
    return {(r[0], r[1]) for r in con.execute(
        "SELECT path, sha256 FROM st.file_flags WHERE flag=?", (path_flag,))}


def _region_level(intact: float | None) -> int | None:
    if intact is None:
        return None
    for lvl in (75, 50, 25):
        if lvl / 100 <= intact - 0.02:
            return lvl
    return None


def _display_ar(f: dict) -> float | None:
    w, h = f.get("width"), f.get("height")
    if not w or not h:
        return None
    if f.get("orientation") in (5, 6, 7, 8):
        w, h = h, w
    return w / h


# ---------------------------------------------------------------- visual verification
def _intact_box(f: dict) -> tuple[float, float, float, float] | None:
    """Normalised box (l, t, r, b) of the intact part in display orientation.

    The damage sits at the bottom in file orientation; a mask is rotated with the
    file's EXIF orientation to find where that is on screen."""
    intact = f.get("intact_fraction")
    if intact is None:
        intact = 1.0 - (f.get("gray_fraction") or 0.0)
    intact = min(1.0, max(0.0, float(intact)))
    if intact < MIN_REGION:
        return None
    m = np.zeros((100, 100), np.uint8)
    m[: max(1, int(round(intact * 100)))] = 255
    mo = np.asarray(orient(Image.fromarray(m), f.get("orientation")))
    ys, xs = np.nonzero(mo)
    return xs.min() / 100, ys.min() / 100, (xs.max() + 1) / 100, (ys.max() + 1) / 100


def _trim(box: tuple) -> tuple:
    """Shrink the box at the sides that border the damage (sides not at the image edge)."""
    l, t, r, b = box
    if b < 1: b -= BORDER_TRIM
    if t > 0: t += BORDER_TRIM
    if r < 1: r -= BORDER_TRIM
    if l > 0: l += BORDER_TRIM
    return (l, t, r, b) if r - l > 0.05 and b - t > 0.05 else box


def _crop(f: dict, box: tuple, size: tuple[int, int] | None = None) -> np.ndarray | None:
    key = (f["sha256"], box, size)
    with _vec_lock:
        if key in _vec_cache:
            return _vec_cache[key]
    v = None
    if f.get("thumb"):
        try:
            im = Image.open(Path(settings.thumbs_dir) / f["thumb"]).convert("L")
            w, h = im.size
            l, t, r, b = box
            crop = im.crop((int(l * w), int(t * h), max(int(l * w) + 1, int(r * w)),
                            max(int(t * h) + 1, int(b * h))))
            if size is None:
                size = (CMP_W, max(8, round(CMP_W * crop.size[1] / max(1, crop.size[0]))))
            v = np.asarray(crop.resize(size, Image.Resampling.BOX), np.float32)
        except Exception:
            v = None
    with _vec_lock:
        if len(_vec_cache) > 20000:
            _vec_cache.clear()
        _vec_cache[key] = v
    return v


def _image_similarity(b: dict, c: dict, box: tuple) -> float | None:
    va = _crop(b, box)
    if va is None:
        return None
    vb = _crop(c, box, (va.shape[1], va.shape[0]))
    if vb is None:
        return None
    sa, sb = float(va.std()), float(vb.std())
    if sa < 4 or sb < 4:                 # flat regions (sky, white wall) cannot prove anything
        return None
    za, zb = (va - va.mean()) / sa, (vb - vb.mean()) / sb
    h, w = za.shape
    worst = 0.0
    for i in range(TILES):
        for j in range(TILES):
            d = za[i * h // TILES:(i + 1) * h // TILES, j * w // TILES:(j + 1) * w // TILES] - \
                zb[i * h // TILES:(i + 1) * h // TILES, j * w // TILES:(j + 1) * w // TILES]
            if d.size:
                worst = max(worst, float(np.sqrt((d * d).mean())))
    sim = max(0.0, 1.0 - worst / 2.0)
    # a clearly different brightness or contrast means a different picture, too
    tone = 1.0 - min(1.0, abs(float(va.mean() - vb.mean())) / 64.0 + abs(np.log(sa / sb)) / 2.0)
    return round(sim * (0.85 + 0.15 * tone), 4)


def _last_nonzero(path: str, size: int) -> int:
    """Length of the file without trailing zero padding, read backwards in small chunks
    (never the whole file: broken files can be large videos)."""
    end = size
    with open(path, "rb") as fh:
        while end > 0:
            start = max(0, end - BYTES_CHUNK)
            fh.seek(start)
            nz = np.flatnonzero(np.frombuffer(fh.read(end - start), np.uint8))
            if nz.size:
                return start + int(nz[-1]) + 1
            end = start
    return 0


def _byte_similarity(b: dict, c: dict) -> float | None:
    """Share of equal bytes (same offsets) over the part the broken file still holds.

    Compared in chunks with bounded memory; files above BYTES_MAX are not compared byte by
    byte (a large broken file, e.g. a video, would otherwise need gigabytes of RAM)."""
    try:
        pa, pc = abs_path(b["path"]), abs_path(c["path"])
        size_a = os.path.getsize(pa)
        if size_a > BYTES_MAX:
            return None
        n_a = _last_nonzero(pa, size_a)                  # zero padding holds nothing
        if n_a < BYTES_MIN:
            return None
        n = min(n_a, os.path.getsize(pc))
        if n < BYTES_MIN or n < 0.5 * n_a:
            return None
        equal = 0
        with open(pa, "rb") as fa, open(pc, "rb") as fc:
            done = 0
            while done < n:
                k = min(BYTES_CHUNK, n - done)
                xa = np.frombuffer(fa.read(k), np.uint8)
                xc = np.frombuffer(fc.read(k), np.uint8)
                m = min(xa.size, xc.size)
                equal += int(np.count_nonzero(xa[:m] == xc[:m]))
                done += k
        return round(equal / n_a, 4)
    except OSError:
        return None


def similarity_detail(b: dict, c: dict) -> tuple[float | None, str | None]:
    """(similarity 0..1, method 'image' | 'bytes') of broken b and candidate c, cached."""
    k = _region_key(b)
    con = get_con()
    row = con.execute("SELECT sim, how FROM cand_sim WHERE a=? AND b=? AND k=?",
                      (b["sha256"], c["sha256"], k)).fetchone()
    if row is not None:
        return row[0], row[1]
    box = _intact_box(b)
    vis = _image_similarity(b, c, _trim(box)) if box is not None else None
    sim, how = vis, ("image" if vis is not None else None)
    if vis is None or vis < 0.97:
        byt = _byte_similarity(b, c)
        if byt is not None and (sim is None or byt > sim) and byt >= 0.5:
            sim, how = byt, "bytes"
    try:
        con.execute("INSERT OR REPLACE INTO cand_sim(a, b, k, sim, how) VALUES(?,?,?,?,?)",
                    (b["sha256"], c["sha256"], k, sim, how))
    except Exception:
        pass
    return sim, how


def visual_similarity(b: dict, c: dict) -> float | None:
    """Similarity 0..1 that c is the same picture as broken b; None if not verifiable."""
    return similarity_detail(b, c)[0]


_coarse: dict[str, np.ndarray | None] = {}


def _coarse_vec(f: dict) -> np.ndarray | None:
    """32x32 grey version of the whole thumbnail (cached per process)."""
    sha = f["sha256"]
    if sha not in _coarse:
        v = None
        if f.get("thumb"):
            try:
                im = Image.open(Path(settings.thumbs_dir) / f["thumb"]).convert("L")
                v = np.asarray(im.resize((32, 32), Image.Resampling.BOX), np.float32)
            except Exception:
                v = None
        _coarse[sha] = v
    return _coarse[sha]


def _region_key(b: dict) -> str:
    return f"{SIM_VER}:{b.get('intact_fraction')}:{b.get('orientation')}"


def search_visual(cat: Catalog, fid: int, top: int = 6) -> int:
    """Compare the intact part with every intact image of the same aspect ratio (coarse),
    verify the best ones precisely and store them in cand_sim. Returns the number verified.
    Runs in the worker after a scan, so name/time/hash pre-selection cannot miss a copy."""
    b = cat.files.get(fid)
    box = _intact_box(b) if b else None
    if box is None:
        return 0
    vb = _coarse_vec(b)
    if vb is None:
        return 0
    l, t, r, btm = (int(round(x * 32)) for x in box)
    if r - l < 4 or btm - t < 4:
        return 0

    def part(v):
        return cv2.resize(v[t:btm, l:r], (12, 12), interpolation=cv2.INTER_AREA).ravel()

    pb = part(vb)
    pb = pb - pb.mean()
    nb = float(np.linalg.norm(pb))
    if nb < 1e-3:
        return 0
    ar_b = _display_ar(b)
    fam = FAMILY.get(b.get("format") or "")
    scored = []
    for c in cat.files.values():
        if c["id"] == fid or c["sha256"] == b["sha256"] or c.get("integrity") not in (None, "ok"):
            continue
        if fam and FAMILY.get(c.get("format") or "") != fam:
            continue
        ar_c = _display_ar(c)
        if not ar_b or not ar_c or abs(ar_b - ar_c) > 0.02 * ar_b:
            continue
        vc = _coarse_vec(c)
        if vc is None:
            continue
        pc = part(vc)
        pc = pc - pc.mean()
        nc = float(np.linalg.norm(pc))
        if nc < 1e-3:
            continue
        scored.append((float(pb @ pc) / (nb * nc), c["id"]))
    scored.sort(reverse=True)
    n = 0
    for corr, cid in scored[:top]:
        if corr < 0.5:
            break
        visual_similarity(b, cat.files[cid])
        n += 1
    return n


def run_visual_search(job=None) -> int:
    """Worker phase: visual replacement search for broken images not searched yet."""
    cat = get_catalog()
    con = get_con()
    done = {(r[0], r[1]) for r in con.execute("SELECT sha, k FROM repl_search")}
    todo = [f for f in cat.files.values()
            if severity_of(f) and (f["sha256"], _region_key(f)) not in done]
    for n, f in enumerate(todo, 1):
        search_visual(cat, f["id"])
        con.execute("INSERT OR REPLACE INTO repl_search(sha, k, at) VALUES(?,?,strftime('%s','now'))",
                    (f["sha256"], _region_key(f)))
        if job is not None:
            job.update(done=n, total=len(todo))
            job.checkpoint()
    return len(todo)


# ---------------------------------------------------------------- candidates
def candidates(cat: Catalog, fid: int, limit: int = 6, min_sim: float | None = None,
               include_rejected: bool = False) -> list[dict]:
    """Verified replacement candidates, best first.

    include_rejected also returns pre-selected candidates below the similarity
    threshold (marked rejected=True) so the UI can explain why none was offered."""
    b = cat.files.get(fid)
    if not b or b.get("media") == "video":       # broken videos: no replacement search (yet)
        return []
    if min_sim is None:
        min_sim = float(get_prefs().get("replace_min_similarity", 0.9))
    fam = FAMILY.get(b.get("format") or "")
    scores: dict[int, float] = {}
    reasons: dict[int, list[str]] = {}

    def add(i: int, pts: float, why: str):
        scores[i] = scores.get(i, 0) + pts
        reasons.setdefault(i, []).append(why)

    for i in cat.by_stem.get(b["_stem"], []):
        add(i, 40, tr("broken.same_name"))
    same_time = tr("broken.same_time")
    for t in {t for t in (b.get("taken_at"), b["_fts"]) if t}:
        for i in cat.by_time.get(t, []):
            if same_time not in reasons.get(i, []):
                add(i, 35, same_time)
    lvl = _region_level(b.get("intact_fraction"))
    if lvl:
        ref = np.uint64(i64_to_u64(b[f"rh{lvl}"] or 0))
        d = np.bitwise_count(cat.rh[lvl] ^ ref)
        for k in np.flatnonzero(d <= 14):
            dist = int(d[k])
            add(int(cat.ids[k]), 35 if dist <= 6 else 20 if dist <= 10 else 8,
                tr("broken.region_hash", dist=dist))

    # copies found by the visual search after the last scan
    image_search = tr("broken.image_search")
    for r in get_con().execute("SELECT b, sim FROM cand_sim WHERE a=? AND k=? AND sim >= 0.5",
                               (b["sha256"], _region_key(b))):
        for i in cat.by_sha.get(r[0], []):
            if image_search not in reasons.get(i, []):
                add(i, PRESELECT_MIN, image_search)

    ar_b = _display_ar(b)
    pre = []
    for i, s in scores.items():
        c = cat.files[i]
        if i == fid or c["sha256"] == b["sha256"] or c.get("integrity") not in (None, "ok"):
            continue
        if fam and FAMILY.get(c.get("format") or "") != fam:
            continue
        ar_c = _display_ar(c)
        if ar_b and ar_c and abs(ar_b - ar_c) > 0.02 * ar_b:
            continue                       # different aspect ratio: never the same picture
        if s >= PRESELECT_MIN:
            pre.append((s, i))
    pre.sort(key=lambda x: (-x[0], cat.files[x[1]]["path"]))

    out = []
    for s, i in pre[:VERIFY_MAX]:
        c = cat.files[i]
        sim, how = similarity_detail(b, c)
        r = list(reasons[i])
        ok = sim is not None and sim >= min_sim
        if sim is None:
            r.append(tr("broken.not_verifiable"))
        elif how == "bytes":
            r.insert(0, tr("broken.bytes_match", pct=round(sim * 100)))
        else:
            r.insert(0, tr("broken.image_match", pct=round(sim * 100)))
        if c.get("role") == "backup":
            r.append(tr("broken.in_backup"))
        bw, bh, cw, ch = b.get("width") or 0, b.get("height") or 0, c.get("width") or 0, c.get("height") or 0
        lower = bool(bw and cw and cw * ch < bw * bh)
        if lower:
            r.append(tr("broken.lower_res"))
        if ok or include_rejected:
            out.append({**public(c), "score": round(s), "similarity": sim, "method": how, "reasons": r,
                        "rejected": not ok, "_rank": (ok, sim or 0, not lower, c.get("role") == "backup", s)})
    out.sort(key=lambda x: x["_rank"], reverse=True)
    for x in out:
        x.pop("_rank")
    return out[:limit]


def list_broken(kind: str = "all", folder: str | None = None) -> dict:
    """kind: with | unsure | without | suspect | accepted | all.
    The certain cases: 'with' = best candidate reaches the similarity threshold (pre-selected),
    'unsure' = only candidates below it (replacing needs a confirmation), 'without' = no copy
    found at all. Suspects have their own tab."""
    cat = get_catalog()
    ok_flags = _flags("broken_ok")
    kept = {p for p, _ in _flags("keep")}
    min_sim = float(get_prefs().get("replace_min_similarity", 0.9))
    items = []
    blocks: dict = {}                 # source id -> why replacing is not possible there
    counts = {"with": 0, "unsure": 0, "without": 0, "suspect": 0, "accepted": 0}
    best_cache = cache_slot("broken_best")
    lang = current_lang()
    cand_sig = tuple(get_con().execute("SELECT COUNT(*), TOTAL(sim) FROM cand_sim").fetchone())
    if len(best_cache) > 50000:
        best_cache.clear()
    for f in cat.files.values():
        sev = severity_of(f)
        if sev is None:
            continue
        if folder and not (f["folder"] == folder or f["folder"].startswith(folder + "/")):
            continue
        accepted = (f["path"], f["sha256"]) in ok_flags
        key = (f["id"], min_sim, lang, cand_sig)
        if key not in best_cache:
            # the best candidate only changes with the index (cache slot), the visual search or the threshold
            cands = candidates(cat, f["id"], limit=1, min_sim=min_sim, include_rejected=True)
            best_cache[key] = cands[0] if cands else None
        best = best_cache[key]
        if accepted:
            k = "accepted"
        elif sev == "suspect":
            k = "suspect"
        else:
            k = "without" if not best else "unsure" if best["rejected"] else "with"
        counts[k] += 1
        if kind != "all" and kind != k:
            continue
        items.append({**public(f), "best": best, "accepted": accepted, "kept": f["path"] in kept,
                      "replace_block": _replace_block(f["path"], blocks)})
    items.sort(key=lambda x: x["path"])
    return {"items": items, "counts": counts, "min_similarity": min_sim}


def _replace_block(path: str, cache: dict) -> str:
    """'' if a broken picture at path can be replaced, else why not (read-only source, store
    folder missing ...); one check per source."""
    from . import replaced
    from .paths import library_of
    lib = library_of(path)
    if lib is None:
        return ""
    if lib.sid not in cache:
        try:
            cache[lib.sid] = replaced.block_reason(lib)
        except Exception:
            cache[lib.sid] = ""
    return cache[lib.sid]
