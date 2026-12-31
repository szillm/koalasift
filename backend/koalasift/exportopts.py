# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Export options for album export and the curated library: HEIC/HEIF -> JPEG, smaller copies
(long edge 3840/2560/1920 px), GPS removed or all metadata except date and orientation.

Only the exported copies are changed - the originals are read, never written. Copies that need
none of the options are copied byte for byte as before (verified by SHA-256). Videos and formats
that cannot be written again (RAW, TIFF, GIF ...) are always copied unchanged; the preview says
how many. A corrected capture date (dates.py) goes into the copy: into the EXIF data of a
re-encoded copy, as modification time for every copy.
"""
from __future__ import annotations

import json
import os
import time

from .i18n import M

EDGES = (0, 3840, 2560, 1920)
PRESETS = {
    "original": {"heic_jpeg": False, "quality": 92, "max_edge": 0, "strip_gps": False, "strip_all": False},
    "frame": {"heic_jpeg": True, "quality": 90, "max_edge": 3840, "strip_gps": False, "strip_all": False},
    "share": {"heic_jpeg": True, "quality": 85, "max_edge": 1920, "strip_gps": True, "strip_all": False},
}
HEIF = {"HEIF", "HEIC", "AVIF"}
WRITABLE = {"JPEG", "MPO", "PNG", "WEBP"}


class OptionsError(ValueError):
    pass


def normalize(d: dict | None) -> dict:
    d = dict(d or {})
    preset = str(d.get("preset") or "original")
    if preset in PRESETS:
        return {"preset": preset, **PRESETS[preset]}
    if preset != "custom":
        raise OptionsError(M("exportopts.bad_preset"))
    try:
        q = int(d.get("quality", 90))
        edge = int(d.get("max_edge") or 0)
    except (TypeError, ValueError):
        raise OptionsError(M("exportopts.bad_value")) from None
    if edge not in EDGES:
        raise OptionsError(M("exportopts.bad_edge"))
    return {"preset": "custom", "heic_jpeg": bool(d.get("heic_jpeg")), "quality": max(50, min(100, q)),
            "max_edge": edge, "strip_gps": bool(d.get("strip_gps")) or bool(d.get("strip_all")),
            "strip_all": bool(d.get("strip_all"))}


def parse(raw: str | None) -> dict:
    try:
        return normalize(json.loads(raw)) if raw else normalize(None)
    except (ValueError, OptionsError):
        return normalize(None)


def is_original(o: dict) -> bool:
    return not (o["heic_jpeg"] or o["max_edge"] or o["strip_gps"] or o["strip_all"])


def _fmt(f: dict) -> str:
    return str(f.get("format") or "").upper()


def needs(f: dict, o: dict) -> bool:
    """Does this file get a re-encoded copy? (False: byte-for-byte copy)"""
    if (f.get("media") or "image") != "image" or is_original(o):
        return False
    fmt = _fmt(f)
    if fmt in HEIF:
        return o["heic_jpeg"]          # HEIC is only re-encoded together with the conversion
    if fmt not in WRITABLE:
        return False
    big = o["max_edge"] and max(f.get("width") or 0, f.get("height") or 0) > o["max_edge"]
    return bool(big or o["strip_all"] or (o["strip_gps"] and f.get("has_gps")))


def skipped(f: dict, o: dict) -> bool:
    """Options asked for, but the file is copied unchanged (video, RAW, HEIC without conversion ...)."""
    if is_original(o) or needs(f, o):
        return False
    fmt = _fmt(f)
    if (f.get("media") or "image") == "video":
        return bool(o["strip_gps"] or o["strip_all"])
    if fmt in WRITABLE:
        return False                    # nothing to do for this one (small enough, no GPS)
    return True


def out_name(name: str, f: dict, o: dict) -> str:
    if needs(f, o) and _fmt(f) in HEIF:
        return os.path.splitext(name)[0] + ".jpg"
    return name


FX_KEYS = ("format", "media", "width", "height", "has_gps", "size", "taken_at", "date_fixed")


def fx(f: dict) -> dict:
    """The fields write() needs (kept with a planned copy)."""
    return {k: f.get(k) for k in FX_KEYS}


def estimate(f: dict, o: dict) -> int:
    size = int(f.get("size") or 0)
    if not needs(f, o):
        return size
    m = max(f.get("width") or 0, f.get("height") or 0)
    if o["max_edge"] and m > o["max_edge"]:
        size = int(size * (o["max_edge"] / m) ** 2)
    if _fmt(f) in HEIF:
        size = int(size * 1.6)
    return max(size, 10_000)


def _exif_date(v: str) -> str:
    return v.replace("-", ":", 2).replace("T", " ")[:19]


def _render(src_abs: str, tmp: str, f: dict, o: dict) -> None:
    from PIL import Image
    from . import imaging  # noqa: F401  (registers the HEIF opener)
    with Image.open(src_abs) as im:
        fmt = (im.format or "").upper()
        im.load()
        exif = im.getexif()
        icc = im.info.get("icc_profile")
        img = im.copy()
    out = "JPEG" if fmt in HEIF or fmt in ("JPEG", "MPO") else fmt
    if out not in ("JPEG", "PNG", "WEBP"):
        raise OptionsError(M("exportopts.not_writable", fmt=fmt))
    if o["max_edge"] and max(img.size) > o["max_edge"]:
        img.thumbnail((o["max_edge"], o["max_edge"]), Image.LANCZOS)   # same shape: orientation tag stays valid
    if o["strip_all"]:
        keep = Image.Exif()
        for tag in (0x0112, 0x0132):                 # orientation, date
            if tag in exif:
                keep[tag] = exif[tag]
        src_ifd = exif.get_ifd(0x8769)
        for tag in (0x9003, 0x9004, 0x9010, 0x9011):     # capture date, digitised, time zone offsets
            if tag in src_ifd:
                keep.get_ifd(0x8769)[tag] = src_ifd[tag]
        exif = keep
    elif o["strip_gps"]:
        if 0x8825 in exif:
            del exif[0x8825]
    if f.get("date_fixed") and f.get("taken_at"):
        d = _exif_date(f["taken_at"])
        exif.get_ifd(0x8769)[0x9003] = d
        exif[0x0132] = d
    if out == "JPEG" and img.mode not in ("RGB", "L"):
        img = img.convert("RGB")
    kw = {"exif": exif.tobytes()}
    if icc:
        kw["icc_profile"] = icc
    if out in ("JPEG", "WEBP"):
        kw["quality"] = o["quality"]
    with open(tmp, "xb") as fo:
        img.save(fo, format=out, **kw)
        fo.flush()
        os.fsync(fo.fileno())
    with Image.open(tmp) as chk:                     # the copy must be readable again
        chk.verify()


def write(src_abs: str, dst_abs: str, f: dict, o: dict, sha: str | None, owner) -> tuple[str, int, float]:
    """Write one exported copy (never overwrites). Returns (sha256 of the copy, size, mtime)."""
    from .library import _copy, _sha
    from .dates import epoch
    if not needs(f, o):
        got, size, mtime = _copy(src_abs, dst_abs, sha, owner)
    else:
        os.makedirs(os.path.dirname(dst_abs), exist_ok=True)
        tmp = os.path.join(os.path.dirname(dst_abs), f".koalasift-tmp-{os.getpid()}-{int(time.time() * 1000)}")
        try:
            _render(src_abs, tmp, f, o)
            st = os.stat(src_abs)
            os.utime(tmp, (st.st_atime, st.st_mtime))
            if owner:
                try:
                    os.chown(tmp, *owner)
                except OSError:
                    pass
            if os.path.lexists(dst_abs):
                raise FileExistsError(dst_abs)
            os.rename(tmp, dst_abs)
        finally:
            if os.path.lexists(tmp):
                os.unlink(tmp)
        got = _sha(dst_abs)
    if f.get("date_fixed") and f.get("taken_at"):
        try:
            os.utime(dst_abs, (time.time(), epoch(f["taken_at"])))
        except (OSError, ValueError, OverflowError):
            pass
    st = os.stat(dst_abs)
    return got, st.st_size, st.st_mtime
