# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Sensitive pictures (suggestion category): ID cards and passports, bank and credit cards,
letters/invoices/documents, prescriptions, screenshots with passwords or codes.

Detection, two signals:
  * CLIP zero-shot on the stored image embeddings (classify.py): the sensitive prompts against
    prompts for ordinary photos; gives the category and a probability.
  * Text recognition (Tesseract, in the image, no download) for pictures the CLIP step finds
    at least a little suspicious: only the NUMBER of hits per category is kept (keywords, valid
    IBAN check digits, card numbers with a valid Luhn digit, passport machine lines). The
    recognised text is never stored, logged or shown.
Level "certain": a checked number (IBAN, card, passport line), or several keyword hits of the
category, or a strong CLIP result plus a keyword hit. "suspect": a clear CLIP result or one hit.

Decisions (state.db sensitive, by content): "sensitive" (marked; excluded from album export and
library by default) or "not" (never suggested again). "Move to a protected folder" moves the
file within its source into the chosen folder (only in "Clean up" sources, journal and undo,
the dry run applies); in "Keep & Curate" sources the picture is only marked.
"""
from __future__ import annotations

import json
import logging
import os
import posixpath
import re
import shutil
import subprocess
import tempfile
import time

import numpy as np

from .db import get_con, get_prefs, tx
from .i18n import M

log = logging.getLogger("koalasift.sensitive")
OCR_VER = 1
CATS = ("id_card", "bank_card", "document", "prescription", "secret")
PROMPTS = {
    "id_card": ["a photo of an identity card", "a photo of a passport page", "a photo of a driver's license",
                "an ID card with a portrait photo and personal data"],
    "bank_card": ["a photo of a credit card", "a photo of a bank card", "a debit card with card number"],
    "document": ["a photo of a letter", "a photo of an invoice", "a scanned document with text",
                 "a photo of a bank statement", "a photo of a contract", "a photo of an official letter"],
    "prescription": ["a photo of a medical prescription", "a photo of a doctor's note", "a photo of a medicine package label"],
    "secret": ["a screenshot showing a password", "a screenshot with a verification code", "a screenshot of a login screen",
               "a list of backup codes", "a screenshot of two-factor authentication codes"],
}
COUNTER = ["a photo of a landscape", "a photo of people", "a photo of a person", "a photo of an animal", "a photo of food",
           "a photo of a building", "a photo of a street", "a photo of a room", "a photo of the sky", "a photo of a beach",
           "a photo of children playing", "a photo of a car", "a meme", "a drawing", "a photo of flowers"]
KEYWORDS = {
    "id_card": r"personalausweis|identity\s*card|carte\s*d.identit|reisepass|passport|passeport|f[üu]hrerschein|driving\s*licen|"
               r"aufenthaltstitel|staatsangeh[öo]rigkeit|nationality|geburtsdatum|date\s*of\s*birth",
    "bank_card": r"visa|mastercard|maestro|girocard|american\s*express|valid\s*thru|g[üu]ltig\s*bis|debit|kreditkarte|credit\s*card|cvc|cvv",
    "document": r"rechnung|invoice|betrag|mwst|ust-?id|umsatzsteuer|kundennummer|rechnungsnummer|steuer-?id|vertrag|"
                r"sehr\s*geehrte|kontoauszug|iban|bic|versicherungsnummer|aktenzeichen|bescheid",
    "prescription": r"rezept|verordnung|prescription|apotheke|pharmacy|krankenkasse|versicherten|\bpzn\b|dosierung|"
                    r"arztpraxis|diagnose|\bmg\b",
    "secret": r"passwort|password|kennwort|\bpin\b|\btan\b|recovery|wiederherstell|backup\s*codes?|2fa|two.factor|"
              r"best[äa]tigungscode|verification\s*code|sicherheitscode|seed\s*phrase|geheim|secret",
}
_KW = {c: re.compile(p, re.I) for c, p in KEYWORDS.items()}
_txt_cache: dict = {"key": None, "cats": None, "emb": None}


# ---------------------------------------------------------------- checks on recognised text (in memory only)
def _luhn(digits: str) -> bool:
    s, alt = 0, False
    for ch in reversed(digits):
        d = int(ch)
        if alt:
            d *= 2
            if d > 9:
                d -= 9
        s += d
        alt = not alt
    return s % 10 == 0


def _iban_ok(s: str) -> bool:
    s = re.sub(r"\s", "", s).upper()
    if not re.fullmatch(r"[A-Z]{2}\d{2}[A-Z0-9]{11,30}", s):
        return False
    r = s[4:] + s[:4]
    n = "".join(str(int(c, 36)) for c in r)
    return int(n) % 97 == 1


def analyse_text(text: str) -> dict:
    """Numbers only: keyword hits per category plus checked numbers. The text is dropped."""
    hits = {c: len(set(m.group(0).lower() for m in _KW[c].finditer(text))) for c in CATS}
    strong = {}
    for m in re.finditer(r"\b[A-Z]{2}\d{2}(?:[ ]?[A-Z0-9]{4}){2,7}(?:[ ]?[A-Z0-9]{1,4})?\b", text.upper()):
        if _iban_ok(m.group(0)):
            strong["document"] = strong.get("document", 0) + 1
            break
    for m in re.finditer(r"\b(?:\d[ -]?){13,19}\b", text):
        d = re.sub(r"\D", "", m.group(0))
        if 13 <= len(d) <= 19 and _luhn(d) and d[0] in "3456":
            strong["bank_card"] = strong.get("bank_card", 0) + 1
            break
    if re.search(r"[A-Z0-9<]{20,}<<[A-Z0-9<]{5,}", text.upper().replace(" ", "")):
        strong["id_card"] = strong.get("id_card", 0) + 1
    if re.search(r"(code|pin|tan)\D{0,20}\b\d{4,8}\b", text, re.I):
        hits["secret"] += 1
    return {"hits": hits, "strong": strong}


# ---------------------------------------------------------------- CLIP
def _text_embs(con):
    from .classify import _Clip
    prompts, cats = [], []
    for c in CATS:
        for p in PROMPTS[c]:
            prompts.append(p)
            cats.append(c)
    for p in COUNTER:
        prompts.append(p)
        cats.append("_photo")
    key = tuple(prompts)
    if _txt_cache["key"] == key:
        return _txt_cache["cats"], _txt_cache["emb"]
    have = {r["prompt"]: np.frombuffer(r["emb"], np.float32) for r in con.execute("SELECT prompt, emb FROM ai_text")}
    missing = [p for p in prompts if p not in have]
    if missing:
        embs = _Clip.get().text(missing)
        with tx(con):
            for p, e in zip(missing, embs):
                con.execute("INSERT OR REPLACE INTO ai_text(prompt, emb) VALUES(?, ?)", (p, e.tobytes()))
                have[p] = e
    emb = np.stack([have[p] for p in prompts])
    _txt_cache.update(key=key, cats=cats, emb=emb)
    return cats, emb


def clip_probs(con, shas: list[str] | None = None) -> dict[str, tuple[str, float, float]]:
    """sha -> (best category, its probability, sum over all sensitive categories)."""
    from . import classify
    if not classify.models_present():
        return {}
    rows = con.execute("SELECT sha, emb FROM ai_scan WHERE emb IS NOT NULL").fetchall()
    if shas is not None:
        want = set(shas)
        rows = [r for r in rows if r["sha"] in want]
    if not rows:
        return {}
    cats, txt = _text_embs(con)
    m = np.stack([np.frombuffer(r["emb"], np.float16).astype(np.float32) for r in rows])
    logits = 100.0 * m @ txt.T
    logits -= logits.max(axis=1, keepdims=True)
    p = np.exp(logits)
    p /= p.sum(axis=1, keepdims=True)
    per = {c: p[:, [i for i, x in enumerate(cats) if x == c]].sum(axis=1) for c in CATS}
    out = {}
    for k, r in enumerate(rows):
        best = max(CATS, key=lambda c: per[c][k])
        out[r["sha"]] = (best, float(per[best][k]), float(sum(per[c][k] for c in CATS)))
    return out


# ---------------------------------------------------------------- OCR (worker)
def tesseract_present() -> bool:
    return shutil.which("tesseract") is not None


def _ocr_file(path) -> str:
    from PIL import Image, ImageOps
    with Image.open(path) as im:
        im = ImageOps.exif_transpose(im).convert("L")
        w, h = im.size
        s = min(1.0, 2000 / max(w, h))
        if s < 1:
            im = im.resize((max(1, int(w * s)), max(1, int(h * s))))
        fd, tmp = tempfile.mkstemp(suffix=".png")
        os.close(fd)
        try:
            im.save(tmp)
            langs = "deu+eng" if _has_lang("deu") else "eng"
            r = subprocess.run(["tesseract", tmp, "stdout", "-l", langs, "--psm", "3"], capture_output=True, timeout=60)
            return r.stdout.decode("utf-8", "replace")
        finally:
            os.unlink(tmp)


_langs: dict = {}


def _has_lang(code: str) -> bool:
    if "list" not in _langs:
        try:
            r = subprocess.run(["tesseract", "--list-langs"], capture_output=True, timeout=20)
            _langs["list"] = r.stdout.decode().split()
        except (OSError, subprocess.SubprocessError):
            _langs["list"] = []
    return code in _langs["list"]


def ocr_todo(con, prefs: dict | None = None, flt=None) -> list[tuple[str, str]]:
    """(sha, path) of pictures CLIP finds suspicious enough and without a current OCR result."""
    prefs = prefs or get_prefs(con)
    floor = float(prefs.get("sensitive_ocr_min", 0.25))
    probs = clip_probs(con)
    done = {r[0] for r in con.execute("SELECT sha FROM sensitive_scan WHERE ver=?", (OCR_VER,))}
    want = {sha for sha, (_, _, tot) in probs.items() if tot >= floor and sha not in done}
    out, seen = [], set()
    for r in con.execute("SELECT f.sha256, f.path FROM files f JOIN scope s ON s.folder=f.folder AND s.included=1 "
                         "WHERE f.status='present' AND f.media='image' AND f.sha256 IS NOT NULL ORDER BY f.path"):
        if r[0] in want and r[0] not in seen and (flt is None or flt(r[1])):
            seen.add(r[0])
            out.append((r[0], r[1]))
    return out


def run_ocr(con, job=None, flt=None) -> int:
    """Text check of the candidates (worker, after the CLIP step). Only hit counts are stored."""
    from .paths import abs_path
    if not tesseract_present():
        return 0
    todo = ocr_todo(con, flt=flt)
    if job:
        job.update(force=True, phase=M("worker.phase_sensitive"), total=len(todo), done=0, errors=0)
    done = errors = 0
    for sha, path in todo:
        err = None
        res = None
        try:
            res = analyse_text(_ocr_file(abs_path(path)))
        except Exception as e:                       # noqa: BLE001 - never the text, only the kind of error
            err = type(e).__name__
            errors += 1
        with tx(con):
            con.execute("INSERT OR REPLACE INTO sensitive_scan(sha, ver, at, hits, error) VALUES(?,?,?,?,?)",
                        (sha, OCR_VER, time.time(), json.dumps(res) if res else None, err))
        done += 1
        if job:
            job.update(done=done, errors=errors)
            job.checkpoint()
    return done


# ---------------------------------------------------------------- results
def thresholds(prefs: dict) -> dict:
    return {"clip_suspect": float(prefs.get("sensitive_clip_suspect", 0.45)),
            "clip_certain": float(prefs.get("sensitive_clip_certain", 0.7))}


def judge(clip: tuple[str, float, float] | None, ocr: dict | None, th: dict) -> tuple[str, str] | None:
    """(category, level) or None."""
    cat, p = (clip[0], clip[1]) if clip else (None, 0.0)
    hits = (ocr or {}).get("hits") or {}
    strong = (ocr or {}).get("strong") or {}
    if strong:
        c = max(strong, key=strong.get)
        return c, "certain"
    best_hit = max(hits, key=hits.get) if hits else None
    n = hits.get(best_hit, 0) if best_hit else 0
    if n >= 2 and (best_hit == cat or p < th["clip_suspect"] or not cat):
        return best_hit, "certain"
    if cat and p >= th["clip_certain"] and hits.get(cat, 0) >= 1:
        return cat, "certain"
    if cat and p >= th["clip_suspect"]:
        return cat, "suspect"
    if n >= 1 and clip and clip[2] >= 0.25:
        return best_hit, "suspect"
    return None


def decisions(con) -> dict[str, dict]:
    return {r["sha"]: dict(r) for r in con.execute("SELECT * FROM st.sensitive")}


def excluded_shas(con) -> set[str]:
    """Marked as sensitive and therefore left out of album export and library (unless allowed)."""
    if get_prefs(con).get("sensitive_export"):
        return set()
    return {r[0] for r in con.execute("SELECT sha FROM st.sensitive WHERE state='sensitive'")}


def compute(con=None, level: str = "", cat: str = "") -> dict:
    """Suggestions: pictures judged sensitive that have no decision yet, plus the marked ones."""
    from . import sources
    from .catalog import get_catalog, public
    con = con or get_con()
    prefs = get_prefs(con)
    th = thresholds(prefs)
    probs = clip_probs(con)
    ocr = {r["sha"]: (json.loads(r["hits"]) if r["hits"] else None) for r in con.execute("SELECT sha, hits FROM sensitive_scan")}
    dec = decisions(con)
    from . import learn
    try:
        lp = learn.probabilities(con, list(probs), ("sensitive",))
    except Exception:
        lp = {}
    items, marked = [], []
    counts = {"certain": 0, "suspect": 0, "marked": 0, **{c: 0 for c in CATS}}
    seen = set()
    for f in get_catalog().files.values():
        sha = f["sha256"]
        if sha in seen or not sources.in_filter(f["path"]) or (f.get("media") or "image") != "image":
            continue
        d = dec.get(sha)
        if d and d["state"] == "sensitive":
            seen.add(sha)
            marked.append({**public(f), "category": d.get("cat") or "document", "level": "marked"})
            counts["marked"] += 1
            continue
        if d and d["state"] == "not":
            continue
        j = judge(probs.get(sha), ocr.get(sha), th)
        p_l = lp.get(sha, {}).get("sensitive")
        if p_l is not None:                    # learned from the user's decisions (only when active)
            if j and j[1] == "suspect" and p_l < 0.2:
                j = None
            elif not j and p_l > 0.8:
                j = ((probs.get(sha) or ("document",))[0], "suspect")
        if not j:
            continue
        seen.add(sha)
        c, lv = j
        counts[lv] += 1
        counts[c] += 1
        if (level and lv != level) or (cat and c != cat):
            continue
        items.append({**public(f), "category": c, "level": lv, "score": round((probs.get(sha) or (c, 0, 0))[1], 3)})
    items.sort(key=lambda x: (x["level"] != "certain", -x["score"]))
    st = status(con)
    return {"items": items, "marked": marked, "counts": counts, **st}


def status(con) -> dict:
    from . import classify
    return {"models": classify.models_present(), "ocr": tesseract_present(),
            "ocr_pending": None if not classify.models_present() else len(ocr_todo(con)),
            "folder": get_prefs(con).get("sensitive_folder") or "", "export": bool(get_prefs(con).get("sensitive_export"))}


def _shas_of(con, ids: list[int]) -> dict[int, dict]:
    from .catalog import get_catalog
    cat = get_catalog()
    return {i: cat.files[i] for i in ids if i in cat.files}


def mark(ids: list[int], state: str | None, cat: str = "", con=None) -> int:
    """state 'sensitive' | 'not' | None (decision removed)."""
    con = con or get_con()
    files = _shas_of(con, ids)
    with tx(con):
        for f in files.values():
            if state is None:
                con.execute("DELETE FROM st.sensitive WHERE sha=?", (f["sha256"],))
            else:
                con.execute("INSERT INTO st.sensitive(sha, state, cat, at) VALUES(?,?,?,?) ON CONFLICT(sha) DO UPDATE SET "
                            "state=excluded.state, cat=COALESCE(excluded.cat, st.sensitive.cat), at=excluded.at",
                            (f["sha256"], state, cat or None, time.time()))
        from . import learn                    # every decision is also an example for the learning detection
        for f in files.values():
            if state is None:
                learn.remove_example(con, f["sha256"], "sensitive")
            else:
                learn.add_example(con, f["sha256"], "sensitive", state == "sensitive")
    return len(files)


class SensitiveError(ValueError):
    pass


def check_folder(folder: str) -> str:
    from .paths import norm_rel
    f = (folder or "").strip().strip("/")
    if not f:
        return ""
    try:
        f = norm_rel(f)
    except Exception:
        raise SensitiveError(M("sensitive.bad_folder")) from None
    if len(f) > 200 or any(p in ("", ".", "..") for p in f.split("/")):
        raise SensitiveError(M("sensitive.bad_folder"))
    return f


def protect(ids: list[int], dry_run: bool, con=None) -> dict:
    """Move into the protected folder (below the root of each picture's source) and mark. In
    "Keep & Curate" sources only the mark is set. Uses the journal of the folder structure moves
    (undo in the log)."""
    from . import actions, sources
    from .paths import abs_path, is_preserved, rel_in_library
    con = con or get_con()
    folder = check_folder(get_prefs(con).get("sensitive_folder") or "")
    if not folder:
        raise SensitiveError(M("sensitive.no_folder"))
    files = _shas_of(con, ids)
    moves, marked_only, reserved = [], [], set()
    for f in files.values():
        lib = sources.library_of(f["path"])
        if lib is None:
            continue
        if is_preserved(lib):
            marked_only.append(f["id"])
            continue
        inner = rel_in_library(f["path"], lib)
        if inner == folder or inner.startswith(folder + "/"):
            marked_only.append(f["id"])                 # already there
            continue
        base = posixpath.join(lib.prefix, folder) if lib.prefix else folder
        stem, ext = posixpath.splitext(f["name"])
        dst, i = posixpath.join(base, f["name"]), 2
        while dst in reserved or os.path.lexists(abs_path(dst)):
            dst = posixpath.join(base, f"{stem} ({i}){ext}")
            i += 1
        reserved.add(dst)
        m = {"file_id": f["id"], "src": f["path"], "dst": dst}
        comp = f.get("companion")
        if comp:
            m["companion"] = posixpath.join(f["folder"], comp)
            m["companion_dst"] = posixpath.splitext(dst)[0] + posixpath.splitext(comp)[1]
        moves.append(m)
    if dry_run:                                      # nothing changes, not even the marks
        return {"dry_run": True, "plan": moves, "marked_only": len(marked_only)}
    allowed = {posixpath.dirname(m["dst"]) for m in moves}
    for d in allowed:
        try:
            actions._mkdirs(d)
        except Exception as e:                       # noqa: BLE001
            raise SensitiveError(M("sensitive.folder_failed", error=str(e))) from None
    res = actions.organize_files(moves, allowed, M("sensitive.batch_label")) if moves else {"done": [], "errors": [], "batch_id": None}
    mark(marked_only + [m["file_id"] for m in res["done"]], "sensitive", con=con)
    return {"dry_run": False, "moved": len(res["done"]), "errors": res["errors"], "batch_id": res.get("batch_id"),
            "marked_only": len(marked_only)}
