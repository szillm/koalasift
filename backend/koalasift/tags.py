# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Automatic tags: every picture with a CLIP vector is compared with a word list (about 300
built-in terms, German/English, plus the user's own terms); the best few are stored as tags.

- The key of a tag is its English word (what the model sees); the German word is shown in the
  German interface. Search and filters accept both.
- Scores are centred per term over the whole library (a term that fits everything, like "sky",
  does not win everywhere), then the top MAX_TAGS with a clear share are kept (at least MIN_TAGS).
- Tags the user removed stay removed (st.tag_removed, by content).
- Computed in the worker after the embeddings (job "classify") or by the job "tags".
"""
from __future__ import annotations

import hashlib
import json
import re

import numpy as np

from .db import get_prefs, set_prefs, tx
from .tags_terms import TERMS

VER = 1
MIN_TAGS, MAX_TAGS = 3, 5
SCALE = 100.0           # CLIP logit scale for the share of a term
MIN_SHARE = 0.08        # a 4th/5th tag needs at least this share of the softmax over terms
MAX_EXTRA = 200


def parse_extra(lines: list[str]) -> list[tuple[str, str]]:
    """User terms: "Deutsch = english" (or "Deutsch | english"); one word alone is used for both."""
    out, seen = [], set()
    for ln in lines or []:
        ln = str(ln).strip()
        if not ln or ln.startswith("#"):
            continue
        parts = [p.strip() for p in re.split(r"\s*[=|]\s*", ln, maxsplit=1)]
        de, en = (parts[0], parts[1]) if len(parts) == 2 and parts[1] else (parts[0], parts[0])
        de, en = de[:60], en[:80].lower()
        if de and en and en not in seen:
            seen.add(en)
            out.append((de, en))
    return out[:MAX_EXTRA]


def terms(con) -> list[tuple[str, str]]:
    extra = parse_extra(get_prefs(con).get("tag_terms_extra") or [])
    have = {en for _, en in TERMS}
    return list(TERMS) + [(de, en) for de, en in extra if en not in have]


def signature(con) -> str:
    return hashlib.sha1(json.dumps([VER, terms(con)]).encode()).hexdigest()[:16]


def label_map(con) -> dict[str, str]:
    """English key -> German word."""
    return {en: de for de, en in terms(con)}


def match_key(con, q: str) -> str | None:
    """A search word that is a tag (German or English, case ignored) -> its key."""
    w = (q or "").strip().lower()
    if not w:
        return None
    for de, en in terms(con):
        if w == en.lower() or w == de.lower() or w == re.sub(r"\s*\(.*\)$", "", de).lower():
            return en
    return None


def term_matrix(con, job=None) -> tuple[list[tuple[str, str]], np.ndarray]:
    from . import search
    ts = terms(con)
    vs = []
    for i, (_de, en) in enumerate(ts):
        vs.append(search.text_vector(con, f"a photo of {en}"))
        if job and i % 25 == 0:
            job.checkpoint()
    return ts, np.stack(vs).astype(np.float32)


def pick(S: np.ndarray, mean: np.ndarray | None = None) -> list[list[tuple[int, float]]]:
    """Per row of similarities (pictures x terms): indices and scores of the tags to keep.
    Each term is centred on its library mean (given, or the mean of S), so that terms which
    match every picture a little do not win everywhere."""
    C = S - (S.mean(axis=0, keepdims=True) if mean is None else mean[None, :])
    L = SCALE * C
    L -= L.max(axis=1, keepdims=True)
    P = np.exp(L)
    P /= P.sum(axis=1, keepdims=True)
    out = []
    for row in P:
        idx = np.argsort(-row)[:MAX_TAGS]
        keep = [(int(j), float(row[j])) for n, j in enumerate(idx) if n < MIN_TAGS or row[j] >= MIN_SHARE]
        out.append(keep)
    return out


CHUNK = 2000


def _emb(blob) -> np.ndarray:
    e = np.frombuffer(blob, np.float16).astype(np.float32)
    return e / (np.linalg.norm(e) + 1e-9)


def update(con, job=None, all_: bool = False) -> int:
    """Tags for the pictures that have a CLIP vector but no tags yet (all of them when the word
    list changed). Works in chunks so that memory stays small on big libraries. Returns the
    number of pictures tagged."""
    from . import classify
    sig = signature(con)
    prefs = get_prefs(con)
    if prefs.get("tags_sig") != sig:
        all_ = True
    if not all_:
        n = con.execute("SELECT COUNT(*) FROM ai_scan a WHERE a.ver=? AND a.emb IS NOT NULL AND NOT EXISTS "
                        "(SELECT 1 FROM file_tags t WHERE t.sha=a.sha AND t.ver=?)", (classify.AI_VER, VER)).fetchone()[0]
        if not n:
            return 0
    shas = [r[0] for r in con.execute("SELECT sha FROM ai_scan WHERE ver=? AND emb IS NOT NULL ORDER BY sha",
                                      (classify.AI_VER,))]
    if not shas:
        if prefs.get("tags_sig") != sig:
            set_prefs({"tags_sig": sig}, con)
        return 0
    ts, T = term_matrix(con, job)
    # library mean of the similarities = (mean of the normalised vectors) @ T (linear), in chunks
    acc = np.zeros(T.shape[1], np.float64)
    for i in range(0, len(shas), CHUNK):
        part = shas[i:i + CHUNK]
        q = "SELECT emb FROM ai_scan WHERE sha IN (%s)" % ",".join("?" * len(part))
        acc += np.sum([_emb(r[0]) for r in con.execute(q, part)], axis=0)
        if job:
            job.checkpoint()
    mean = (acc / len(shas)).astype(np.float32) @ T.T
    have = set() if all_ else {r[0] for r in con.execute("SELECT DISTINCT sha FROM file_tags WHERE ver=?", (VER,))}
    todo = [s for s in shas if s not in have]
    if all_:
        with tx(con):
            con.execute("DELETE FROM file_tags")
    for i in range(0, len(todo), CHUNK):
        part = todo[i:i + CHUNK]
        q = "SELECT sha, emb FROM ai_scan WHERE sha IN (%s)" % ",".join("?" * len(part))
        rows = con.execute(q, part).fetchall()
        E = np.stack([_emb(r[1]) for r in rows])
        picks = pick(E @ T.T, mean)
        with tx(con):
            for (sha, _e), pk in zip(rows, picks):
                con.execute("DELETE FROM file_tags WHERE sha=?", (sha,))
                con.executemany("INSERT OR REPLACE INTO file_tags(sha, tag, score, ver) VALUES(?,?,?,?)",
                                [(sha, ts[j][1], round(p, 4), VER) for j, p in pk])
        if job:
            job.checkpoint()
    set_prefs({"tags_sig": sig}, con)
    return len(todo)


def of_sha(con, sha: str) -> list[dict]:
    removed = {r[0] for r in con.execute("SELECT tag FROM st.tag_removed WHERE sha=?", (sha,))}
    lm = label_map(con)
    return [{"tag": r[0], "de": lm.get(r[0], r[0]), "en": r[0], "score": r[1]}
            for r in con.execute("SELECT tag, score FROM file_tags WHERE sha=? ORDER BY score DESC", (sha,))
            if r[0] not in removed]


def shas_with(con, tag: str) -> set[str]:
    removed = {r[0] for r in con.execute("SELECT sha FROM st.tag_removed WHERE tag=?", (tag,))}
    return {r[0] for r in con.execute("SELECT sha FROM file_tags WHERE tag=?", (tag,))} - removed


def remove(con, sha: str, tag: str) -> None:
    import time
    con.execute("INSERT OR REPLACE INTO st.tag_removed(sha, tag, at) VALUES(?,?,?)", (sha, tag, time.time()))


def counts(con, shas: set[str] | None = None) -> list[dict]:
    removed = {(r[0], r[1]) for r in con.execute("SELECT sha, tag FROM st.tag_removed")}
    c: dict[str, int] = {}
    for sha, tag in con.execute("SELECT sha, tag FROM file_tags"):
        if (shas is None or sha in shas) and (sha, tag) not in removed:
            c[tag] = c.get(tag, 0) + 1
    lm = label_map(con)
    return sorted(({"tag": k, "de": lm.get(k, k), "en": k, "n": v} for k, v in c.items()), key=lambda x: -x["n"])
