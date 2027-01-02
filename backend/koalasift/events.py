# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Organize, part 1: events.

An event is a run of pictures and videos taken close together: sorted by capture time, a new
event starts after a gap of more than ``events_gap_hours`` (default 4 h) or when the GPS
position jumps by more than ``events_gps_km`` (default 50 km). Runs with fewer than
``events_min_items`` members (default 3) are not events: those pictures stay "loose".
Copies of the same picture (same SHA-256) count once.

Everything computed here lives in index.db (events, event_files, event_suggest) and is
rebuilt by the job "events" (button on the Events page, never automatic). What the user
decides lives in state.db and survives every rebuild:

* st.event_names   titles; recognised again by the overlap of the member hashes
* st.event_assign  confirmed / rejected suggestions for undated pictures; recognised by a few
                   member hashes ("anchors") of the event they were decided for

Per event: start/end, cover, GPS centroid -> nearest city (geo.py, optional download),
scene label by CLIP zero-shot on the stored image embeddings (only if the suggestions were
computed), persons seen on at least two members.

Undated pictures (no capture time, e.g. WhatsApp copies) get suggestions with a confidence
from: a date in the file name, a visually near-identical copy among the members, CLIP
similarity to the members and persons they share with the event.
"""
from __future__ import annotations

import datetime as dt
import json
import re
import time
from collections import Counter, defaultdict

import numpy as np

from . import geo
from .catalog import SCOPED_SQL, Row, filename_ts
from .db import get_prefs, tx
from .i18n import M

# scene key -> CLIP prompts (scores are summed per key; "other" are counter examples)
SCENES: dict[str, list[str]] = {
    "wedding": ["a photo of a wedding", "a bride and groom at their wedding"],
    "birthday": ["a birthday party with a cake", "people celebrating a birthday"],
    "beach": ["a holiday photo at the beach", "a sandy beach by the sea"],
    "mountains": ["a photo of mountains", "hiking in the mountains"],
    "snow": ["a snowy winter landscape", "people in the snow"],
    "city": ["a photo of a city street", "buildings in a city center"],
    "concert": ["a photo of a concert", "a band playing on stage"],
    "party": ["people at a party", "people at a dinner party"],
    "food": ["a photo of food", "a meal on a table"],
    "pets": ["a photo of a dog", "a photo of a cat"],
    "nature": ["a photo of nature", "a landscape photo of fields and forest"],
    "sport": ["a photo of a sports event", "people doing sports"],
    "christmas": ["a christmas tree with presents", "a christmas celebration"],
    "other": ["a photo", "a snapshot", "a photo of a room", "a photo of people", "a screenshot"],
}
CONTENT_SIM = 0.72          # content split: similarity to the running mean of the part
CONTENT_GAP_MIN = 45        # ... and at least this many minutes since the previous picture
SCENE_MIN = 0.35            # share of the probability mass a scene needs to name the event

_WA = re.compile(r"(?:IMG|VID|PTT|AUD|STK)-((?:19|20)\d{6})-WA\d+", re.I)
_YMD = re.compile(r"(?<!\d)((?:19|20)\d\d)[-_.]?(0[1-9]|1[0-2])[-_.]?(0[1-9]|[12]\d|3[01])(?!\d)")


def _ts(s: str | None) -> dt.datetime | None:
    if not s:
        return None
    try:
        return dt.datetime.fromisoformat(s[:19])
    except ValueError:
        return None


def name_date(name: str) -> tuple[dt.datetime | None, bool]:
    """(date or time from a file name, True if it includes the time of day)."""
    full = filename_ts(name)
    if full:
        return _ts(full), True
    m = _WA.search(name)
    if m:
        try:
            return dt.datetime.strptime(m.group(1), "%Y%m%d"), False
        except ValueError:
            return None, False
    m = _YMD.search(name)
    if m:
        try:
            return dt.datetime(int(m.group(1)), int(m.group(2)), int(m.group(3))), False
        except ValueError:
            return None, False
    return None, False


# ---------------------------------------------------------------- GPS backfill
def backfill_gps(con, job=None) -> int:
    """Files scanned before positions were stored: read the GPS tags once (exiftool only)."""
    from .imaging import exiftool, gps_of
    from .paths import abs_path
    rows = con.execute(
        "SELECT f.id, f.path FROM files f JOIN scope s ON s.folder=f.folder AND s.included=1 "
        "WHERE f.status='present' AND f.has_gps=1 AND f.lat IS NULL AND f.media='image'").fetchall()
    n = 0
    if job and rows:
        job.update(force=True, phase=M("events.phase_gps"), total=len(rows), done=0)
    for i, r in enumerate(rows, 1):
        try:
            lat, lon = gps_of(exiftool().read(str(abs_path(r["path"]))))
        except Exception:
            lat = lon = None
        if lat is not None:
            with tx(con):
                con.execute("UPDATE files SET lat=?, lon=? WHERE id=?", (lat, lon, r["id"]))
            n += 1
        if job:
            job.update(done=i)
            if i % 50 == 0:
                job.checkpoint()
    return n


# ---------------------------------------------------------------- helpers
def _rows(con) -> list[dict]:
    return [dict(r) for r in con.execute(SCOPED_SQL)]


def representatives(rows: list[dict]) -> dict[str, dict]:
    """One file per content: from an original folder first, then the shortest path."""
    best: dict[str, dict] = {}
    for f in rows:
        k = (f.get("role") != "original", len(f["path"]), f["path"])
        cur = best.get(f["sha256"])
        if cur is None or k < cur["_k"]:
            best[f["sha256"]] = Row({**f, "_k": k})
    return best


def _emb_map(con, shas) -> dict[str, np.ndarray]:
    out = {}
    shas = set(shas)
    for r in con.execute("SELECT sha, emb FROM ai_scan WHERE emb IS NOT NULL"):
        if r["sha"] in shas:
            v = np.frombuffer(r["emb"], np.float16).astype(np.float32)
            out[r["sha"]] = v / (np.linalg.norm(v) + 1e-9)
    return out


def _person_map(con) -> dict[str, set[int]]:
    """sha -> persons recognised on it."""
    out: dict[str, set[int]] = defaultdict(set)
    for r in con.execute("SELECT f.sha, p.person_id FROM faces f JOIN st.face_person p "
                         "ON p.face = f.sha || ':' || f.idx WHERE p.how != 'rejected' AND p.person_id IS NOT NULL"):
        out[r["sha"]].add(r["person_id"])
    return out


def _scene_text(con):
    """(scene keys per prompt, prompt embeddings) or None without the CLIP model."""
    from . import classify
    keys, prompts = [], []
    for k, ps in SCENES.items():
        for p in ps:
            keys.append(k)
            prompts.append(p)
    have = {r["prompt"]: np.frombuffer(r["emb"], np.float32) for r in con.execute("SELECT prompt, emb FROM ai_text")}
    missing = [p for p in prompts if p not in have]
    if missing:
        if not classify.models_present():
            return None
        embs = classify._Clip.get().text(missing)
        with tx(con):
            for p, e in zip(missing, embs):
                con.execute("INSERT OR REPLACE INTO ai_text(prompt, emb) VALUES(?, ?)", (p, e.tobytes()))
                have[p] = e
    return keys, np.stack([have[p] for p in prompts])


def scene_of(embs: list[np.ndarray], text) -> str | None:
    if not embs or text is None:
        return None
    keys, txt = text
    logits = 100.0 * np.stack(embs) @ txt.T
    logits -= logits.max(axis=1, keepdims=True)
    p = np.exp(logits)
    p /= p.sum(axis=1, keepdims=True)
    mean = p.mean(axis=0)
    score = Counter()
    for k, v in zip(keys, mean):
        score[k] += float(v)
    k, v = max(score.items(), key=lambda kv: kv[1])
    return k if k != "other" and v >= SCENE_MIN else None


def _overlap(a: set, b: set) -> float:
    return len(a & b) / max(1, min(len(a), len(b)))


def same_moment_copies(con, reps: dict[str, dict]) -> dict[str, str]:
    """Near-identical pictures with the same capture time (e.g. a reduced copy in a backup)
    count once: alias sha -> sha that stands for both (original folder, then more pixels)."""
    sha_of = {r["id"]: r["sha256"] for r in con.execute(
        "SELECT id, sha256 FROM files WHERE status='present' AND sha256 IS NOT NULL")}
    parent: dict[str, str] = {}

    def find(x: str) -> str:
        while parent.get(x, x) != x:
            x = parent[x]
        return x

    def rank(sha: str):
        f = reps[sha]
        return (f.get("role") != "original", -((f.get("width") or 0) * (f.get("height") or 0)), f["path"])

    for r in con.execute("SELECT a, b FROM sim_pairs WHERE pdist <= 10"):
        a, b = sha_of.get(r["a"]), sha_of.get(r["b"])
        if not a or not b or a == b or a not in reps or b not in reps:
            continue
        ta, tb = reps[a].get("taken_at"), reps[b].get("taken_at")
        if not ta or ta != tb:
            continue
        ra, rb = find(a), find(b)
        if ra != rb:
            keep, drop = (ra, rb) if rank(ra) <= rank(rb) else (rb, ra)
            parent[drop] = keep
    return {s: find(s) for s in parent}


def split(items: list[dict], gap_h: float, km: float) -> list[list[dict]]:
    """Runs of items (sorted by time) separated by a time gap or a GPS jump."""
    groups: list[list[dict]] = []
    last_t = None
    last_pos = None
    for it in items:
        pos = (it["lat"], it["lon"]) if it.get("lat") is not None else None
        new = last_t is None or (it["t"] - last_t).total_seconds() > gap_h * 3600
        if not new and pos and last_pos and geo.distance_km(pos, last_pos) > km:
            new = True
        if new:
            groups.append([])
            last_pos = None
        groups[-1].append(it)
        last_t = it["t"]
        if pos:
            last_pos = pos
    return groups


# ---------------------------------------------------------------- build
def build(con, job=None) -> dict:
    prefs = get_prefs(con)
    gap_h = float(prefs.get("events_gap_hours", 4))
    km = float(prefs.get("events_gps_km", 50))
    min_n = max(2, int(prefs.get("events_min_items", 3)))
    from . import analysis
    places_on = analysis.switches(prefs=prefs).get("places", True)   # place names only when switched on
    gps_read = backfill_gps(con, job)
    if job:
        job.update(force=True, phase=M("events.phase_build"), total=0, done=0)
    reps = representatives(_rows(con))
    aliases = same_moment_copies(con, reps)
    dated = []
    for sha, f in reps.items():
        t = _ts(f.get("taken_at"))
        if t and sha not in aliases:
            dated.append({"sha": sha, "t": t, "lat": f.get("lat"), "lon": f.get("lon"), "f": f})
    dated.sort(key=lambda x: (x["t"], x["f"]["path"]))
    groups = [g for g in split(dated, gap_h, km) if len(g) >= min_n]

    persons_of = _person_map(con)
    embs = _emb_map(con, reps)
    if prefs.get("events_content_split", True) and embs:
        groups = [p for g in groups for p in split_by_content(g, embs, min_n)]
    try:
        text = _scene_text(con)
    except Exception:            # model files present but unusable: events work without scenes
        text = None
    names = [dict(r) | {"set": set(json.loads(r["shas"]))} for r in con.execute("SELECT * FROM st.event_names")]

    events = []
    for g in groups:
        shas = [x["sha"] for x in g]
        pos = [(x["lat"], x["lon"]) for x in g if x["lat"] is not None]
        lat = lon = None
        place = country = None
        if pos:
            lat = float(np.mean([p[0] for p in pos]))
            lon = float(np.mean([p[1] for p in pos]))
            hit = geo.nearest(lat, lon) if places_on else None
            if hit:
                place, country = hit
        cnt = Counter(p for s in shas for p in persons_of.get(s, ()))
        persons = [[pid, n] for pid, n in cnt.most_common(5) if n >= 2]
        images = [x["f"] for x in g if (x["f"].get("media") or "image") == "image"
                  and x["f"].get("integrity") in (None, "ok")]
        cover = max(images, key=lambda f: (f.get("sharpness") or 0))["sha256"] if images else shas[len(shas) // 2]
        events.append({"start": g[0]["t"], "end": g[-1]["t"], "shas": shas, "lat": lat, "lon": lon,
                       "place": place, "country": country, "persons": persons, "cover": cover,
                       "scene": scene_of([embs[s] for s in shas if s in embs], text), "name_id": None})

    # titles of the user: best overlap of the member hashes, each title used once
    pairs = sorted(((len(set(e["shas"]) & n["set"]), _overlap(set(e["shas"]), n["set"]), i, n["id"])
                    for i, e in enumerate(events) for n in names), reverse=True)
    used_e, used_n = set(), set()
    for inter, ov, i, nid in pairs:
        if ov < 0.5 or i in used_e or nid in used_n:
            continue
        events[i]["name_id"] = nid
        used_e.add(i)
        used_n.add(nid)

    # decisions on undated pictures: find the event of their anchors
    member_of = {s: i for i, e in enumerate(events) for s in e["shas"]}
    for a, keep in aliases.items():            # copies count as members for the suggestions
        if keep in member_of:
            member_of[a] = member_of[keep]
    confirmed: dict[str, int] = {}
    rejected: set[tuple[str, int]] = set()
    for r in con.execute("SELECT sha, anchors, decision FROM st.event_assign ORDER BY at"):
        hits = Counter(member_of[a] for a in json.loads(r["anchors"]) if a in member_of)
        if not hits:
            continue
        i = hits.most_common(1)[0][0]
        if r["decision"] == "confirmed":
            confirmed[r["sha"]] = i
            rejected.discard((r["sha"], i))
        else:
            rejected.add((r["sha"], i))
            if confirmed.get(r["sha"]) == i:
                del confirmed[r["sha"]]
    extra: dict[int, list[str]] = defaultdict(list)
    for sha, i in confirmed.items():
        if sha in reps and (sha not in member_of or sha in aliases):
            extra[i].append(sha)

    suggestions = suggest(con, reps, events, member_of, set(confirmed), rejected, embs, persons_of)

    now = time.time()
    with tx(con):
        con.execute("DELETE FROM event_files")
        con.execute("DELETE FROM event_suggest")
        con.execute("DELETE FROM events")
        ids = []
        for i, e in enumerate(events):
            cur = con.execute(
                "INSERT INTO events(start_at, end_at, n, cover, lat, lon, place, country, scene, persons, name_id, built_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                (e["start"].isoformat(), e["end"].isoformat(), len(e["shas"]) + len(extra[i]), e["cover"],
                 e["lat"], e["lon"], e["place"], e["country"], e["scene"], json.dumps(e["persons"]),
                 e["name_id"], now))
            eid = cur.lastrowid
            ids.append(eid)
            con.executemany("INSERT OR IGNORE INTO event_files(event_id, sha, how) VALUES(?,?,'date')",
                            [(eid, s) for s in e["shas"]])
            con.executemany("INSERT OR IGNORE INTO event_files(event_id, sha, how) VALUES(?,?,'confirmed')",
                            [(eid, s) for s in extra[i]])
            if e["name_id"]:
                con.execute("UPDATE st.event_names SET shas=? WHERE id=?",
                            (json.dumps(e["shas"] + extra[i]), e["name_id"]))
        for sha, lst in suggestions.items():
            for i, conf, why in lst:
                con.execute("INSERT OR REPLACE INTO event_suggest(sha, event_id, conf, why) VALUES(?,?,?,?)",
                            (sha, ids[i], round(conf, 3), json.dumps(why)))
    loose = len(dated) - sum(len(g) for g in groups)
    msg = M("events.built", n=len(events), loose=loose, s=len(suggestions))
    if job:
        job.update(force=True, phase=M("worker.phase_done"), message=msg)
    return {"events": len(events), "loose": loose, "suggestions": len(suggestions), "gps_read": gps_read}


def suggest(con, reps, events, member_of, confirmed, rejected, embs, persons_of) -> dict:
    """sha of an undated picture -> [(event index, confidence, reasons)], best first."""
    if not events:
        return {}
    days = []
    for e in events:
        days.append((e["start"].date(), e["end"].date()))
    ids_of_sha: dict[str, list[int]] = defaultdict(list)
    sha_of_id: dict[int, str] = {}
    for f in con.execute("SELECT id, sha256 FROM files WHERE status='present' AND sha256 IS NOT NULL"):
        sha_of_id[f["id"]] = f["sha256"]
        ids_of_sha[f["sha256"]].append(f["id"])
    member_emb = {i: np.stack([embs[s] for s in e["shas"] if s in embs]) for i, e in enumerate(events)
                  if any(s in embs for s in e["shas"])}
    event_persons = {i: {p for p, _n in e["persons"]} for i, e in enumerate(events)}
    out = {}
    for sha, f in reps.items():
        if f.get("taken_at") or sha in member_of or sha in confirmed:
            continue
        signals: dict[int, list[tuple[float, list]]] = defaultdict(list)
        when, has_time = name_date(f["name"])
        hit: list[int] = []
        if when:
            hit = [i for i, (a, b) in enumerate(days) if a <= when.date() <= b]
            for i in hit:
                e = events[i]
                inside = has_time and e["start"] - dt.timedelta(hours=1) <= when <= e["end"] + dt.timedelta(hours=1)
                c = 0.8 if inside else (0.6 if len(hit) == 1 else 0.45)
                signals[i].append((c, ["events.why_name_date", {"d": when.date().isoformat()}]))
        # a visually near-identical copy is a member (reduced / re-compressed copy)
        ids = ids_of_sha.get(sha, [])
        if ids:
            q = ",".join("?" * len(ids))
            for r in con.execute(f"SELECT a, b, pdist FROM sim_pairs WHERE (a IN ({q}) OR b IN ({q})) AND pdist <= 10",
                                 (*ids, *ids)):
                other = sha_of_id.get(r["b"] if r["a"] in ids else r["a"])
                i = member_of.get(other)
                if i is not None and not any(w[0] == "events.why_copy" for _c, w in signals[i]):
                    signals[i].append((0.9, ["events.why_copy", {}]))
        if sha in embs:
            v = embs[sha]
            for i, m in member_emb.items():
                best = float((m @ v).max())
                if best >= 0.92:
                    signals[i].append((0.55, ["events.why_similar", {}]))
                elif best >= 0.88 and signals.get(i):
                    signals[i].append((0.3, ["events.why_similar", {}]))
        mine = persons_of.get(sha, set())
        if mine:
            for i, ps in event_persons.items():
                if mine & ps:
                    signals[i].append((0.3, ["events.why_persons", {"n": len(mine & ps)}]))
        res = []
        for i, sig in signals.items():
            if (sha, i) in rejected:
                continue
            # a date in the file name that points to another day contradicts a mere look-alike
            # (CLIP similarity / persons); only a near-identical copy still counts then
            if when and i not in hit and not any(w[0] == "events.why_copy" for _c, w in sig):
                continue
            p = 1.0
            for c, _w in sig:
                p *= 1 - c
            conf = 1 - p
            if conf >= 0.35:
                res.append((i, conf, [w for _c, w in sig]))
        if res:
            res.sort(key=lambda x: -x[1])
            out[sha] = res[:3]
    return out


# ---------------------------------------------------------------- reading
def scene_label(key: str | None) -> str | None:
    from .i18n import tr
    return tr(f"events.scene.{key}") if key else None


def label(e: dict) -> str:
    """Place and scene ("Lisbon · Beach"), without the date; "" if neither is known."""
    return " · ".join(x for x in (e.get("place"), scene_label(e.get("scene"))) if x)


def titles(con) -> dict[int, str]:
    return {r["id"]: r["title"] for r in con.execute("SELECT id, title FROM st.event_names")}


def public(e: dict, user_titles: dict[int, str]) -> dict:
    lab = label(e)
    user = user_titles.get(e.get("name_id"))
    auto = " · ".join(x for x in (e["start_at"][:10], lab) if x)
    return {"id": e["id"], "start": e["start_at"], "end": e["end_at"], "n": e["n"], "cover": e["cover"],
            "place": e["place"], "country": e["country"], "scene": e["scene"],
            "scene_label": scene_label(e["scene"]), "lat": e["lat"], "lon": e["lon"],
            "label": lab, "auto_title": auto, "user_title": user, "title": user or auto,
            "folder_name": user or lab}


def rename(con, event_id: int, title: str) -> None:
    title = (title or "").strip()[:120]
    e = con.execute("SELECT * FROM events WHERE id=?", (event_id,)).fetchone()
    if not e:
        raise KeyError(event_id)
    shas = [r[0] for r in con.execute("SELECT sha FROM event_files WHERE event_id=?", (event_id,))]
    with tx(con):
        if e["name_id"]:
            if title:
                con.execute("UPDATE st.event_names SET title=?, shas=?, at=? WHERE id=?",
                            (title, json.dumps(shas), time.time(), e["name_id"]))
            else:
                con.execute("DELETE FROM st.event_names WHERE id=?", (e["name_id"],))
                con.execute("UPDATE events SET name_id=NULL WHERE id=?", (event_id,))
        elif title:
            cur = con.execute("INSERT INTO st.event_names(title, shas, at) VALUES(?,?,?)",
                              (title, json.dumps(shas), time.time()))
            con.execute("UPDATE events SET name_id=? WHERE id=?", (cur.lastrowid, event_id))


def decide(con, event_id: int, sha: str, decision: str) -> None:
    """Confirm or reject a suggested addition. Confirmed pictures become members right away."""
    if decision not in ("confirmed", "rejected"):
        raise ValueError(decision)
    anchors = [r[0] for r in con.execute(
        "SELECT sha FROM event_files WHERE event_id=? AND how='date' ORDER BY sha LIMIT 8", (event_id,))]
    if not anchors:
        raise KeyError(event_id)
    with tx(con):
        con.execute("DELETE FROM st.event_assign WHERE sha=? AND anchors=?", (sha, json.dumps(anchors)))
        con.execute("INSERT INTO st.event_assign(sha, anchors, decision, at) VALUES(?,?,?,?)",
                    (sha, json.dumps(anchors), decision, time.time()))
        if decision == "confirmed":
            con.execute("DELETE FROM event_suggest WHERE sha=?", (sha,))
            con.execute("DELETE FROM event_files WHERE sha=? AND how='confirmed'", (sha,))
            con.execute("INSERT OR IGNORE INTO event_files(event_id, sha, how) VALUES(?,?,'confirmed')",
                        (event_id, sha))
        else:
            con.execute("DELETE FROM event_suggest WHERE sha=? AND event_id=?", (sha, event_id))
            con.execute("DELETE FROM event_files WHERE sha=? AND event_id=? AND how='confirmed'", (sha, event_id))
        con.execute("UPDATE events SET n=(SELECT COUNT(*) FROM event_files WHERE event_id=events.id)")


# ---------------------------------------------------------------- album name suggestion
def name_suggestion(e: dict, tag_rows: list[tuple[str, str, str]]) -> str:
    """"Lissabon – Strand, Mai 2023": place, the most frequent tags of the event, month and year.
    tag_rows: (key, German, English) of the event's pictures, most frequent first."""
    from .i18n import current, tr
    lang = current()
    words = []
    for _k, de, en in tag_rows:
        w = re.sub(r"\s*\(.*\)$", "", de if lang == "de" else en).strip()
        if w and w not in words:
            words.append(w[:1].upper() + w[1:])
        if len(words) == 2:
            break
    if not words and e.get("scene"):
        lab = scene_label(e.get("scene"))
        if lab:
            words.append(lab)
    when = ""
    t = _ts(e.get("start_at"))
    if t:
        when = f"{tr(f'events.month.{t.month}')} {t.year}"
    head = e.get("place") or ""
    tail = ", ".join(x for x in (", ".join(words), when) if x)
    if head and tail:
        return f"{head} – {tail}"
    return head or tail


