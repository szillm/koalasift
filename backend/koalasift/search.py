# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Content search ("Strand", "Hund", "snow", "birthday cake"), fully local.

The query text is turned into a CLIP text embedding (the model already used for the
suggestions, data/models/clip) and compared with the stored image embeddings (index.db ai_scan,
computed by the worker from the thumbnails; videos by their thumbnail frame). The CLIP model
understands English; German words are translated with a built-in table of common photo terms
(compound words are split: "Geburtstagskuchen" -> "birthday cake"), unknown words are passed on
unchanged. Nothing leaves the server.

Ranking: cosine similarity to the prompt "a photo of <query>". A result counts when it is
clearly above the typical similarity of the library (mean + k * standard deviation, at least an
absolute floor), so a query that matches nothing returns few or no pictures.
"""
from __future__ import annotations

import re
import threading
import time

import numpy as np

from .db import get_con

DE_EN = {
    # nature, places, weather
    "strand": "beach", "meer": "sea", "see": "lake", "ozean": "ocean", "wasser": "water", "welle": "wave", "wellen": "waves",
    "berg": "mountain", "berge": "mountains", "gebirge": "mountains", "alpen": "alps", "wald": "forest", "baum": "tree",
    "bäume": "trees", "blume": "flower", "blumen": "flowers", "wiese": "meadow", "feld": "field", "garten": "garden",
    "park": "park", "fluss": "river", "bach": "stream", "wasserfall": "waterfall", "insel": "island", "wüste": "desert",
    "himmel": "sky", "wolke": "cloud", "wolken": "clouds", "sonne": "sun", "sonnenuntergang": "sunset",
    "sonnenaufgang": "sunrise", "mond": "moon", "sterne": "stars", "nacht": "night", "regen": "rain",
    "regenbogen": "rainbow", "schnee": "snow", "eis": "ice", "nebel": "fog", "gewitter": "thunderstorm", "winter": "winter",
    "sommer": "summer", "herbst": "autumn", "frühling": "spring", "landschaft": "landscape", "stadt": "city",
    "straße": "street", "strasse": "street", "brücke": "bridge", "haus": "house", "kirche": "church", "burg": "castle",
    "schloss": "castle", "turm": "tower", "hafen": "harbor", "flughafen": "airport", "bahnhof": "train station",
    "küste": "coast", "hügel": "hill", "höhle": "cave", "vulkan": "volcano", "felsen": "rocks", "sand": "sand",
    "rakete": "rocket", "weltraum": "space", "astronaut": "astronaut", "satellit": "satellite",
    # animals
    "hund": "dog", "hunde": "dogs", "katze": "cat", "katzen": "cats", "pferd": "horse", "vogel": "bird", "vögel": "birds",
    "fisch": "fish", "kuh": "cow", "schaf": "sheep", "ente": "duck", "möwe": "seagull", "reh": "deer", "hase": "rabbit",
    "kaninchen": "rabbit", "schmetterling": "butterfly", "biene": "bee", "spinne": "spider", "alligator": "alligator",
    "krokodil": "crocodile", "schildkröte": "turtle", "tier": "animal", "tiere": "animals", "zoo": "zoo", "welpe": "puppy",
    # people, events
    "mensch": "person", "menschen": "people", "person": "person", "personen": "people", "kind": "child",
    "kinder": "children", "baby": "baby", "familie": "family", "freunde": "friends", "hochzeit": "wedding",
    "braut": "bride", "geburtstag": "birthday", "party": "party", "feier": "celebration", "weihnachten": "christmas",
    "weihnachtsbaum": "christmas tree", "ostern": "easter", "silvester": "new year's eve", "feuerwerk": "fireworks",
    "konzert": "concert", "urlaub": "vacation", "reise": "travel", "ausflug": "trip", "wanderung": "hiking",
    "einschulung": "first day of school", "selfie": "selfie", "gruppe": "group", "porträt": "portrait",
    "portrait": "portrait", "gesicht": "face", "lächeln": "smile", "sport": "sports", "fußball": "soccer",
    "fussball": "soccer", "schwimmen": "swimming", "ski": "skiing", "fahrrad": "bicycle", "zelt": "tent", "camping": "camping",
    # food, things
    "kuchen": "cake", "torte": "cake", "kerzen": "candles", "kerze": "candle", "essen": "food", "pizza": "pizza",
    "eis am stiel": "ice cream", "getränk": "drink", "bier": "beer", "wein": "wine", "kaffee": "coffee", "frühstück": "breakfast",
    "obst": "fruit", "gemüse": "vegetables", "brot": "bread", "grill": "barbecue", "grillen": "barbecue",
    "auto": "car", "autos": "cars", "zug": "train", "flugzeug": "airplane", "schiff": "ship", "boot": "boat",
    "motorrad": "motorcycle", "bus": "bus", "ballon": "balloon", "luftballon": "balloon", "luftballons": "balloons",
    "geschenk": "gift", "geschenke": "gifts", "spielzeug": "toy", "buch": "book", "bücher": "books", "computer": "computer",
    "handy": "phone", "bildschirm": "screen", "bildschirmfoto": "screenshot", "dokument": "document", "dokumente": "documents",
    "brief": "letter", "rechnung": "invoice", "ausweis": "identity card", "karte": "map", "tafel": "whiteboard",
    "zeichnung": "drawing", "gemälde": "painting", "text": "text", "schild": "sign", "tisch": "table", "stuhl": "chair",
    "bett": "bed", "küche": "kitchen", "zimmer": "room", "wohnzimmer": "living room", "fenster": "window", "tür": "door",
    "licht": "light", "lampe": "lamp", "uhr": "clock", "brille": "glasses", "hut": "hat", "kleid": "dress",
    "rot": "red", "blau": "blue", "grün": "green", "gelb": "yellow", "schwarz": "black", "weiß": "white", "weiss": "white",
    "bunt": "colorful", "dunkel": "dark", "hell": "bright",
    # function words
    "und": "and", "mit": "with", "im": "in the", "in": "in", "am": "at the", "auf": "on", "unter": "under", "vor": "in front of",
    "der": "", "die": "", "das": "", "ein": "a", "eine": "a", "einem": "a", "einer": "a", "von": "of", "zum": "to the",
}
_LINK = ("s", "es", "n", "en", "")                    # Fugen elements in compounds
_cache: dict = {"sig": None, "shas": [], "emb": None, "at": 0.0}
_lock = threading.Lock()


def _merge_terms() -> None:
    """The word list of the automatic tags doubles as translation table (German -> English)."""
    from .tags_terms import TERMS
    for de, en in TERMS:
        w = re.sub(r"\s*\(.*\)$", "", de).strip().lower()
        if " " not in w and w not in DE_EN:
            DE_EN[w] = en


_merge_terms()


def _compound(w: str) -> str | None:
    """Split a German compound into known words ("geburtstagskuchen" -> "birthday cake")."""
    if w in DE_EN:
        return DE_EN[w]
    for i in range(len(w) - 3, 2, -1):
        head, tail = w[:i], w[i:]
        if tail in DE_EN and DE_EN[tail]:
            for link in _LINK:
                h = head[: len(head) - len(link)] if link and head.endswith(link) else (head if not link else None)
                if h and h in DE_EN and DE_EN[h]:
                    return f"{DE_EN[h]} {DE_EN[tail]}"
                if h:
                    sub = _compound(h)
                    if sub:
                        return f"{sub} {DE_EN[tail]}"
    return None


def translate(q: str) -> str:
    """German -> English for the CLIP text model; English (and unknown) words stay as they are."""
    words = re.findall(r"[\wäöüß'-]+", (q or "").lower())
    out = []
    for w in words:
        t = _compound(w)
        if t is None:
            out.append(w)
        elif t:
            out.append(t)
    return " ".join(out).strip()


def prompt_for(q: str) -> str:
    t = translate(q)
    return f"a photo of {t}" if t and not t.startswith(("a photo", "photo of")) else t


def _signature(con) -> tuple:
    r = con.execute("SELECT COUNT(*), MAX(at) FROM ai_scan WHERE emb IS NOT NULL").fetchone()
    return (r[0], r[1])


def _matrix(con) -> tuple[list[str], np.ndarray | None]:
    sig = _signature(con)
    with _lock:
        if _cache["sig"] != sig:
            shas, embs = [], []
            for sha, emb in con.execute("SELECT sha, emb FROM ai_scan WHERE emb IS NOT NULL"):
                v = np.frombuffer(emb, np.float16)
                if v.size == 512:
                    shas.append(sha)
                    embs.append(v)
            _cache.update(sig=sig, shas=shas, emb=np.stack(embs).astype(np.float32) if embs else None, at=time.time())
        return _cache["shas"], _cache["emb"]


TEMPLATES = ("a photo of {}", "{}", "a picture showing {}", "an image of {}")


def text_vector(con, prompt: str) -> np.ndarray:
    """Mean of a few phrasings of the query (the usual CLIP prompt ensemble: steadier ranking than
    one sentence). Cached in ai_text (key "q:" + prompt), so a repeated query needs no model run."""
    from .classify import _Clip
    key = "q2:" + prompt
    r = con.execute("SELECT emb FROM ai_text WHERE prompt=?", (key,)).fetchone()
    if r:
        return np.frombuffer(r["emb"], np.float32)
    term = prompt[len("a photo of "):] if prompt.startswith("a photo of ") else prompt
    vs = np.asarray(_Clip.get().text([t.format(term) for t in TEMPLATES]), np.float32)
    vs /= np.linalg.norm(vs, axis=1, keepdims=True) + 1e-9
    v = vs.mean(axis=0)
    v = (v / (np.linalg.norm(v) + 1e-9)).astype(np.float32)
    con.execute("INSERT OR REPLACE INTO ai_text(prompt, emb) VALUES(?, ?)", (key, v.tobytes()))
    return v


def status(con=None) -> dict:
    from . import classify
    con = con or get_con()
    have = con.execute("SELECT COUNT(DISTINCT a.sha) FROM ai_scan a JOIN files f ON f.sha256=a.sha "
                       "WHERE a.emb IS NOT NULL AND f.status='present'").fetchone()[0]
    todo = len(classify.todo(con)) if classify.models_present() else None
    return {"models": classify.models_present(), "with_embedding": have, "missing": todo}


def scores(con, q: str) -> tuple[dict[str, float], float, str]:
    """sha -> similarity for all pictures with an embedding; plus the threshold and the prompt."""
    prompt = prompt_for(q)
    if not prompt:
        return {}, 1.0, ""
    shas, m = _matrix(con)
    if m is None:
        return {}, 1.0, prompt
    v = text_vector(con, prompt)
    s = m @ v
    thr = max(0.19, float(s.mean() + 1.6 * s.std()))
    return dict(zip(shas, s.tolist())), thr, prompt


def search(q: str, media: str = "", year: str = "", source: str = "", kept: bool = False,
           limit: int = 300, all_scores: bool = False) -> dict:
    """Pictures matching the query, best first. Filters: media image|video, year (YYYY), source
    prefix, kept (only pictures in the basket column "keep" or marked as kept)."""
    from . import bins, sources
    from .catalog import get_catalog, public
    from . import tags
    con = get_con()
    sc, thr, prompt = scores(con, q)
    tag = tags.match_key(con, q)
    tagged = tags.shas_with(con, tag) if tag else set()
    frames = video_hits(con, prompt, thr) if prompt else {}
    cat = get_catalog()
    keep_paths = set(bins.paths(con, "keep")) | {p for (p,) in con.execute("SELECT path FROM st.file_flags WHERE flag='keep'")} if kept else None
    src_lib = sources.by_prefix(source) if source else None
    items = []
    for f in cat.files.values():
        s = sc.get(f["sha256"])
        by_tag = f["sha256"] in tagged
        fr = frames.get(f["sha256"])
        if fr and (s is None or fr[1] > s):
            s = fr[1]
        if s is None and by_tag:
            s = thr
        if s is None or (not all_scores and s < thr and not by_tag):
            continue
        if year and not (f.get("taken_at") or "").startswith(year):
            continue
        if src_lib is not None and sources.library_of(f["path"]) is not src_lib:
            continue
        if keep_paths is not None and f["path"] not in keep_paths:
            continue
        if not sources.in_filter(f["path"]):
            continue
        it = {**public(f), "score": round(max(s, thr) if by_tag else s, 4)}
        if by_tag:
            it["tag"] = True
        if fr and fr[1] >= thr:
            it["at"] = fr[0]                   # video: position of the best matching frame (seconds)
        items.append(it)
    items.sort(key=lambda x: -x["score"])
    seen, uniq = set(), []
    for it in items:                                 # one entry per content (copies share the score)
        if it.get("sha256") in seen:
            continue
        seen.add(it.get("sha256"))
        uniq.append(it)
    media_counts = sources.media_counts(uniq)
    if media:
        uniq = [it for it in uniq if sources.media_of(it) == media]
    years = sorted({(f.get("taken_at") or "")[:4] for f in uniq if (f.get("taken_at") or "")[:4].isdigit()}, reverse=True)
    return {"q": q, "prompt": prompt, "threshold": round(thr, 4), "total": len(uniq), "items": uniq[:limit], "years": years,
            "tag": {"key": tag, "de": tags.label_map(con).get(tag, tag)} if tag else None,
            "media_counts": media_counts,
            **status(con)}


def video_hits(con, prompt: str, thr: float) -> dict[str, tuple[float, float]]:
    """Video search: sha -> (seconds, similarity) of the best matching frame (videoframes.py)."""
    if not con.execute("SELECT 1 FROM video_frames WHERE emb IS NOT NULL LIMIT 1").fetchone():
        return {}
    v = text_vector(con, prompt)
    best: dict[str, tuple[float, float]] = {}
    cur = con.execute("SELECT sha, t, emb FROM video_frames WHERE emb IS NOT NULL")
    while rows := cur.fetchmany(4000):                # in blocks: the frames never sit in memory at once
        M_ = np.stack([np.frombuffer(r[2], np.float16).astype(np.float32) for r in rows])
        sims = (M_ @ v) / (np.sqrt(np.einsum("ij,ij->i", M_, M_)) + 1e-9)
        for (sha, t, _e), x in zip(rows, sims.tolist()):
            if sha not in best or x > best[sha][1]:
                best[sha] = (float(t), float(x))
    return best


def similar(ids: list[int], min_sim: float = 0.8, limit: int = 300, media: str = "") -> dict:
    """"More like this": pictures whose CLIP vector is close to the mean vector of the given ones."""
    from . import sources
    from .catalog import get_catalog, public
    con = get_con()
    cat = get_catalog()
    qs = {cat.files[i]["sha256"] for i in ids if i in cat.files}
    shas, m = _matrix(con)
    if m is None or not qs:
        return {"items": [], "total": 0, "query": len(qs), "missing": len(qs), "query_items": []}
    idx = {s: n for n, s in enumerate(shas)}
    have = [idx[s] for s in qs if s in idx]
    if not have:
        return {"items": [], "total": 0, "query": len(qs), "missing": len(qs),
                "query_items": [public(cat.files[i]) for i in ids[:12] if i in cat.files]}
    norms = np.sqrt(np.einsum("ij,ij->i", m, m)) + 1e-9     # no normalised copy of the whole matrix
    q = (m[have] / norms[have, None]).mean(axis=0)
    q /= np.linalg.norm(q) + 1e-9
    sims = dict(zip(shas, ((m @ q) / norms).tolist()))
    items, seen = [], set(qs)
    for f in cat.files.values():
        s = sims.get(f["sha256"])
        if s is None or s < min_sim or f["sha256"] in seen or not sources.in_filter(f["path"]):
            continue
        if media and sources.media_of(f) != media:
            continue
        seen.add(f["sha256"])
        items.append({**public(f), "score": round(s, 4)})
    items.sort(key=lambda x: -x["score"])
    qitems = [public(cat.files[i]) for i in ids[:12] if i in cat.files]
    return {"items": items[:limit], "total": len(items), "query": len(qs), "missing": len(qs) - len(have),
            "min": min_sim, "query_items": qitems}
