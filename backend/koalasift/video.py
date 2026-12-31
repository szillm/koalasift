# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Videos: metadata (ffprobe), poster frame, frame hashes and a quick integrity check (ffmpeg).

Only short parts of a video are decoded (poster, five frames, the first and last seconds);
the whole file is read once for its SHA-256.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import io
import json
import os
import re
import subprocess

import cv2
import numpy as np
from PIL import Image

from .config import VIDEO_EXTS
from .i18n import M
from .integrity import ANALYSIS_VER        # videos follow the version of the image checks

FRAME_POS = (0.1, 0.3, 0.5, 0.7, 0.9)       # frames for the similarity hash (share of the duration)
TIMEOUT = 60
# similar videos: mean Hamming distance of the aligned frame hashes at most this (at the default
# duplicate threshold 6; scaled with the threshold the user sets, see dupes.video_limit)
VIDEO_MAX_DIST = 10
VIDEO_STORE_DIST = 14      # pairs up to this distance are stored (stricter / looser thresholds)
# version of the frame fingerprint: 2 = black borders (letterbox / pillarbox) cropped before hashing
VHASH_VER = 2
BORDER_LEVEL = 24          # rows/columns at the edge darker than this (max value) count as border
WA_VIDEO = re.compile(r"^VID-(\d{8})-WA\d+", re.I)
SCREEN_NAMES = re.compile(r"screen ?recording|rpreplay|bildschirmaufnahme|screenrecord", re.I)
_DATE_IN_NAME = re.compile(r"(?<!\d)(20\d{2}|19\d{2})[-_.]?(\d{2})[-_.]?(\d{2})(?:[-_ .]?(\d{2})[-_.]?(\d{2})[-_.]?(\d{2}))?")


def is_video(path: str) -> bool:
    return os.path.splitext(str(path))[1].lower() in VIDEO_EXTS