def split_by_content(g: list[dict], embs: dict, min_n: int, sim: float = CONTENT_SIM, gap_min: float = CONTENT_GAP_MIN) -> list[list[dict]]:
    """Split one time/place group where the picture content changes for good (CLIP vectors):
    the next pictures all differ from the running mean of the current part, and some time passed.
    Parts smaller than min_n stay with their neighbour."""
    if len(g) < 2 * min_n:
        return [g]
    parts: list[list[dict]] = [[g[0]]]
    mean = embs.get(g[0]["sha"])
    for i in range(1, len(g)):
        it = g[i]
        v = embs.get(it["sha"])
        cur = parts[-1]
        if v is not None and mean is not None and len(cur) >= min_n:
            gap = (it["t"] - cur[-1]["t"]).total_seconds() / 60
            ahead = [embs.get(x["sha"]) for x in g[i:i + 3]]
            ahead = [a for a in ahead if a is not None]
            m = mean / (np.linalg.norm(mean) + 1e-9)
            if gap >= gap_min and len(ahead) >= 2 and all(float(a @ m) < sim for a in ahead) and len(g) - i >= min_n:
                parts.append([it])
                mean = v.copy()
                continue
        cur.append(it)
        if v is not None:
            mean = v.copy() if mean is None else mean + v
    return parts
