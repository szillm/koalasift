# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Failed shots: a suggestion category with the levels "certain" and "suspect" (like broken
pictures). Only camera photos are judged (graphics and screenshots have their own categories).

Signals, all from the index (no AI needed):
  * blurry / shaken: Laplacian variance of the picture (files.sharpness)
  * almost black / overexposed: share of almost black / white pixels (files.q_dark, q_bright)
  * accidental shots: very dark and flat (pocket), flat and blurry (floor, ceiling, blank wall),
    one border much darker than the middle (finger in front of the lens)
The thresholds are settings (prefs fail_*). Nothing happens automatically: these are
suggestions like the others and go into the basket only by the user's decision.
"""
from __future__ import annotations

from .i18n import tr

DEFAULTS = {
    "fail_blur_certain": 6.0,      # Laplacian variance below: certainly blurred
    "fail_blur_suspect": 12.0,     # ... probably blurred
    "fail_dark_certain": 0.92,     # share of almost black pixels above: certainly a black picture
    "fail_dark_suspect": 0.75,
    "fail_bright_certain": 0.8,    # share of almost white pixels above: certainly burnt out
    "fail_bright_suspect": 0.5,
    "fail_flat": 7.0,              # brightness deviation below: flat (no content)
    "fail_edge": 0.3,              # one border darker than the middle by this share: finger / cover
}


def thresholds(prefs: dict) -> dict:
    out = {}
    for k, d in DEFAULTS.items():
        try:
            out[k] = float(prefs.get(k, d))
        except (TypeError, ValueError):
            out[k] = d
    return out


def judge(f: dict, th: dict) -> tuple[str, list[str]] | None:
    """("certain" | "suspect", reasons) or None for a normal photo."""
    if f.get("media") == "video":
        return None
    certain: list[str] = []
    suspect: list[str] = []
    sh = f.get("sharpness")
    if sh is not None:
        if sh < th["fail_blur_certain"]:
            certain.append(tr("failed.blur_strong", v=f"{sh:.1f}"))
        elif sh < th["fail_blur_suspect"]:
            suspect.append(tr("failed.blur", v=f"{sh:.1f}"))
    luma = f.get("q_luma")
    if luma is not None and luma >= 0:
        dark, bright = f.get("q_dark") or 0.0, f.get("q_bright") or 0.0
        flat = (f.get("q_contrast") if f.get("q_contrast") is not None else 99.0) < th["fail_flat"]
        edge = f.get("q_edge") or 0.0
        if dark >= th["fail_dark_certain"]:
            certain.append(tr("failed.black", pct=round(dark * 100)))
        elif dark >= th["fail_dark_suspect"]:
            suspect.append(tr("failed.dark", pct=round(dark * 100)))
        if bright >= th["fail_bright_certain"]:
            certain.append(tr("failed.white", pct=round(bright * 100)))
        elif bright >= th["fail_bright_suspect"]:
            suspect.append(tr("failed.bright", pct=round(bright * 100)))
        if flat and luma < 40:
            certain.append(tr("failed.pocket"))
        elif flat and sh is not None and sh < th["fail_blur_suspect"] * 2:
            suspect.append(tr("failed.flat"))
        if edge >= th["fail_edge"]:
            (certain if sh is not None and sh < th["fail_blur_suspect"] else suspect).append(tr("failed.finger"))
    if certain:
        return "certain", certain + suspect
    if len(suspect) >= 1:
        return "suspect", suspect
    return None
