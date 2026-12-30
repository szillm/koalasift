# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Integrity verdict for one image: structural checks first, optical checks second.

Two levels:
  * certain - structural damage (unreadable, truncated data stream, decoder errors or
              warnings, zero padding) or an unambiguous truncation pattern (exact mid-grey
              fill / repeated textured last row) in a photo.
  * suspect - only an optical anomaly: a flat block at the bottom that starts with a
              sharp edge across the full width, without any structural evidence.

Calibrated on real cases: truncated or bit-rotted JPEGs always made libjpeg emit a
warning ("Corrupt JPEG data: ...", "Premature end of JPEG file"), while memes, quote
images, screenshots, whiteboards and dark photos with smooth bottom areas never did.
Such graphics have flat bottom rows too, but no sharp edge where the "damage" starts.
"""
from __future__ import annotations

import os
import re
import tempfile

import cv2
import numpy as np

from .i18n import M

ANALYSIS_VER = 2


# ------------------------------------------------------------------ JPEG structure
def jpeg_structure(path: str, size: int) -> dict:
    """Walk the JPEG marker segments to the first SOS and look for EOI after it.

    Data appended after EOI (e.g. Samsung 'SEFT' trailers, motion photos) is fine.
    Returns {"eoi": bool, "zero_padded": bool, "trailer": int}.
    """
    out = {"eoi": True, "zero_padded": False, "trailer": 0}
    with open(path, "rb") as f:
        data = f.read()
    n = len(data)
    # zero padding at the end: content lost, file keeps its size
    tail = data[-65536:]
    stripped = tail.rstrip(b"\x00")
    if len(tail) - len(stripped) >= 4096 or not stripped:
        out["zero_padded"] = True
    pos = 2
    sos = None
    while pos + 4 <= n:
        if data[pos] != 0xFF:
            break
        marker = data[pos + 1]
        if marker == 0xFF:            # fill byte
            pos += 1
            continue
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
            pos += 2
            continue
        seglen = int.from_bytes(data[pos + 2:pos + 4], "big")
        if marker == 0xDA:
            sos = pos + 2 + seglen
            break
        pos += 2 + seglen
    if sos is None:
        out["eoi"] = data.rfind(b"\xff\xd9") > 0
        return out
    eoi = data.rfind(b"\xff\xd9", sos)
    out["eoi"] = eoi >= 0
    if eoi >= 0:
        out["trailer"] = n - eoi - 2
    return out


_EXTRANEOUS = re.compile(r"(\d+) extraneous bytes")
# warnings that libjpeg emits for intact files of some cameras
BENIGN_WARNINGS = (
    "Invalid SOS parameters for sequential JPEG",   # Samsung cameras, image data complete
    "unknown JFIF revision",
    "Unsupported marker type",
)


def jpeg_decoder_warnings(path: str) -> str:
    """Decode with libjpeg (via OpenCV, 1/4 scale - still reads the whole data stream)
    and return the warnings libjpeg writes to stderr."""
    data = np.fromfile(path, np.uint8)
    with tempfile.TemporaryFile() as tmp:
        saved = os.dup(2)
        os.dup2(tmp.fileno(), 2)
        try:
            cv2.imdecode(data, cv2.IMREAD_REDUCED_COLOR_4)
        finally:
            os.dup2(saved, 2)
            os.close(saved)
        tmp.seek(0)
        text = tmp.read().decode("utf-8", "replace")
    lines = [ln.strip() for ln in text.splitlines()
             if ("JPEG" in ln or "Huffman" in ln or "marker" in ln.lower())
             and not any(b in ln for b in BENIGN_WARNINGS)]
    return " / ".join(dict.fromkeys(lines))[:300]


# ------------------------------------------------------------------ optical checks
def bottom_block(arr: np.ndarray, tol: float = 0.6) -> dict:
    """Describe the run of (nearly) identical rows at the bottom (file orientation)."""
    h, w = arr.shape[:2]
    if h < 16 or w < 4:
        return {"frac": 0.0}
    a = arr.astype(np.int16)
    vd = np.abs(np.diff(a, axis=0)).mean(axis=(1, 2))
    k = 0
    for i in range(h - 2, -1, -1):
        if vd[i] < tol:
            k += 1
        else:
            break
    if k < 2:
        return {"frac": 0.0}
    k += 1
    row = a[-1]
    cm = row.mean(axis=0)
    top = h - k
    edge = np.abs(a[top] - a[top - 1]).mean(axis=1) if top > 0 else np.zeros(w)
    return {
        "frac": k / h,
        "hvar": float(np.abs(np.diff(row, axis=0)).mean()),   # structure along the row
        "rstd": float(row.std()),
        "mean": float(cm.mean()),
        "neutral": float(cm.max() - cm.min()),
        "edge": float(edge.mean()),
        "edge_cov": float((edge > 10).mean()),                 # edge spans the whole width?
    }


def damage_start(arr: np.ndarray) -> float:
    """For images with structural damage: share of the height from the first row that
    breaks with the row above across (almost) the whole width - colour shifts, garbage
    blocks - down to the bottom. 0.0 if no such break is found."""
    h = arr.shape[0]
    if h < 32:
        return 0.0
    a = arr.astype(np.int16)
    diff = np.abs(np.diff(a, axis=0)).mean(axis=2)        # (h-1, w)
    d = diff.mean(axis=1)
    cov = (diff > 20).mean(axis=1)
    base = float(np.median(d)) or 1.0
    hits = np.flatnonzero((cov >= 0.6) & (d > max(4 * base, 12.0)))
    hits = hits[hits >= int(h * 0.02)]                    # ignore the very first rows
    if not len(hits):
        return 0.0
    return 1.0 - (int(hits[0]) + 1) / h


def graphic_stats(arr: np.ndarray) -> tuple[int, float]:
    """(number of distinct coarse colours, share of perfectly smooth pixels)."""
    small = cv2.resize(arr, (128, 128), interpolation=cv2.INTER_AREA)
    q = (small // 16).reshape(-1, 3).astype(np.int32)
    colors = int(len(np.unique(q[:, 0] * 256 + q[:, 1] * 16 + q[:, 2])))
    g = cv2.cvtColor(arr, cv2.COLOR_RGB2GRAY).astype(np.float32)
    mu = cv2.blur(g, (7, 7))
    sd = np.sqrt(np.maximum(cv2.blur(g * g, (7, 7)) - mu * mu, 0))
    return colors, float((sd < 1.5).mean())


def is_graphic(arr: np.ndarray, has_camera: bool) -> bool:
    """Screenshots, memes, quote images: no camera EXIF and few colours / large flat areas."""
    if has_camera:
        return False
    colors, flat = graphic_stats(arr)
    return colors < 160 or flat > 0.6


# ------------------------------------------------------------------ verdict
def verdict(*, is_jpeg: bool, structure: dict | None, strict_error: str | None,
            warnings_text: str, arr: np.ndarray | None, has_camera: bool,
            min_fraction: float) -> dict:
    """Combine all signals. Returns integrity, severity, detail, gray_fraction, intact_fraction."""
    reasons: list[str] = []
    integrity, severity = "ok", None
    damaged = 0.0

    if arr is not None:
        loose = bottom_block(arr, tol=1.0)       # extent of a flat/garbage block (for intact area)
        tight = bottom_block(arr, tol=0.6)
    else:
        loose = tight = {"frac": 0.0}

    # --- structural evidence
    if structure and structure.get("zero_padded"):
        integrity, severity = "zero_padded", "certain"
        reasons.append(M("integrity.zero_padded"))
    elif structure and not structure.get("eoi"):
        integrity, severity = "truncated", "certain"
        reasons.append(M("integrity.truncated"))
    if strict_error:
        if severity is None:
            integrity = "truncated" if "truncated" in strict_error.lower() else "decode_error"
            severity = "certain"
        reasons.append(M("integrity.decode_error", error=strict_error))
    if warnings_text:
        m = _EXTRANEOUS.search(warnings_text)
        minor = bool(m) and int(m.group(1)) < 16 and "Premature" not in warnings_text \
            and "Huffman" not in warnings_text and loose["frac"] < min_fraction
        if severity is None:
            integrity = "corrupt_data"
            severity = "suspect" if minor else "certain"
        reasons.append(M("integrity.decoder_warning", warnings=warnings_text))
    if severity is not None:
        damaged = max(loose["frac"], tight["frac"], damage_start(arr) if arr is not None else 0.0)

    # --- optical evidence (only decides if there is no structural evidence)
    if severity is None and arr is not None and tight["frac"] >= min_fraction:
        t = tight
        pct = round(t["frac"] * 100)          # share of the height in %
        graphic = None
        mid_grey = t["neutral"] <= 1.5 and abs(t["mean"] - 128) <= 1.5 and t["rstd"] <= 1.0
        stripes = t["hvar"] >= 3.0
        sharp = t["edge"] >= 10 and t["edge_cov"] >= 0.5
        if mid_grey or stripes or sharp:
            graphic = is_graphic(arr, has_camera)
        if mid_grey:
            integrity, severity = "gray_area", "suspect" if graphic else "certain"
            reasons.append(M("integrity.gray_area", pct=pct))
        elif stripes:
            integrity, severity = "gray_area", "suspect" if graphic else "certain"
            reasons.append(M("integrity.stripes", pct=pct))
        elif sharp and not graphic:
            integrity, severity = "gray_area", "suspect"
            reasons.append(M("integrity.flat_edge", pct=pct))
        if severity:
            damaged = t["frac"]

    if integrity == "decode_error" and arr is None:
        intact = 0.0
    else:
        intact = max(0.0, 1.0 - damaged)
    return {
        "integrity": integrity, "severity": severity,
        # markers (translated when shown) must not be cut: the error texts are already limited
        "integrity_detail": " · ".join(reasons) or None,
        "gray_fraction": round(damaged, 4), "intact_fraction": round(intact, 4),
    }
