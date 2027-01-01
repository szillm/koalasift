# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Best picture of a series or a group of similar pictures.

No extra model: the freely licensed aesthetic predictors we found are trained for larger CLIP
models (ViT-L/14) or come as PyTorch files only, so KoalaSift uses a documented heuristic instead:

- "appeal" from the CLIP image vector already there: similarity to a few "good photo" phrasings
  minus similarity to "bad photo" phrasings (vectors cached in ai_text by the worker, no model run
  in the web app);
- sharpness (Laplacian variance from the scan), exposure (share of almost black / almost white
  pixels of the thumbnail), resolution.

Each part is compared within the group (rank, not absolute values), weighted and summed. The best
picture is marked with a short reason ("schärfer, besser belichtet"); nothing is decided for the
user and nothing moves.
"""
from __future__ import annotations

import numpy as np

from .i18n import M

GOOD = ["a beautiful photo", "a professional, well composed photograph", "a sharp, well exposed photo",
        "a stunning picture with nice colours"]
BAD = ["a blurry photo", "a badly composed snapshot", "a dark, underexposed photo",
       "an overexposed, washed out photo", "a boring, dull photo"]
KEY = "aes1:"
W = {"appeal": 0.35, "sharp": 0.3, "exposure": 0.2, "res": 0.15}


def ensure_text(con) -> bool:
    """Worker: compute and cache the phrasing vectors (needs the CLIP text model)."""
    from .classify import _Clip
    missing = [p for p in GOOD + BAD
               if not con.execute("SELECT 1 FROM ai_text WHERE prompt=?", (KEY + p,)).fetchone()]
    if not missing:
        return True
    vs = np.asarray(_Clip.get().text(missing), np.float32)
    vs /= np.linalg.norm(vs, axis=1, keepdims=True) + 1e-9
    for p, v in zip(missing, vs):
        con.execute("INSERT OR REPLACE INTO ai_text(prompt, emb) VALUES(?, ?)", (KEY + p, v.astype(np.float32).tobytes()))
    return True


def _text(con):
    rows = {r[0][len(KEY):]: np.frombuffer(r[1], np.float32)
            for r in con.execute("SELECT prompt, emb FROM ai_text WHERE prompt LIKE ?", (KEY + "%",))}
    if not all(p in rows for p in GOOD + BAD):
        return None
    return np.stack([rows[p] for p in GOOD]), np.stack([rows[p] for p in BAD])


def appeal(con, shas: list[str]) -> dict[str, float]:
    """sha -> appeal (higher is better), only for pictures with a CLIP vector and cached phrasings."""
    t = _text(con)
    if t is None or not shas:
        return {}
    g, b = t
    q = ",".join("?" * len(shas))
    out = {}
    for sha, emb in con.execute(f"SELECT sha, emb FROM ai_scan WHERE emb IS NOT NULL AND sha IN ({q})", shas):
        v = np.frombuffer(emb, np.float16).astype(np.float32)
        v /= np.linalg.norm(v) + 1e-9
        out[sha] = float((g @ v).mean() - (b @ v).mean())
    return out


def _exposure(con, shas: list[str]) -> dict[str, float]:
    if not shas:
        return {}
    q = ",".join("?" * len(shas))
    return {r[0]: 1.0 - float(r[1] or 0) - float(r[2] or 0)
            for r in con.execute(f"SELECT sha, dark, bright FROM ai_scan WHERE sha IN ({q})", shas)}


def _rank01(vals: dict[int, float | None]) -> dict[int, float]:
    """Rank within the group scaled to 0..1 (ties share the mean); missing values count 0.5."""
    known = {k: v for k, v in vals.items() if v is not None}
    out = {k: 0.5 for k in vals}
    if len(known) < 2:
        return out
    order = sorted(known, key=lambda k: known[k])
    n = len(order)
    i = 0
    while i < n:
        j = i
        while j + 1 < n and abs(known[order[j + 1]] - known[order[i]]) < 1e-9:
            j += 1
        r = ((i + j) / 2) / (n - 1)
        for k in order[i:j + 1]:
            out[k] = r
        i = j + 1
    return out


def best_of(con, files: list[dict]) -> tuple[int | None, list[str]]:
    """(id of the best picture, reason markers) for a group of pictures (videos are skipped)."""
    imgs = [f for f in files if (f.get("media") or "image") == "image" and f.get("integrity", "ok") == "ok"]
    if len(imgs) < 2:
        return None, []
    shas = list({f["sha256"] for f in imgs})
    ap = appeal(con, shas)
    ex = _exposure(con, shas)
    parts = {
        "appeal": _rank01({f["id"]: ap.get(f["sha256"]) for f in imgs}),
        "sharp": _rank01({f["id"]: f.get("sharpness") for f in imgs}),
        "exposure": _rank01({f["id"]: ex.get(f["sha256"]) for f in imgs}),
        "res": _rank01({f["id"]: (f.get("width") or 0) * (f.get("height") or 0) or None for f in imgs}),
    }
    score = {f["id"]: sum(W[k] * parts[k][f["id"]] for k in W) for f in imgs}
    best = max(imgs, key=lambda f: (score[f["id"]], -len(f["path"])))
    b = best["id"]
    others = [f for f in imgs if f["id"] != b]
    reasons = []
    if best.get("sharpness") is not None and all((o.get("sharpness") or 0) < best["sharpness"] * 0.9 for o in others):
        reasons.append(M("quality.sharper"))
    eb = ex.get(best["sha256"])
    if eb is not None and all(ex.get(o["sha256"], 1.0) < eb - 0.03 for o in others):
        reasons.append(M("quality.better_exposed"))
    if ap.get(best["sha256"]) is not None and all(ap.get(o["sha256"], 9) < ap[best["sha256"]] - 0.003 for o in others):
        reasons.append(M("quality.more_appealing"))
    bpx = (best.get("width") or 0) * (best.get("height") or 0)
    if all((o.get("width") or 0) * (o.get("height") or 0) < bpx for o in others):
        reasons.append(M("quality.higher_res"))
    return b, reasons or [M("quality.overall")]