def probe(path: str) -> dict:
    p = subprocess.run(["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
                       capture_output=True, text=True, timeout=TIMEOUT)
    if p.returncode != 0:
        raise ValueError((p.stderr or "ffprobe failed").strip()[:300])
    return json.loads(p.stdout or "{}")


def _vstream(info: dict) -> dict | None:
    return next((s for s in info.get("streams", []) if s.get("codec_type") == "video"
                 and not (s.get("disposition") or {}).get("attached_pic")), None)


def _rotation(vs: dict) -> int:
    rot = (vs.get("tags") or {}).get("rotate")
    for sd in vs.get("side_data_list") or []:
        if "rotation" in sd:
            rot = sd["rotation"]
    try:
        return int(float(rot or 0)) % 360
    except (TypeError, ValueError):
        return 0


def _fps(vs: dict) -> float | None:
    for key in ("avg_frame_rate", "r_frame_rate"):
        v = vs.get(key) or ""
        if "/" in v:
            a, b = v.split("/", 1)
            try:
                if float(b):
                    return round(float(a) / float(b), 3)
            except ValueError:
                pass
    return None


def _parse_time(v: str | None) -> str | None:
    if not v:
        return None
    v = v.strip().replace("Z", "+00:00")
    for fmt in (None, "%Y:%m:%d %H:%M:%S"):
        try:
            d = dt.datetime.fromisoformat(v) if fmt is None else dt.datetime.strptime(v[:19], fmt)
        except ValueError:
            continue
        if d.year < 1971:                     # unset QuickTime dates (1904/1970)
            return None
        if d.tzinfo is not None:
            d = d.astimezone().replace(tzinfo=None)
        return d.strftime("%Y-%m-%dT%H:%M:%S")
    return None


def date_from_name(name: str) -> str | None:
    """Capture date from file names like VID-20210614-WA0001.mp4 or VID_20200101_120000.mp4."""
    m = _DATE_IN_NAME.search(name)
    if not m:
        return None
    y, mo, d, hh, mm, ss = m.groups()
    try:
        when = dt.datetime(int(y), int(mo), int(d), int(hh or 0), int(mm or 0), int(ss or 0))
    except ValueError:
        return None
    return when.strftime("%Y-%m-%dT%H:%M:%S")


def metadata(path: str, info: dict) -> dict:
    vs = _vstream(info)
    fmt = info.get("format") or {}
    tags = {k.lower(): v for k, v in (fmt.get("tags") or {}).items()}
    if vs:
        tags.update({k.lower(): v for k, v in (vs.get("tags") or {}).items() if k.lower() not in tags})
    try:
        duration = float(fmt.get("duration") or (vs or {}).get("duration") or 0) or None
    except (TypeError, ValueError):
        duration = None
    w = h = None
    if vs:
        w, h = vs.get("width"), vs.get("height")
        if w and h and _rotation(vs) in (90, 270):
            w, h = h, w
    taken = (_parse_time(tags.get("com.apple.quicktime.creationdate")) or _parse_time(tags.get("creation_time"))
             or _parse_time(tags.get("date")) or date_from_name(os.path.basename(path)))
    make = tags.get("com.apple.quicktime.make") or tags.get("make") or tags.get("com.android.manufacturer")
    model = tags.get("com.apple.quicktime.model") or tags.get("model") or tags.get("com.android.model")
    gps = tags.get("location") or tags.get("com.apple.quicktime.location.iso6709")
    return {"duration": round(duration, 3) if duration else None, "width": w, "height": h,
            "fps": _fps(vs) if vs else None, "codec": (vs or {}).get("codec_name"),
            "format": (fmt.get("format_name") or "").split(",")[0].upper() or None,
            "taken_at": taken, "make": make or None, "model": model or None,
            "has_gps": 1 if gps else 0, "orientation": 1, **dict(zip(("lat", "lon"), iso6709(gps)))}


def iso6709(v) -> tuple[float | None, float | None]:
    """'+38.7223-009.1393+010.000/' (QuickTime / Android location tag) -> (lat, lon)."""
    m = re.match(r"\s*([+-]\d+(?:\.\d+)?)([+-]\d+(?:\.\d+)?)", str(v or ""))
    if not m:
        return None, None
    lat, lon = float(m.group(1)), float(m.group(2))
    if not (-90 <= lat <= 90 and -180 <= lon <= 180) or (lat == 0 and lon == 0):
        return None, None
    return round(lat, 6), round(lon, 6)


def frame(path: str, t: float, max_side: int = 960) -> Image.Image:
    """One frame at t seconds as RGB image (rotation applied by ffmpeg)."""
    cmd = ["ffmpeg", "-v", "error", "-nostdin", "-ss", f"{max(0.0, t):.3f}", "-i", str(path), "-frames:v", "1",
           "-vf", f"scale='min({max_side},iw)':-2", "-f", "image2pipe", "-vcodec", "png", "-"]
    p = subprocess.run(cmd, capture_output=True, timeout=TIMEOUT)
    if p.returncode != 0 or not p.stdout:
        raise ValueError((p.stderr or b"no frame").decode("utf-8", "replace").strip()[:300] or "no frame")
    return Image.open(io.BytesIO(p.stdout)).convert("RGB")


def poster_time(duration: float | None) -> float:
    if not duration:
        return 0.0
    return min(1.0, duration * 0.1) if duration < 10 else duration * 0.1


def poster(path: str, max_side: int = 960) -> Image.Image:
    """The frame shown for a video in grids and previews."""
    try:
        d = metadata(path, probe(path))["duration"]
    except Exception:
        d = None
    try:
        return frame(path, poster_time(d), max_side)
    except ValueError:
        return frame(path, 0.0, max_side)


def _decode_errors(path: str, args: list[str]) -> str:
    p = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", *args, "-i", str(path), "-t", "2", "-map", "0:v:0?",
                        "-f", "null", "-"], capture_output=True, text=True, timeout=TIMEOUT)
    err = (p.stderr or "").strip()
    if p.returncode != 0 and not err:
        err = f"ffmpeg exit {p.returncode}"
    return err


def integrity(path: str, meta: dict) -> dict:
    """Quick check: the first and the last two seconds must decode without errors."""
    errs = _decode_errors(path, [])
    if not errs and meta.get("duration") and meta["duration"] > 4:
        errs = _decode_errors(path, ["-sseof", "-2"])
    if errs:
        line = errs.splitlines()[0][:240]
        return {"integrity": "decode_error", "severity": "certain",
                "integrity_detail": M("video.decode_errors", error=line), "intact_fraction": 0.0}
    return {"integrity": "ok", "severity": None, "integrity_detail": None, "intact_fraction": 1.0}


def crop_borders(g: np.ndarray) -> np.ndarray:
    """Cut black bars (letterbox / pillarbox added when a clip is re-encoded into another
    format) so the fingerprint only sees the picture. Keeps at least half of each side."""
    h, w = g.shape[:2]
    rows = np.flatnonzero(g.max(axis=1) > BORDER_LEVEL)
    cols = np.flatnonzero(g.max(axis=0) > BORDER_LEVEL)
    if not rows.size or not cols.size:
        return g                                   # all dark: keep as it is
    top, bottom, left, right = rows[0], rows[-1] + 1, cols[0], cols[-1] + 1
    if bottom - top < h // 2 or right - left < w // 2:
        return g
    return g[top:bottom, left:right]


