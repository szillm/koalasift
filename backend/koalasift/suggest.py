# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Module C, part 2: suggestions for worthless images.

Combines the CLIP category scores (classify.py) with simple signals from the index:
file names (Screenshot, FB_IMG, WhatsApp), missing camera EXIF, sharpness, brightness,
resolution and JPEG quality, and with the person marks of module D:

* an image with a person marked "keep" is never suggested
* faces of other (not "unimportant") persons lower the score of meme/greeting/document
* only "unimportant" persons raise it slightly

A separate cluster "WhatsApp" collects images that came via WhatsApp (file name, WhatsApp
folder, or no camera EXIF together with a typical WhatsApp resolution), grouped into
forwarded memes/quote pictures, screenshots, photos without faces and photos with people.
The same protection applies there.

Nothing is removed automatically: the list is a suggestion, the user decides.
"""
from __future__ import annotations

import re

import numpy as np

import logging

from . import classify, failed, learn
from .catalog import get_catalog, has_camera, public, severity_of
from .db import get_con, get_prefs
from .i18n import tr

log = logging.getLogger("koalasift.suggest")

CATS = ("meme", "screenshot", "greeting", "document", "poor", "failed")
_WA = re.compile(r"^(img|vid)-\d{8}-wa\d+", re.I)
_WA_NAME = re.compile(r"^(img|vid)-\d{8}-wa\d+|^whatsapp (image|video) \d{4}-\d{2}-\d{2}", re.I)
WA_SIZES = (1280, 1600, 2560, 4096)      # long edge after WhatsApp's recompression (standard / HD)
WA_SUBS = ("meme", "screenshot", "photo_nofaces", "photo_people")


def whatsapp_evidence(f: dict) -> list[str]:
    """Reasons why a file probably came via WhatsApp (empty list: no evidence)."""
    why = []
    if _WA_NAME.search(f["name"]):
        why.append(tr("suggest.wa_file_name"))
    if "whatsapp" in f["folder"].lower():
        why.append(tr("suggest.wa_folder"))
    long_edge = max(f.get("width") or 0, f.get("height") or 0)
    typical = long_edge in WA_SIZES and f.get("format") == "JPEG" and not has_camera(f)
    if typical:
        why.append(tr("suggest.wa_no_camera_size", px=str(long_edge)))   # str: no thousands separator
    elif why and not has_camera(f):
        why.append(tr("suggest.no_camera_data"))
    return why
_SHOT = re.compile(r"screenshot|bildschirmfoto|screen[ _-]?shot|scrnshot", re.I)
SHORT_VIDEO = 3.0         # seconds


def video_hints(f: dict) -> dict:
    """Signals for a video: very short, screen recording, came via WhatsApp."""
    from .video import WA_VIDEO, is_screen_recording
    d = f.get("duration")
    return {"short": bool(d is not None and d < SHORT_VIDEO),
            "screen": is_screen_recording(f["name"], f.get("width"), f.get("height"), has_camera(f)),
            "whatsapp": bool(WA_VIDEO.match(f["name"]) or _WA_NAME.search(f["name"]))}


def _persons_by_sha(con) -> dict[str, list[str]]:
    """sha -> marks of the persons in the image ('' for faces without person)."""
    out: dict[str, list[str]] = {}
    for r in con.execute("SELECT f.sha, ps.mark FROM faces f LEFT JOIN st.face_person p "
                         "ON p.face = f.sha || ':' || f.idx AND p.how != 'rejected' "
                         "LEFT JOIN st.persons ps ON ps.id = p.person_id"):
        out.setdefault(r[0], []).append(r[1] or "")
    return out


def _ai(con, shas: set[str]):
    rows = {r["sha"]: r for r in con.execute("SELECT sha, emb, luma, dark, bright FROM ai_scan "
                                             "WHERE ver=? AND emb IS NOT NULL", (classify.AI_VER,))
            if r["sha"] in shas}
    probs: dict[str, dict[str, float]] = {}
    if rows:
        try:
            cats, _prompts, txt = classify.text_embeddings(con)
        except Exception:
            txt = None
        if txt is not None:
            keys = list(rows)
            E = np.stack([np.frombuffer(rows[k]["emb"], np.float16).astype(np.float32) for k in keys])
            E /= np.linalg.norm(E, axis=1, keepdims=True) + 1e-9
            P = classify.category_probs(E, cats, txt)
            for n, k in enumerate(keys):
                probs[k] = {c: float(P[c][n]) for c in P}
    return rows, probs


def compute(folder: str | None = None, shas_filter: set[str] | None = None,
            include_all: bool = False) -> dict:
    """Suggestions per category and the WhatsApp cluster. include_all=True ignores the
    protections (kept, basket, important persons): used to ask "which category would this
    image be in", e.g. for filtering reviewed images or resetting the review by category."""
    con = get_con()
    cat = get_catalog()
    prefs = get_prefs(con)
    min_score = float(prefs.get("suggest_min_score", 0.6))
    fth = failed.thresholds(prefs)
    keep_flags = {r[0] for r in con.execute("SELECT path FROM st.file_flags WHERE flag='keep'")}
    keep_flags |= {r[0] for r in con.execute("SELECT path FROM st.review_bin WHERE bin='keep'")}
    # already in the "remove" bin of the shared basket: not listed twice
    in_basket = {r[0] for r in con.execute("SELECT path FROM st.review_bin WHERE bin='remove'")}
    face_scanned = {r[0] for r in con.execute("SELECT sha FROM face_scan WHERE error IS NULL")}
    wa_items, wa_counts = [], {k: 0 for k in WA_SUBS}
    files = [f for f in cat.files.values()
             if (not folder or f["folder"] == folder or f["folder"].startswith(folder + "/"))
             and (shas_filter is None or f["sha256"] in shas_filter)]
    persons = _persons_by_sha(con)
    ai_rows, probs = _ai(con, {f["sha256"] for f in files})
    try:                                       # learned models (only categories with enough examples)
        learned = learn.probabilities(con, list(ai_rows))
    except Exception:
        log.exception("learned models not applied")
        learned = {}
    said_no = {(r[0], r[1]) for r in con.execute("SELECT sha, category FROM st.learn_examples WHERE label=0")}
    items, counts = [], {c: 0 for c in CATS}
    counts["protected"] = 0
    counts["in_basket"] = 0
    counts["failed_certain"] = counts["failed_suspect"] = 0
    for f in files:
        if severity_of(f) == "certain" or (f["path"] in keep_flags and not include_all):
            continue
        if f["path"] in in_basket and not include_all:
            counts["in_basket"] += 1
            continue
        marks = persons.get(f["sha256"], [])
        if "keep" in marks and not include_all:
            counts["protected"] += 1
            continue
        s = {c: 0.0 for c in CATS}
        why: dict[str, list[str]] = {c: [] for c in CATS}
        p = probs.get(f["sha256"])
        if p:
            # CLIP often splits a quote picture between meme, screenshot and document; what
            # matters is that it is not a normal photo. That share goes to the strongest category.
            junk = 1.0 - p["photo"]
            top = max(("meme", "screenshot", "greeting", "document"), key=lambda c: p[c])
            for c in ("meme", "screenshot", "greeting", "document"):
                s[c] = junk if c == top else p[c]
            why[top].append(tr("suggest.ai_not_photo", pct=int(f"{junk * 100:.0f}")))
        name = f["name"]
        cam = has_camera(f)
        if f.get("media") == "video":
            vh = video_hints(f)
            if vh["screen"]:
                s["screenshot"] = max(s["screenshot"], 0.9) + 0.01
                why["screenshot"].insert(0, tr("suggest.video_screen_recording"))
            if vh["short"]:
                s["poor"] = max(s["poor"], 0.75)
                why["poor"].insert(0, tr("suggest.video_very_short", s=f"{f['duration']:.1f}"))
            if vh["whatsapp"]:
                for c in ("meme", "greeting", "screenshot"):
                    s[c] += 0.05
                    why[c].append(tr("suggest.video_whatsapp"))
        if _SHOT.search(name):
            s["screenshot"] = max(s["screenshot"], s["document"], s["meme"], 0.9) + 0.01
            why["screenshot"].insert(0, tr("suggest.name_screenshot"))
        elif not cam and f.get("format") == "PNG" and f.get("width") and f.get("height") \
                and max(f["width"], f["height"]) / max(1, min(f["width"], f["height"])) >= 1.7:
            s["screenshot"] = max(s["screenshot"], 0.45 + s["screenshot"])
            why["screenshot"].append(tr("suggest.png_screen_format"))
        if name.upper().startswith("FB_IMG"):
            for c in ("meme", "greeting"):
                s[c] += 0.15
            why["meme"].append(tr("suggest.saved_from_facebook"))
        if _WA.match(name) and not marks:
            for c in ("meme", "greeting", "screenshot"):
                s[c] += 0.05
                why[c].append(tr("suggest.wa_image"))
        if not cam:
            for c in ("meme", "greeting", "screenshot"):
                s[c] += 0.05
        else:
            for c in ("meme", "greeting", "screenshot"):
                s[c] -= 0.15           # camera photos are rarely memes or screenshots
        # persons
        real = [m for m in marks if m != "unimportant"]
        if marks and not real:
            for c in CATS:
                s[c] += 0.1
                why[c].append(tr("suggest.only_unimportant_persons"))
        elif real:
            # recognisable faces are the strongest hint for a real photo
            for c in ("meme", "greeting", "screenshot"):
                s[c] -= 0.3
            s["document"] -= 0.15
        # poor quality (camera photos only; graphics are judged above)
        if cam:
            q = []
            sh = f.get("sharpness")
            ai = ai_rows.get(f["sha256"])
            if sh is not None and sh < 15:
                q.append((0.75, tr("suggest.very_blurry")))
            elif sh is not None and sh < 30:
                q.append((0.55, tr("suggest.blurry")))
            if ai is not None and (ai["dark"] or 0) > 0.6:
                q.append((0.65, tr("suggest.very_dark")))
            if ai is not None and (ai["bright"] or 0) > 0.5:
                q.append((0.6, tr("suggest.overexposed")))
            if f.get("width") and f.get("height") and f["width"] * f["height"] < 300_000:
                q.append((0.5, tr("suggest.very_low_resolution")))
            if f.get("jpeg_quality") and f["jpeg_quality"] < 35:
                q.append((0.45, tr("suggest.strong_jpeg_compression")))
            if q:
                q.sort(reverse=True)
                s["poor"] = max(s["poor"], min(0.98, q[0][0] + 0.1 * (len(q) - 1)))
                why["poor"] = why["poor"] + [w for _, w in q]
                if real:
                    s["poor"] -= 0.1
        # failed shots (camera photos): own category with two levels, ahead of "poor"
        fj = failed.judge(f, fth) if cam else None
        level = None
        if fj:
            level, fw = fj
            s["failed"] = 0.95 if level == "certain" else max(min_score, 0.7)
            why["failed"] = fw
            if s["poor"] <= s["failed"] + 0.1:
                s["poor"] = 0.0
        lp = learned.get(f["sha256"])
        if lp:
            for c in CATS:
                lc = learn.learn_cat(c)
                # a "certain" failed shot only gives way to a clear learned "no" (p < 0.15)
                if lc in lp and not (c == "failed" and level == "certain" and lp[lc] >= 0.15):
                    s[c] = learn.mix(s[c], lp[lc])
                    if c != "greeting" and c != "poor":
                        why[c].insert(0, tr("learn.why", pct=int(round(lp[lc] * 100))))
        best = max(CATS, key=lambda c: s[c])
        score = round(min(1.0, max(0.0, s[best])), 3)
        wa = whatsapp_evidence(f)
        if wa:
            # sub group: graphics by the CLIP share (or file name), photos by faces
            junk = 1.0 - p["photo"] if p else 0.0
            w_, h_ = f.get("width") or 1, f.get("height") or 1
            aspect = max(w_, h_) / max(1, min(w_, h_))
            # CLIP hardly separates quote pictures from screenshots; screen captures are long
            # (phone portrait or desktop), quote pictures mostly square-ish
            if _SHOT.search(name) or (p and junk >= 0.5 and aspect >= 1.5 and max(
                    ("meme", "screenshot", "greeting", "document"), key=lambda c: p[c]) == "screenshot"):
                sub, sw = "screenshot", [tr("suggest.screenshot")]
            elif p and junk >= 0.5:
                sub, sw = "meme", [tr("suggest.ai_text_image", pct=int(f"{junk * 100:.0f}"))]
            elif marks:
                sub, sw = "photo_people", [tr("suggest.faces_detected", n=len(marks))]
            else:
                sub = "photo_nofaces"
                sw = [tr("suggest.no_faces_detected") if f["sha256"] in face_scanned else tr("suggest.faces_not_searched")]
                if not p:
                    sw.append(tr("suggest.not_classified_yet"))
            wa_counts[sub] += 1
            wa_items.append({**public(f), "sub": sub, "score": round(junk, 3), "category": "whatsapp",
                             "reasons": sw + wa, "wa_reasons": wa, "persons": len(marks),
                             "likely": not (_WA_NAME.search(name) or "whatsapp" in f["folder"].lower())})
        if score < min_score and best != "failed":
            continue
        if (f["sha256"], learn.learn_cat(best)) in said_no and not include_all:
            continue                           # the user said "not this category" for this picture
        counts[best] += 1
        item = {**public(f), "category": best, "score": score,
                "reasons": why[best] or [tr("suggest.ai_classification")], "persons": len(marks)}
        if best == "failed":
            item["level"] = level
            counts["failed_" + level] += 1
        items.append(item)
    items.sort(key=lambda x: (-x["score"], x["path"]))
    order = {k: n for n, k in enumerate(WA_SUBS)}
    wa_items.sort(key=lambda x: (order[x["sub"]], -x["score"], x.get("taken_at") or "", x["path"]))
    counts["whatsapp"] = len(wa_items)
    return {"items": items, "counts": counts, "min_score": min_score,
            "whatsapp": wa_items, "wa_counts": wa_counts,
            "classified": len(ai_rows), "in_scope": len(files)}
