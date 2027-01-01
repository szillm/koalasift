# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Learning detection: the user's decisions ("is a meme" / "is not") become examples, and a small
logistic regression per category learns from them on top of the CLIP image vector and the
existing features. Everything stays local; nothing is ever moved because of a model.

- Examples live in the state database (st.learn_examples), keyed by file content (sha), so they
  survive moves, renames and an index reset.
- A model per category (st.learn_models) becomes active only with MIN_EXAMPLES examples and at
  least MIN_CLASS of each kind; until then the previous detection decides alone.
- Training runs in the worker (job "learn"): after every AUTO_EVERY new examples and on request.
- The shown accuracy is measured on examples the model did not see (k-fold cross validation).
"""
from __future__ import annotations

import json
import time

import numpy as np

from .i18n import M

CATS = ("meme", "screenshot", "document", "failed", "sensitive")
# suggestion categories that count as one learning category
ALIAS = {"greeting": "meme", "poor": "failed"}
MIN_EXAMPLES = 30
MIN_CLASS = 5
AUTO_EVERY = 20
WEIGHT = {"decision": 1.0, "skip": 0.5}      # "skip" in the suggestion list is a weak "no"
EXTRA = ("camera", "png", "aspect", "pixels", "sharp", "dark", "bright", "jpeg_q", "faces",
         "z_meme", "z_screenshot", "z_greeting", "z_document", "z_photo", "video")
MIX = 0.75                                    # share of the learned probability in the final score


def learn_cat(cat: str) -> str | None:
    c = ALIAS.get(cat, cat)
    return c if c in CATS else None


# ---------------------------------------------------------------- examples
def add_example(con, sha: str, cat: str, positive: bool, source: str = "decision") -> dict:
    """Store (or replace) one example. Returns {"queued": job id or None, "category": cat}."""
    c = learn_cat(cat)
    if not c or not sha:
        return {"category": None, "queued": None}
    con.execute("INSERT INTO st.learn_examples(sha, category, label, source, at) VALUES(?,?,?,?,?) "
                "ON CONFLICT(sha, category) DO UPDATE SET label=excluded.label, source=excluded.source, at=excluded.at",
                (sha, c, 1 if positive else 0, source if source in WEIGHT else "decision", time.time()))
    return {"category": c, "queued": maybe_queue(con)}


def remove_example(con, sha: str, cat: str) -> None:
    c = learn_cat(cat)
    if c:
        con.execute("DELETE FROM st.learn_examples WHERE sha=? AND category=?", (sha, c))


def new_since_training(con, cat: str) -> int:
    row = con.execute("SELECT trained_at FROM st.learn_models WHERE category=?", (cat,)).fetchone()
    t = row[0] if row else 0
    return con.execute("SELECT COUNT(*) FROM st.learn_examples WHERE category=? AND at>?", (cat, t)).fetchone()[0]


def maybe_queue(con) -> int | None:
    """Queue one training job when a category collected AUTO_EVERY new examples (once; never twice)."""
    if not any(new_since_training(con, c) >= AUTO_EVERY for c in CATS):
        return None
    if con.execute("SELECT 1 FROM jobs WHERE kind='learn' AND status IN ('queued','running')").fetchone():
        return None
    now = time.time()
    cur = con.execute("INSERT INTO jobs(kind, status, params, created_at, updated_at) VALUES('learn','queued',?,?,?)",
                      (json.dumps({"auto": True}), now, now))
    return cur.lastrowid


def reset(con, cat: str | None = None) -> int:
    cats = [learn_cat(cat)] if cat else list(CATS)
    n = 0
    for c in cats:
        if not c:
            continue
        n += con.execute("DELETE FROM st.learn_examples WHERE category=?", (c,)).rowcount
        con.execute("DELETE FROM st.learn_models WHERE category=?", (c,))
    return n


# ---------------------------------------------------------------- features
def _zero_shot(con, embs: np.ndarray) -> np.ndarray:
    from . import classify
    try:
        cats, _p, txt = classify.text_embeddings(con)
    except Exception:
        return np.zeros((len(embs), 5), np.float32)
    P = classify.category_probs(embs, cats, txt)
    return np.stack([P.get(k, np.zeros(len(embs))) for k in ("meme", "screenshot", "greeting", "document", "photo")], 1)


def features(con, shas: list[str]) -> tuple[list[str], np.ndarray]:
    """Feature rows for the files with a CLIP vector: [512 CLIP | len(EXTRA) extra]. Returns (shas kept, X)."""
    from . import classify
    from .catalog import get_catalog, has_camera
    if not shas:
        return [], np.zeros((0, 512 + len(EXTRA)), np.float32)
    rows = {}
    uniq = list(dict.fromkeys(shas))
    for i in range(0, len(uniq), 500):                    # only the wanted rows, never the whole table
        part = uniq[i:i + 500]
        q = ("SELECT sha, emb, dark, bright FROM ai_scan WHERE ver=? AND emb IS NOT NULL AND sha IN (%s)"
             % ",".join("?" * len(part)))
        for r in con.execute(q, (classify.AI_VER, *part)):
            rows[r[0]] = r
    keep = [s for s in shas if s in rows]
    if not keep:
        return [], np.zeros((0, 512 + len(EXTRA)), np.float32)
    E = np.stack([np.frombuffer(rows[s][1], np.float16).astype(np.float32) for s in keep])
    E /= np.linalg.norm(E, axis=1, keepdims=True) + 1e-9
    Z = _zero_shot(con, E)
    by_sha = {}
    for f in get_catalog().files.values():
        by_sha.setdefault(f["sha256"], f)
    faces = {r[0]: r[1] for r in con.execute("SELECT sha, COUNT(*) FROM faces GROUP BY sha")}
    X2 = np.zeros((len(keep), len(EXTRA)), np.float32)
    for i, s in enumerate(keep):
        f = by_sha.get(s) or {}
        w, h = f.get("width") or 1, f.get("height") or 1
        sh = f.get("sharpness")
        X2[i] = [1.0 if f and has_camera(f) else 0.0,
                 1.0 if f.get("format") == "PNG" else 0.0,
                 min(4.0, max(w, h) / max(1, min(w, h))) - 1.0,
                 np.log10(max(1, w * h)) - 6.0,
                 min(1.0, (sh if sh is not None else 60.0) / 100.0),
                 float(rows[s][2] or 0), float(rows[s][3] or 0),
                 (f.get("jpeg_quality") or 90) / 100.0,
                 min(3, faces.get(s, 0)) / 3.0,
                 *[float(z) for z in Z[i]],
                 1.0 if f.get("media") == "video" else 0.0]
    return keep, np.hstack([E, X2]).astype(np.float32)


# ---------------------------------------------------------------- model
def _sigmoid(z):
    return 1.0 / (1.0 + np.exp(-np.clip(z, -30, 30)))


def fit(X: np.ndarray, y: np.ndarray, w: np.ndarray | None = None, l2: float = 1.0, iters: int = 400):
    """Logistic regression (numpy, L-BFGS-free): standardised features, class-balanced sample
    weights, L2 penalty, gradient descent with a fixed step on the mean loss."""
    n, d = X.shape
    mu, sd = X.mean(0), X.std(0) + 1e-6
    Xs = (X - mu) / sd
    sw = np.ones(n) if w is None else w.astype(np.float64)
    pos = y == 1
    if pos.any() and (~pos).any():                        # balance yes and no
        sw = sw * np.where(pos, 0.5 / sw[pos].sum(), 0.5 / sw[~pos].sum()) * n
    W, b = np.zeros(d), 0.0
    lr = 0.5
    lam = l2 / max(1, n)
    for _ in range(iters):
        p = _sigmoid(Xs @ W + b)
        g = sw * (p - y)
        W -= lr * (Xs.T @ g / n + lam * W)
        b -= lr * g.mean()
    return {"w": W.astype(np.float32), "b": float(b), "mu": mu.astype(np.float32), "sd": sd.astype(np.float32)}


def predict(m: dict, X: np.ndarray) -> np.ndarray:
    return _sigmoid(((X - m["mu"]) / m["sd"]) @ m["w"] + m["b"])


def cv_accuracy(X, y, w, k: int = 5) -> float:
    """Balanced accuracy on held-out folds (deterministic fold split)."""
    n = len(y)
    k = max(2, min(k, int(min((y == 1).sum(), (y == 0).sum()))))
    idx = np.arange(n)
    rng = np.random.default_rng(7)
    rng.shuffle(idx)
    pred = np.zeros(n)
    for f in range(k):
        te = idx[f::k]
        tr_ = np.setdiff1d(idx, te)
        if len(set(y[tr_])) < 2:
            return 0.0
        pred[te] = predict(fit(X[tr_], y[tr_], w[tr_]), X[te])
    hit = (pred >= 0.5) == (y == 1)
    return float(0.5 * hit[y == 1].mean() + 0.5 * hit[y == 0].mean())


def _examples(con, cat: str):
    rows = con.execute("SELECT sha, label, source FROM st.learn_examples WHERE category=? ORDER BY sha", (cat,)).fetchall()
    return [r[0] for r in rows], {r[0]: (r[1], WEIGHT.get(r[2], 1.0)) for r in rows}


def train(con, cat: str) -> dict:
    """Train one category; stores the model (inactive when there are too few examples)."""
    shas, lab = _examples(con, cat)
    keep, X = features(con, shas)
    y = np.array([lab[s][0] for s in keep], np.float64)
    w = np.array([lab[s][1] for s in keep], np.float64)
    n, npos = len(y), int(y.sum())
    info = {"category": cat, "examples": len(shas), "usable": n, "positive": npos, "negative": n - npos}
    enough = n >= MIN_EXAMPLES and npos >= MIN_CLASS and n - npos >= MIN_CLASS
    acc = cv_accuracy(X, y, w) if enough else None
    blob = None
    if enough:
        m = fit(X, y, w)
        blob = np.concatenate([m["w"], m["mu"], m["sd"], np.array([m["b"]], np.float32)]).astype(np.float32).tobytes()
    from .db import tx
    with tx(con):
        _store(con, cat, blob, X.shape[1], n, npos, acc, enough)
    info.update(active=enough, accuracy=acc)
    _CACHE.clear()
    return info


def _store(con, cat, blob, dim, n, npos, acc, enough) -> None:
    con.execute("INSERT INTO st.learn_models(category, model, dim, examples, positive, accuracy, active, trained_at) "
                "VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(category) DO UPDATE SET model=excluded.model, dim=excluded.dim, "
                "examples=excluded.examples, positive=excluded.positive, accuracy=excluded.accuracy, "
                "active=excluded.active, trained_at=excluded.trained_at",
                (cat, blob, dim, n, npos, acc, 1 if enough else 0, time.time()))


_CACHE: dict[str, tuple[float, dict | None]] = {}


def model(con, cat: str) -> dict | None:
    row = con.execute("SELECT model, dim, active, trained_at FROM st.learn_models WHERE category=?", (cat,)).fetchone()
    if not row or not row[2] or not row[0]:
        return None
    hit = _CACHE.get(cat)
    if hit and hit[0] == row[3]:
        return hit[1]
    d = int(row[1])
    a = np.frombuffer(row[0], np.float32)
    m = {"w": a[:d], "mu": a[d:2 * d], "sd": a[2 * d:3 * d], "b": float(a[3 * d])}
    _CACHE[cat] = (row[3], m)
    return m


CHUNK = 4000                                  # rows per feature block: keeps the app's memory small
_PCACHE: dict = {"key": None, "p": {}}


def _chunks(seq, n=CHUNK):
    for i in range(0, len(seq), n):
        yield seq[i:i + n]


def probabilities(con, shas: list[str], cats=CATS) -> dict[str, dict[str, float]]:
    """{sha: {category: p}} for the active models; empty when no model is active. Computed in
    blocks and remembered per model version (the content of a sha never changes)."""
    models = {c: model(con, c) for c in cats}
    models = {c: m for c, m in models.items() if m is not None}
    if not models or not shas:
        return {}
    key = tuple(sorted((c, _CACHE[c][0]) for c in models))
    if _PCACHE["key"] != key or len(_PCACHE["p"]) > 300_000:
        _PCACHE.update(key=key, p={})
    cache = _PCACHE["p"]
    miss = [s for s in dict.fromkeys(shas) if s not in cache]
    for part in _chunks(miss):
        keep, X = features(con, part)
        got = {s: {} for s in keep}
        for c, m in models.items():
            if X.shape[1] != len(m["w"]):
                continue
            for s, v in zip(keep, predict(m, X)):
                got[s][c] = float(v)
        cache.update(got)
        for s in set(part) - set(keep):           # no CLIP vector (yet): ask again next time
            cache.pop(s, None)
    return {s: cache[s] for s in shas if s in cache}


def uncertain(con, cat: str, shas: list[str], limit: int) -> tuple[list[tuple[str, float]], int, bool]:
    """The pictures the detection is least sure about: [(sha, p)] with p nearest 0.5 first,
    the number of pictures with a CLIP vector, and whether a learned model decided."""
    m = model(con, cat)
    best: list[tuple[float, str, float]] = []
    total = 0
    ex = {n: i for i, n in enumerate(EXTRA)}
    off = 512
    for part in _chunks(list(dict.fromkeys(shas))):
        keep, X = features(con, part)
        if not keep:
            continue
        total += len(keep)
        if m is not None and X.shape[1] == len(m["w"]):
            p = predict(m, X)
        elif cat == "meme":                     # no model yet: the zero-shot share / quality features
            p = X[:, off + ex["z_meme"]] + X[:, off + ex["z_greeting"]]
        elif cat == "screenshot":
            p = X[:, off + ex["z_screenshot"]]
        elif cat == "document":
            p = X[:, off + ex["z_document"]]
        elif cat == "failed":
            p = np.clip(1.0 - X[:, off + ex["sharp"]] + X[:, off + ex["dark"]], 0, 1)
        else:
            p = 1.0 - X[:, off + ex["z_photo"]]
        best += [(abs(float(v) - 0.5), s, float(v)) for s, v in zip(keep, p)]
        best.sort(key=lambda t: t[0])
        del best[limit:]
    return [(s, v) for _d, s, v in best], total, m is not None


def mix(old: float, p: float) -> float:
    return MIX * p + (1 - MIX) * max(0.0, min(1.0, old))


# ---------------------------------------------------------------- status / uncertain cases
def status(con) -> dict:
    cats = {}
    for c in CATS:
        row = con.execute("SELECT examples, positive, accuracy, active, trained_at FROM st.learn_models WHERE category=?",
                          (c,)).fetchone()
        n = con.execute("SELECT COUNT(*), COALESCE(SUM(label),0) FROM st.learn_examples WHERE category=?", (c,)).fetchone()
        cats[c] = {"examples": n[0], "positive": int(n[1]), "negative": n[0] - int(n[1]),
                   "active": bool(row and row[3]), "accuracy": row[2] if row else None,
                   "trained_at": row[4] if row else None, "new": new_since_training(con, c)}
    job = con.execute("SELECT status FROM jobs WHERE kind='learn' ORDER BY id DESC LIMIT 1").fetchone()
    return {"categories": cats, "min_examples": MIN_EXAMPLES, "min_class": MIN_CLASS, "auto_every": AUTO_EVERY,
            "job": job[0] if job else None}


def run(con, job=None) -> list[dict]:
    """Worker job: train every category that has examples."""
    out = []
    cats = [c for c in CATS if con.execute("SELECT 1 FROM st.learn_examples WHERE category=? LIMIT 1", (c,)).fetchone()]
    for i, c in enumerate(cats):
        if job:
            job.update(force=True, phase=M("learn.phase_training", i=i + 1, n=len(cats)), total=len(cats), done=i)
        out.append(train(con, c))
    if job:
        act = sum(1 for o in out if o["active"])
        job.update(force=True, phase=M("worker.phase_done"), total=len(cats), done=len(cats),
                   message=M("learn.done", n=len(cats), active=act))
    return out
