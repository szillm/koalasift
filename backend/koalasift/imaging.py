# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Per-file image analysis. Runs inside scan worker processes.

analyze(path) returns a dict with hashes, metadata, integrity verdict and
writes the grid thumbnail. Everything here must be safe against broken input.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import subprocess
import threading
import time
import warnings
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageFile, ImageOps

from . import integrity
from .i18n import M

try:
    import pillow_heif

    pillow_heif.register_heif_opener()
except Exception:  # pragma: no cover
    pillow_heif = None

Image.MAX_IMAGE_PIXELS = 300_000_000
warnings.simplefilter("ignore", Image.DecompressionBombWarning)
cv2.setNumThreads(1)

THUMB_HEIGHT = 400
THUMB_MAX_WIDTH = 1600
WORK_SIZE = 1024  # analysis resolution (longest side, approx.)


# ------------------------------------------------------------------ exiftool
class ExifTool:
    """Minimal persistent exiftool (-stay_open) wrapper, one per process."""

    TAGS = [
        "-Make", "-Model", "-DateTimeOriginal", "-CreateDate", "-Software",
        "-GPSLatitude", "-GPSLongitude", "-GPSLatitudeRef", "-GPSLongitudeRef", "-Orientation",
    ]

    def __init__(self) -> None:
        self.proc = None
        self.lock = threading.Lock()

    def _start(self) -> None:
        self.proc = subprocess.Popen(
            ["exiftool", "-stay_open", "True", "-@", "-"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        )

    def read(self, path: str) -> dict:
        with self.lock:
            if self.proc is None or self.proc.poll() is not None:
                self._start()
            args = ["-json", "-n", "-fast2", "-charset", "filename=utf8", *self.TAGS, path, "-execute"]
            self.proc.stdin.write(("\n".join(args) + "\n").encode("utf-8"))
            self.proc.stdin.flush()
            out = b""
            while not out.endswith(b"{ready}\n"):
                chunk = self.proc.stdout.readline()
                if not chunk:
                    self.proc = None
                    return {}
                out += chunk
            body = out[: -len(b"{ready}\n")].strip()
            try:
                data = json.loads(body.decode("utf-8", "replace")) if body else []
                return data[0] if data else {}
            except json.JSONDecodeError:
                return {}


_exiftool: ExifTool | None = None


def exiftool() -> ExifTool:
    global _exiftool
    if _exiftool is None:
        _exiftool = ExifTool()
    return _exiftool


def _clean(v) -> str | None:
    if v is None:
        return None
    s = str(v).strip().strip("\x00").strip()
    return s or None


def gps_of(ex: dict) -> tuple[float, float] | tuple[None, None]:
    """Signed decimal degrees from exiftool -n output (the references give the hemisphere when
    the values themselves are unsigned). (None, None) without a usable position."""
    try:
        lat, lon = float(ex.get("GPSLatitude")), float(ex.get("GPSLongitude"))
    except (TypeError, ValueError):
        return None, None
    if str(ex.get("GPSLatitudeRef") or "").upper().startswith("S") and lat > 0:
        lat = -lat
    if str(ex.get("GPSLongitudeRef") or "").upper().startswith("W") and lon > 0:
        lon = -lon
    if not (-90 <= lat <= 90 and -180 <= lon <= 180) or (lat == 0 and lon == 0):
        return None, None
    return round(lat, 6), round(lon, 6)


def parse_exif_date(v) -> str | None:
    s = _clean(v)
    if not s or s.startswith("0000"):
        return None
    s = s[:19]
    try:
        d = time.strptime(s, "%Y:%m:%d %H:%M:%S")
        return time.strftime("%Y-%m-%dT%H:%M:%S", d)
    except ValueError:
        try:
            d = time.strptime(s[:10], "%Y:%m:%d")
            return time.strftime("%Y-%m-%dT00:00:00", d)
        except ValueError:
            return None


# ------------------------------------------------------------------ hashes
def dhash(gray: np.ndarray) -> int:
    small = cv2.resize(gray, (9, 8), interpolation=cv2.INTER_AREA)
    diff = small[:, 1:] > small[:, :-1]
    return _bits_to_int(diff.flatten())


def phash(gray: np.ndarray) -> int:
    small = cv2.resize(gray, (32, 32), interpolation=cv2.INTER_AREA).astype(np.float32)
    dct = cv2.dct(small)[:8, :8]
    med = np.median(dct)
    return _bits_to_int((dct > med).flatten())


def _bits_to_int(bits: np.ndarray) -> int:
    v = 0
    for b in bits:
        v = (v << 1) | int(bool(b))
    return v


# ------------------------------------------------------------------ checks
def sharpness(gray: np.ndarray) -> float:
    return float(cv2.Laplacian(gray, cv2.CV_64F).var())


def quality_stats(gray: np.ndarray) -> dict:
    """Brightness numbers for failed shots (failed.py), from a gray image of any size: mean
    brightness, share of almost black / almost white pixels, contrast (standard deviation) and
    "edge": how much darker one border band (20 %) is than the middle - a finger in front of
    the lens or a pocket shot covers one side."""
    g = cv2.resize(gray, (64, 64), interpolation=cv2.INTER_AREA).astype(np.float32)
    center = float(g[16:48, 16:48].mean())
    bands = (g[:13, :], g[-13:, :], g[:, :13], g[:, -13:])
    edge = max(0.0, max(center - float(b.mean()) for b in bands)) / 255.0
    return {"q_luma": round(float(g.mean()), 2), "q_dark": round(float((g < 25).mean()), 4),
            "q_bright": round(float((g > 245).mean()), 4), "q_contrast": round(float(g.std()), 2),
            "q_edge": round(edge, 4)}


_STD_LUMA_Q50 = np.array([
    16, 11, 10, 16, 24, 40, 51, 61, 12, 12, 14, 19, 26, 58, 60, 55,
    14, 13, 16, 24, 40, 57, 69, 56, 14, 17, 22, 29, 51, 87, 80, 62,
    18, 22, 37, 56, 68, 109, 103, 77, 24, 35, 55, 64, 81, 104, 113, 92,
    49, 64, 78, 87, 103, 121, 120, 101, 72, 92, 95, 98, 112, 100, 103, 99,
], dtype=np.float64)


def jpeg_quality(img: Image.Image) -> int | None:
    q = getattr(img, "quantization", None)
    if not q or 0 not in q:
        return None
    table = np.array(q[0], dtype=np.float64)
    if table.size != 64:
        return None
    scale = table.mean() / _STD_LUMA_Q50.mean() * 100.0
    quality = (200.0 - scale) / 2.0 if scale <= 100 else 5000.0 / scale
    return int(max(1, min(100, round(quality))))


# ------------------------------------------------------------------ main
def _open_decode(path: str, fmt_hint: str, strict: bool) -> Image.Image:
    ImageFile.LOAD_TRUNCATED_IMAGES = not strict
    try:
        img = Image.open(path)
        if img.format == "JPEG":
            img.draft("RGB", (WORK_SIZE, WORK_SIZE))
        img.load()
        return img
    finally:
        ImageFile.LOAD_TRUNCATED_IMAGES = False


_TRANSPOSE = {
    2: [Image.Transpose.FLIP_LEFT_RIGHT],
    3: [Image.Transpose.ROTATE_180],
    4: [Image.Transpose.FLIP_TOP_BOTTOM],
    5: [Image.Transpose.TRANSPOSE],
    6: [Image.Transpose.ROTATE_270],
    7: [Image.Transpose.TRANSVERSE],
    8: [Image.Transpose.ROTATE_90],
}


def orient(img: Image.Image, orientation: int | None) -> Image.Image:
    for op in _TRANSPOSE.get(orientation or 1, []):
        img = img.transpose(op)
    return img


def thumb_relpath(sha: str) -> str:
    return f"{sha[:2]}/{sha}.webp"


def decode_and_check(path: str, size: int, has_camera: bool, min_fraction: float = 0.04) -> dict:
    """Decode the image and run all integrity checks.

    Returns {"fields": {format, width, height, integrity, severity, integrity_detail,
    gray_fraction, intact_fraction, analysis_ver}, "rgb", "arr" (work size, file orientation), "img"}.
    """
    fields: dict = {"analysis_ver": integrity.ANALYSIS_VER}
    out = {"fields": fields, "rgb": None, "arr": None, "img": None}
    try:
        probe = Image.open(path)
        fields["format"] = probe.format
        fields["width"], fields["height"] = probe.size
        probe.close()
    except Exception as e:  # cannot even read the header
        fields.update(format=None, width=None, height=None, integrity="decode_error",
                      severity="certain", integrity_detail=M("imaging.unreadable", error=str(e)[:280]),
                      intact_fraction=0.0, gray_fraction=0.0)
        return out
    is_jpeg = fields["format"] in ("JPEG", "MPO")
    structure = integrity.jpeg_structure(path, size) if is_jpeg else None
    warn = integrity.jpeg_decoder_warnings(path) if is_jpeg else ""
    strict_error = None
    img = None
    try:
        img = _open_decode(path, fields["format"], strict=True)
    except Exception as e:
        strict_error = str(e)[:200]
        try:
            img = _open_decode(path, fields["format"], strict=False)
        except Exception:
            img = None
    rgb = arr = None
    if img is not None:
        try:
            if getattr(img, "is_animated", False):
                img.seek(0)
            rgb = img.convert("RGB")
            work = rgb.copy()
            work.thumbnail((WORK_SIZE, WORK_SIZE), Image.Resampling.BILINEAR)
            arr = np.asarray(work)
        except Exception as e:
            strict_error = strict_error or str(e)[:200]
            rgb = arr = None
    fields.update(integrity.verdict(is_jpeg=is_jpeg, structure=structure, strict_error=strict_error,
                                    warnings_text=warn, arr=arr, has_camera=has_camera,
                                    min_fraction=min_fraction))
    if arr is None and fields["integrity"] == "ok":
        fields.update(integrity="decode_error", severity="certain", intact_fraction=0.0,
                      integrity_detail=M("imaging.not_decodable"))
    out.update(rgb=rgb, arr=arr, img=img)
    return out


def recheck(path: str, has_camera: bool, min_fraction: float = 0.04) -> dict:
    """Integrity only (no hashes, no thumbnail) - used when the detection improved."""
    from . import video
    if video.is_video(path):
        return video.recheck(path)
    size = os.stat(path).st_size
    return decode_and_check(path, size, has_camera, min_fraction)["fields"]


def analyze(path: str, thumbs_dir: str, gray_min_fraction: float = 0.04) -> dict:
    from . import video
    if video.is_video(path):
        return video.analyze(path, thumbs_dir)
    res: dict = {"error": None, "media": "image"}
    st = os.stat(path)
    size = st.st_size
    # --- sha256 (streamed)
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    res["sha256"] = h.hexdigest()

    # --- metadata
    try:
        ex = exiftool().read(path)
    except Exception:
        ex = {}
    res["make"] = _clean(ex.get("Make"))
    res["model"] = _clean(ex.get("Model"))
    res["software"] = _clean(ex.get("Software"))
    res["taken_at"] = parse_exif_date(ex.get("DateTimeOriginal")) or parse_exif_date(ex.get("CreateDate"))
    res["has_gps"] = 1 if ex.get("GPSLatitude") not in (None, "", 0) else 0
    res["lat"], res["lon"] = gps_of(ex)
    try:
        res["orientation"] = int(ex.get("Orientation") or 1)
    except (TypeError, ValueError):
        res["orientation"] = 1

    # --- decode + integrity
    dec = decode_and_check(path, size, bool(res["make"] or res["model"]), gray_min_fraction)
    res.update(dec["fields"])
    if dec["rgb"] is None:
        return res
    rgb, arr, img = dec["rgb"], dec["arr"], dec["img"]
    if res["format"] == "JPEG":
        res["jpeg_quality"] = jpeg_quality(img)
    res["bpp"] = round(size * 8 / max(1, (res["width"] or 1) * (res["height"] or 1)), 3)
    work = Image.fromarray(arr)

    gray_raw = cv2.cvtColor(arr, cv2.COLOR_RGB2GRAY)
    hh = gray_raw.shape[0]
    res["rh25"] = dhash(gray_raw[: max(8, hh // 4)])
    res["rh50"] = dhash(gray_raw[: max(8, hh // 2)])
    res["rh75"] = dhash(gray_raw[: max(8, hh * 3 // 4)])

    # oriented copy for perceptual hash, sharpness, thumbnail
    oriented = orient(work, res["orientation"])
    g = cv2.cvtColor(np.asarray(oriented), cv2.COLOR_RGB2GRAY)
    res["phash"] = phash(g)
    res["dhash"] = dhash(g)
    res["sharpness"] = round(sharpness(g), 2)
    res.update(quality_stats(g))

    # thumbnail from the (possibly draft-decoded) full image
    try:
        t = orient(rgb, res["orientation"])
        w, hgt = t.size
        scale = THUMB_HEIGHT / hgt
        tw = min(THUMB_MAX_WIDTH, max(1, int(w * scale)))
        th = max(1, int(hgt * (tw / w)))
        if scale < 1:
            t = t.resize((tw, th), Image.Resampling.LANCZOS)
        rel = thumb_relpath(res["sha256"])
        out = Path(thumbs_dir) / rel
        out.parent.mkdir(parents=True, exist_ok=True)
        if not out.exists() or not thumb_ok(out):     # a defective cached file is written again
            tmp = out.with_suffix(f".tmp{os.getpid()}")
            t.save(tmp, "WEBP", quality=76, method=4)
            os.replace(tmp, out)
        res["thumb"] = rel
    except Exception as e:
        res["thumb"] = None
        res["error"] = f"thumbnail: {e}"[:300]
    return res


def save_thumb(img: Image.Image, thumbs_dir: str, sha: str) -> str:
    """Write the grid thumbnail of an already decoded picture (e.g. the poster frame of a video)."""
    t = img.convert("RGB")
    w, hgt = t.size
    scale = THUMB_HEIGHT / hgt
    tw = min(THUMB_MAX_WIDTH, max(1, int(w * scale)))
    th = max(1, int(hgt * (tw / w)))
    if scale < 1:
        t = t.resize((tw, th), Image.Resampling.LANCZOS)
    rel = thumb_relpath(sha)
    out = Path(thumbs_dir) / rel
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(f".tmp{os.getpid()}{threading.get_ident()}")
    t.save(tmp, "WEBP", quality=76, method=4)
    if not thumb_ok(tmp):
        tmp.unlink(missing_ok=True)
        raise ValueError("thumbnail could not be written")
    os.replace(tmp, out)
    return rel


def thumb_ok(path) -> bool:
    """A written thumbnail must decode completely and have a sensible size."""
    try:
        with Image.open(path) as im:
            im.load()
            return im.width >= 8 and im.height >= 8
    except Exception:
        return False


def write_thumb(src: str, thumbs_dir: str, sha: str, orientation: int | None = None) -> str:
    """(Re)write the grid thumbnail of a file, overwriting a cached one (after replace / undo).

    Always rendered from the image data of the original (JPEG draft mode only decodes the
    full image at a reduced DCT scale; the small preview embedded in EXIF is never used).
    The result is verified; a defective file is written again without draft mode."""
    from . import video
    if video.is_video(src):
        return save_thumb(video.poster(src), thumbs_dir, sha)
    rel = thumb_relpath(sha)
    out = Path(thumbs_dir) / rel
    out.parent.mkdir(parents=True, exist_ok=True)
    for draft in (True, False):
        ImageFile.LOAD_TRUNCATED_IMAGES = True
        try:
            with Image.open(src) as img:
                if draft and img.format == "JPEG":
                    img.draft("RGB", (THUMB_MAX_WIDTH * 2, THUMB_HEIGHT * 2))
                t = orient(img.convert("RGB"), orientation)
            w, hgt = t.size
            scale = THUMB_HEIGHT / hgt
            tw = min(THUMB_MAX_WIDTH, max(1, int(w * scale)))
            th = max(1, int(hgt * (tw / w)))
            if scale < 1:
                t = t.resize((tw, th), Image.Resampling.LANCZOS)
            tmp = out.with_suffix(f".tmp{os.getpid()}")
            t.save(tmp, "WEBP", quality=76, method=4)
            if thumb_ok(tmp):
                os.replace(tmp, out)
                return rel
            tmp.unlink(missing_ok=True)
        finally:
            ImageFile.LOAD_TRUNCATED_IMAGES = False
    raise ValueError("thumbnail could not be written")


def render_preview(src: str, dst: str, max_side: int = 2048) -> None:
    """Large preview (lightbox) as WebP, honours EXIF orientation. Videos: the poster frame."""
    from . import video
    if video.is_video(src):
        img = video.poster(src, max_side)
        Path(dst).parent.mkdir(parents=True, exist_ok=True)
        tmp = dst + f".tmp{os.getpid()}{threading.get_ident()}"
        img.save(tmp, "WEBP", quality=85, method=4)
        os.replace(tmp, dst)
        return
    ImageFile.LOAD_TRUNCATED_IMAGES = True
    try:
        img = Image.open(src)
        if img.format == "JPEG":
            img.draft("RGB", (max_side, max_side))
        img = ImageOps.exif_transpose(img).convert("RGB")
        img.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
        Path(dst).parent.mkdir(parents=True, exist_ok=True)
        tmp = dst + f".tmp{os.getpid()}{threading.get_ident()}"
        img.save(tmp, "WEBP", quality=85, method=4)
        os.replace(tmp, dst)
    finally:
        ImageFile.LOAD_TRUNCATED_IMAGES = False


def render_full_jpeg(src: str) -> bytes:
    """Full resolution JPEG for formats browsers can't show (HEIC)."""
    ImageFile.LOAD_TRUNCATED_IMAGES = True
    try:
        img = ImageOps.exif_transpose(Image.open(src)).convert("RGB")
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=92)
        return buf.getvalue()
    finally:
        ImageFile.LOAD_TRUNCATED_IMAGES = False