def frame_hashes(path: str, duration: float | None) -> list[int]:
    """pHash of five frames (10/30/50/70/90 % of the runtime): independent of resolution and
    compression; rotation is applied by ffmpeg, black borders are cropped first."""
    from .imaging import phash
    out = []
    for pos in FRAME_POS:
        try:
            im = frame(path, (duration or 0) * pos, 256)
        except ValueError:
            continue
        g = cv2.cvtColor(np.asarray(im), cv2.COLOR_RGB2GRAY)
        out.append(phash(crop_borders(g)))
    return out


def vhash_str(hashes: list[int]) -> str | None:
    return ",".join(f"{h:016x}" for h in hashes) if hashes else None


def vhash_list(s: str | None) -> list[int]:
    return [int(x, 16) for x in s.split(",")] if s else []


def frame_distance(a: str | None, b: str | None) -> float | None:
    """Mean Hamming distance of the aligned frame hashes of two videos."""
    ha, hb = vhash_list(a), vhash_list(b)
    n = min(len(ha), len(hb))
    if n == 0:
        return None
    return sum((x ^ y).bit_count() for x, y in zip(ha[:n], hb[:n])) / n


def durations_match(a: float | None, b: float | None) -> bool:
    if not a or not b:
        return False
    return abs(a - b) <= max(1.0, 0.03 * max(a, b))


def is_screen_recording(name: str, width: int | None, height: int | None, has_camera: bool) -> bool:
    if SCREEN_NAMES.search(name):
        return True
    if has_camera or not width or not height:
        return False
    long_, short = max(width, height), min(width, height)
    return long_ / short >= 2.0          # phone screens (19.5:9 etc.); camera video is 16:9 or 4:3


def analyze(path: str, thumbs_dir: str) -> dict:
    """Same result keys as imaging.analyze, plus media/duration/fps/codec/vhash."""
    from .imaging import dhash, phash, save_thumb
    res: dict = {"error": None, "media": "video"}
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    res["sha256"] = h.hexdigest()
    try:
        info = probe(path)
        if not _vstream(info):
            raise ValueError("no video stream")
    except Exception as e:
        res.update(integrity="decode_error", severity="certain", intact_fraction=0.0, analysis_ver=ANALYSIS_VER,
                   integrity_detail=M("video.unreadable", error=str(e)[:240]),
                   taken_at=date_from_name(os.path.basename(path)))
        return res
    res.update(metadata(path, info))
    res.update(integrity(path, res))
    res["analysis_ver"] = ANALYSIS_VER
    size = os.path.getsize(path)
    if res.get("duration") and res.get("width") and res.get("height"):
        res["bpp"] = round(size * 8 / res["duration"] / (res["width"] * res["height"] * (res.get("fps") or 25)), 4)
    try:
        im = frame(path, poster_time(res.get("duration")))
    except ValueError:
        try:
            im = frame(path, 0.0)
        except ValueError as e:
            if res["integrity"] == "ok":
                res.update(integrity="decode_error", severity="certain", intact_fraction=0.0,
                           integrity_detail=M("video.no_frame", error=str(e)[:240]))
            return res
    g = cv2.cvtColor(np.asarray(im), cv2.COLOR_RGB2GRAY)
    res["phash"] = phash(g)
    res["dhash"] = dhash(g)
    res["vhash"] = vhash_str(frame_hashes(path, res.get("duration")))
    res["vhash_ver"] = VHASH_VER
    try:
        res["thumb"] = save_thumb(im, thumbs_dir, res["sha256"])
    except Exception as e:
        res["thumb"] = None
        res["error"] = f"thumbnail: {e}"[:300]
    return res


def recheck(path: str) -> dict:
    try:
        meta = metadata(path, probe(path))
    except Exception as e:
        return {"integrity": "decode_error", "severity": "certain", "intact_fraction": 0.0, "analysis_ver": ANALYSIS_VER,
                "integrity_detail": M("video.unreadable", error=str(e)[:240]), "gray_fraction": None}
    out = integrity(path, meta)
    out.update(analysis_ver=ANALYSIS_VER, gray_fraction=None)
    return out
