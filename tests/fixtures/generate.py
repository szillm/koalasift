#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Generate the synthetic test library for KoalaSift (no real photos, fully reproducible).

  python generate.py <out_dir> [--layout nextcloud|folder] [--names de|en] [--cache DIR] [--meta DIR]

Every picture is painted from fixed seeds (landscapes, party rooms, quote pictures,
screenshots, whiteboards ...). Faces come from a handful of public-domain portraits
(official NASA astronaut portraits, see README.md) that are downloaded at generation time
(pinned URL + SHA-256, cached in --cache) and composited into scenes, so the face
recognition groups them into persons. No binary image is part of the repository.

Layout "nextcloud" writes everything below <out>/testuser/files/, layout "folder"
directly below <out>. Next to the library (in --meta, default <out>) two JSON files are
written:

  regression.json  list of {path, expect, replacement, note, kind} for the Regression
                   folder (same schema as the former private regression set; paths are
                   relative to <out>, i.e. they include the testuser/files prefix)
  manifest.json    what every generated file is meant to be (integrity, duplicates,
                   replacements, faces, categories) - read by check_library.py

Run it inside the KoalaSift image (Pillow, pillow-heif, numpy and OpenCV are there), e.g.:

  docker run --rm --user "$(id -u):$(id -g)" --entrypoint python \\
      -v "$PWD/tests:/tests:ro" -v "$PWD/data/synth:/out" \\
      koalasift:local /tests/fixtures/generate.py /out/root --meta /out --cache /out/cache

The output is byte-identical for every run with the same versions of Pillow/libjpeg.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import io
import json
import math
import os
import random
import shutil
import struct
import subprocess
import sys
import time
import urllib.request
import zlib

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

try:
    import pillow_heif

    pillow_heif.register_heif_opener()
except Exception:  # pragma: no cover - HEIC is skipped without pillow-heif
    pillow_heif = None

# --------------------------------------------------------------------------- face sources
# Public-domain portraits (works of NASA, a US government agency). Face boxes are
# normalised (x1, y1, x2, y2) in the original image, measured once with the SCRFD detector.
FACES = {
    "p1": {"url": "https://raw.githubusercontent.com/scikit-image/scikit-image/v0.24.0/skimage/data/astronaut.png",
           "sha256": "88431cd9653ccd539741b555fb0a46b61558b301d4110412b5bc28b5e3ea6cb5",
           "file": "astronaut.png", "box": (0.353, 0.116, 0.528, 0.350)},
    "p2": {"url": "https://upload.wikimedia.org/wikipedia/commons/0/0c/Chris_Hadfield_2011.jpg",
           "sha256": "4da103b6840ce1fb380a91637074cca5fdcf800ebebf2656bf14c29f3f21f3cd",
           "file": "Chris_Hadfield_2011.jpg", "box": (0.415, 0.124, 0.582, 0.308)},
    "p3": {"url": "https://upload.wikimedia.org/wikipedia/commons/e/e8/Ellen_Ochoa.jpg",
           "sha256": "fad48e8e3d1a7e38fa328c2059040fcde95b0cc4b9f6647f48a91274bf8e7928",
           "file": "Ellen_Ochoa.jpg", "box": (0.424, 0.203, 0.576, 0.385)},
    "p4": {"url": "https://upload.wikimedia.org/wikipedia/commons/5/55/Mae_Carol_Jemison.jpg",
           "sha256": "7f9c8203cbf9e1304e30eedc2577d245818790f74cb817c45b17fecf7f188776",
           "file": "Mae_Carol_Jemison.jpg", "box": (0.499, 0.144, 0.665, 0.331)},
    "p5": {"url": "https://upload.wikimedia.org/wikipedia/commons/0/0c/Sally_Ride_%281984%29.jpg",
           "sha256": "ea25b741c25978a84efbd5c0c333c61e59486768178799c7f32b05d07e851cef",
           "file": "Sally_Ride_1984.jpg", "box": (0.394, 0.214, 0.644, 0.477)},
}
# Public-domain background photos (NASA Kennedy Space Center "Creative Photography",
# images.nasa.gov, 1920 px derivatives): landscapes, beaches, sky, wildlife - no people.
# Pictures are random crops of these, flipped and colour-shifted, so they look like photos
# to CLIP (painted landscapes were taken for screenshots/clip art).
NASA = "https://images-assets.nasa.gov/image/{0}/{0}~large.jpg"
PHOTOS = {
    "pines": ("KSC-20160325-PH-JBS02_0001", "41d61fdab656cbcb503ed452a3ecd9c519b42a37be3009f46e543780837e4154", "day"),
    "dusk": ("KSC-20190302-PH_JBS01_0011", "190106460a42ba11451a5e94a33374db623dbd3a92c47637cde9f4f8b0854558", "night"),
    "sunrise": ("KSC-20200715-PH-JBS01_0016", "fdbb9ca0b2ffcc55cc9755c4a2b862c966a9d7267141fbe9e768fc34ffed296a", "day"),
    "clouds": ("KSC-20200725-PH-JBS01_0003", "7faa0d1d5b2943930bc2e565e86231599beb7e7ced60d3f70867a51af4277fe1", "day"),
    "storm": ("KSC-20200728-PH-JBS02_0002", "4b1e37fb99bc23395866063aae2370892b031c481a8e8cb84627bc2a9ccca169", "day"),
    "lighthouse": ("KSC-20201013-PH-JBS02_0006", "4e8364adb71a59842c1cb75be05a79cf81a5dc9ff94e152d768ef7c0fa65688a", "day"),
    "seaside": ("KSC-20201028-PH-JBS02_0011", "85b5d28c655e6ba97b65f13d8dbcb5439d4e53b6323a9d07aef278e46b17243e", "day"),
    "egret": ("KSC-20210108-PH-JBS01_0032", "c81e3677f3f34ee36693e4fbd666115a8563bd2ab868576ca7001c39ebc28a7d", "day"),
    "coyote": ("KSC-20210204-PH-FMX01_0019", "6768d5461b361a0d49ac9958a102d1936687d97106c537a431c5c987dcc3f122", "day"),
    "fog": ("KSC-20210315-PH-JBS01_0013", "2ac5066259d178acab43fd545fe7f8d890c5f0ec8fbb592d3247c88fc4275f1b", "day"),
    "crane": ("KSC-20210324-PH-JBS02_0012", "3dc16d679fbbea35ead42a87ab3cbe4682c61cb075793439a7de23779dab257f", "day"),
    "nightsky": ("KSC-20240130-PH-GEB02_0001", "95cef1bf47e050074664c2d74ff4de9adc4184439dc112750c66227d23b0f4c8", "night"),
}
PHOTO_IMG: dict[str, Image.Image] = {}
USER_AGENT = "KoalaSift-test-fixtures/1.0 (synthetic test library generator)"


def fetch(url: str, sha256: str, path: str) -> None:
    """Download url to path once (cache) and verify the pinned SHA-256."""
    if os.path.exists(path) and _sha(path) == sha256:
        return
    print(f"download {url}", flush=True)
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=120) as r:
        data = r.read()
    if hashlib.sha256(data).hexdigest() != sha256:
        sys.exit(f"SHA-256 mismatch for {url} - refusing to use it")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".part", "wb") as f:
        f.write(data)
    os.replace(path + ".part", path)


def load_photos(cache: str) -> None:
    for name, (nid, sha, _kind) in PHOTOS.items():
        path = os.path.join(cache, nid + ".jpg")
        fetch(NASA.format(nid), sha, path)
        with Image.open(path) as im:
            PHOTO_IMG[name] = im.convert("RGB")

PHONE = ("KoalaSift", "Synth Phone 7")
CAMERA = ("KoalaSift", "Synth Camera X2")
# GPS positions on the open Atlantic: valid coordinates that point to nobody's home
GPS_BASE = (46.5, -31.0)


# --------------------------------------------------------------------------- helpers
def rng_for(*key) -> random.Random:
    return random.Random(zlib.crc32("/".join(map(str, key)).encode()))


def np_rng(*key) -> np.random.Generator:
    return np.random.default_rng(zlib.crc32("/".join(map(str, key)).encode()))


def lerp(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def value_noise(nrng: np.random.Generator, h: int, w: int, scales=(4, 8, 16, 32, 64)) -> np.ndarray:
    """Fractal value noise in [0, 1]: sum of up-scaled random grids (s cells on the long side)."""
    out = np.zeros((h, w), np.float32)
    amp = 1.0
    for s in scales:
        gw = max(2, round(s * w / max(h, w)) + 1)
        gh = max(2, round(s * h / max(h, w)) + 1)
        g = nrng.random((gh, gw)).astype(np.float32)
        out += amp * np.asarray(Image.fromarray(g, "F").resize((w, h), Image.BICUBIC))
        amp *= 0.55
    out -= out.min()
    return out / max(1e-6, float(out.max()))


def photo_finish(im: Image.Image, key, noise=5.0, blur=0.7, vignette=0.25, gain=1.0) -> Image.Image:
    """Sensor noise, a little lens blur and vignetting: makes paintings look like photos and
    keeps neighbouring rows from being identical (no false 'flat bottom block')."""
    w, h = im.size
    if blur:
        im = im.filter(ImageFilter.GaussianBlur(blur))
    a = np.asarray(im, np.float32) * gain
    if vignette:
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
        r = ((xx - w / 2) / (w / 2)) ** 2 + ((yy - h / 2) / (h / 2)) ** 2
        a *= (1 - vignette * np.clip(r / 2, 0, 1))[..., None]
    if noise:
        a += np_rng("noise", *key).normal(0, noise, a.shape).astype(np.float32)
    return Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))


def font(size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.load_default(size)


def wrap(draw: ImageDraw.ImageDraw, text: str, fnt, width: int) -> list[str]:
    lines, cur = [], ""
    for word in text.split():
        t = (cur + " " + word).strip()
        if draw.textlength(t, font=fnt) <= width or not cur:
            cur = t
        else:
            lines.append(cur)
            cur = word
    if cur:
        lines.append(cur)
    return lines


def text_block(draw, text, fnt, box, fill, align="center", stroke=0, stroke_fill=None, spacing=1.25):
    l, t, r, b = box
    lines = wrap(draw, text, fnt, r - l)
    lh = int(fnt.size * spacing)
    y = t + max(0, ((b - t) - lh * len(lines)) // 2)
    for ln in lines:
        tw = draw.textlength(ln, font=fnt)
        x = l + ((r - l - tw) / 2 if align == "center" else 0)
        draw.text((x, y), ln, font=fnt, fill=fill, stroke_width=stroke, stroke_fill=stroke_fill)
        y += lh


# --------------------------------------------------------------------------- EXIF / saving
def _dms(v: float):
    v = abs(v)
    d = int(v)
    m = int((v - d) * 60)
    s = round(((v - d) * 60 - m) * 60, 2)
    return (float(d), float(m), s)


def exif_bytes(when: dt.datetime | None, camera=None, gps=None, software=None) -> bytes:
    ex = Image.Exif()
    if camera:
        ex[0x010F], ex[0x0110] = camera
    ex[0x0112] = 1
    if software:
        ex[0x0131] = software
    if when:
        ex[0x0132] = when.strftime("%Y:%m:%d %H:%M:%S")
        sub = ex.get_ifd(0x8769)
        sub[0x9003] = when.strftime("%Y:%m:%d %H:%M:%S")
        sub[0x9004] = when.strftime("%Y:%m:%d %H:%M:%S")
    if gps:
        g = ex.get_ifd(0x8825)
        g[1] = "N" if gps[0] >= 0 else "S"
        g[2] = _dms(gps[0])
        g[3] = "E" if gps[1] >= 0 else "W"
        g[4] = _dms(gps[1])
    return ex.tobytes()


def gps_for(key) -> tuple[float, float]:
    r = rng_for("gps", *key)
    return GPS_BASE[0] + r.uniform(-1.5, 1.5), GPS_BASE[1] + r.uniform(-2.0, 2.0)


def set_time(path: str, when: dt.datetime) -> None:
    t = when.replace(tzinfo=dt.timezone.utc).timestamp()
    os.utime(path, (t, t))


def ensure_dir(path: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)


def save_jpeg(im: Image.Image, path: str, when: dt.datetime, camera=None, q=90, gps=None,
              exif=True, software=None, subsampling=None) -> None:
    ensure_dir(path)
    kw = {"quality": q, "optimize": False}
    if subsampling is not None:
        kw["subsampling"] = subsampling
    if exif:
        kw["exif"] = exif_bytes(when, camera, gps, software)
    im.convert("RGB").save(path, "JPEG", **kw)
    set_time(path, when)


def jpeg_bytes(im: Image.Image, when=None, camera=None, q=90, gps=None, exif=True) -> bytes:
    buf = io.BytesIO()
    kw = {"quality": q}
    if exif:
        kw["exif"] = exif_bytes(when, camera, gps)
    im.convert("RGB").save(buf, "JPEG", **kw)
    return buf.getvalue()


def write(path: str, data: bytes, when: dt.datetime) -> None:
    ensure_dir(path)
    with open(path, "wb") as f:
        f.write(data)
    set_time(path, when)


def copy(src: str, dst: str) -> None:
    ensure_dir(dst)
    with open(src, "rb") as a, open(dst, "wb") as b:
        b.write(a.read())
    st = os.stat(src)
    os.utime(dst, (st.st_atime, st.st_mtime))


def whatsapp(im: Image.Image, long_edge: int = 1600) -> Image.Image:
    w, h = im.size
    s = long_edge / max(w, h)
    return im.convert("RGB").resize((round(w * s), round(h * s)), Image.LANCZOS)


def tiny_mov(seconds: int = 3) -> bytes:
    """A small, structurally valid QuickTime file (ftyp + moov/mvhd + mdat), no real video."""
    ftyp = struct.pack(">I4s4sI4s", 20, b"ftyp", b"qt  ", 0x200, b"qt  ")
    matrix = struct.pack(">9I", 0x10000, 0, 0, 0, 0x10000, 0, 0, 0, 0x40000000)
    mvhd_body = struct.pack(">I I I I I I H 10s", 0, 0, 0, 600, 600 * seconds, 0x10000, 0x100, b"\0" * 10) \
        + matrix + b"\0" * 24 + struct.pack(">I", 1)
    mvhd = struct.pack(">I4s", 8 + len(mvhd_body), b"mvhd") + mvhd_body
    moov = struct.pack(">I4s", 8 + len(mvhd), b"moov") + mvhd
    payload = b"KoalaSift synthetic live photo partner " * 8
    mdat = struct.pack(">I4s", 8 + len(payload), b"mdat") + payload
    return ftyp + moov + mdat


# --------------------------------------------------------------------------- videos (ffmpeg)
# Frames are painted in Python and piped into ffmpeg (libx264, one thread, bit-exact flags),
# so every run writes the same bytes. Tiny sizes keep the library small.
X264 = ["-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", "-threads", "1",
        "-x264-params", "threads=1:sliced-threads=0", "-g", "30"]
BITEXACT = ["-fflags", "+bitexact", "-flags:v", "+bitexact", "-map_metadata", "-1", "-movflags", "+faststart"]


def have_ffmpeg() -> bool:
    return shutil.which("ffmpeg") is not None


def encode_video(path: str, frames: list[np.ndarray], fps: int, when: dt.datetime | None, crf: int = 26,
                 rotate: int = 0, size: tuple[int, int] | None = None) -> None:
    """frames: list of HxWx3 uint8 arrays (all the same size). when -> creation_time tag."""
    h, w = frames[0].shape[:2]
    cmd = ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}", "-r", str(fps),
           "-i", "-", *X264, "-crf", str(crf), *BITEXACT]
    if size:
        cmd += ["-vf", f"scale={size[0]}:{size[1]}:flags=bicubic"]
    if when:
        cmd += ["-metadata", f"creation_time={when:%Y-%m-%dT%H:%M:%S}.000000Z"]
    ensure_dir(path)
    out = path[:-4] + ".norot.mp4" if rotate else path
    subprocess.run([*cmd, out], input=b"".join(f.tobytes() for f in frames), check=True)
    if rotate:  # ffmpeg 5 keeps a rotation tag only when remuxing (stream copy)
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", out, "-c", "copy", "-fflags", "+bitexact", "-movflags", "+faststart",
                        "-metadata:s:v:0", f"rotate={rotate}", path], check=True)
        os.remove(out)


def reencode_video(src: str, dst: str, size: tuple[int, int], crf: int = 34) -> None:
    """Smaller, more compressed copy without metadata (like a forwarded WhatsApp clip)."""
    ensure_dir(dst)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", src, "-vf", f"scale={size[0]}:{size[1]}:flags=bicubic",
                    *X264, "-crf", str(crf), *BITEXACT, dst], check=True)


def pan_frames(img: Image.Image, w: int, h: int, n: int) -> list[np.ndarray]:
    """A slow horizontal pan over a wider picture (n frames of w x h)."""
    a = np.asarray(img.convert("RGB").resize((w * 2, h), Image.LANCZOS))
    return [np.ascontiguousarray(a[:, round(k * w / max(1, n - 1)):round(k * w / max(1, n - 1)) + w]) for k in range(n)]


def scroll_frames(img: Image.Image, w: int, h: int, n: int) -> list[np.ndarray]:
    """A vertical scroll through a tall picture (screen recording)."""
    s = w / img.width
    a = np.asarray(img.convert("RGB").resize((w, round(img.height * s)), Image.LANCZOS))
    span = a.shape[0] - h
    return [np.ascontiguousarray(a[round(k * span / max(1, n - 1)):round(k * span / max(1, n - 1)) + h]) for k in range(n)]


# --------------------------------------------------------------------------- painted scenes
PALETTES = {
    "day": ((70, 130, 210), (190, 220, 245), (120, 140, 170), (60, 100, 80), (80, 140, 60), (255, 240, 180)),
    "dusk": ((60, 40, 110), (250, 150, 90), (110, 70, 110), (60, 40, 70), (70, 80, 45), (255, 200, 120)),
    "fog": ((170, 175, 180), (220, 222, 225), (150, 155, 160), (120, 125, 130), (110, 120, 110), (245, 245, 245)),
    "autumn": ((90, 140, 200), (210, 225, 240), (140, 120, 110), (110, 80, 50), (150, 110, 50), (255, 235, 190)),
    "night": ((8, 10, 24), (24, 32, 60), (20, 24, 36), (14, 16, 22), (14, 18, 16), (235, 235, 255)),
}


def _ridge(r: random.Random, w, base, amp, rough):
    pts, y = [], base
    for x in range(0, w + 40, 40):
        y += r.uniform(-rough, rough)
        y = min(max(y, base - amp), base + amp)
        pts.append((x, y))
    return pts


NATURE = ("pines", "sunrise", "lighthouse", "seaside", "egret", "coyote", "fog")


def landscape(seed, w=1600, h=1200, palette=None, variant=0, finish=True) -> Image.Image:
    """A 'photo': a crop of one of the public-domain background photos, flipped and
    colour-shifted (deterministic per seed). palette='night' picks a night picture,
    palette='nature' one without buildings."""
    r = rng_for("photo", seed, variant)
    if palette == "nature":
        pool = list(NATURE)
    else:
        pool = [n for n, v in PHOTOS.items() if (v[2] == "night") == (palette == "night")]
    name = pool[seed % len(pool)]
    src = PHOTO_IMG[name]
    k = seed // len(pool)
    sw, sh = src.size
    a = w / h
    scale = (0.97, 0.82, 0.7, 0.9, 0.76, 0.64)[k % 6] * r.uniform(0.96, 1.0)
    cw = min(sw, sh * a) * scale
    ch = cw / a
    x0 = r.uniform(0, sw - cw)
    y0 = r.uniform(0, sh - ch)
    im = src.crop((round(x0), round(y0), round(x0 + cw), round(y0 + ch))).resize((w, h), Image.LANCZOS)
    if (k // 6 + seed) % 2:
        im = ImageOps.mirror(im)
    gain = r.uniform(0.85, 1.12)
    tint = np.array([r.uniform(0.92, 1.08), 1.0, r.uniform(0.92, 1.08)], np.float32) * gain
    im = Image.fromarray(np.clip(np.asarray(im, np.float32) * tint, 0, 255).astype(np.uint8))
    if not finish:
        return im
    return photo_finish(im, ("photo", seed, variant), noise=2.5, blur=0.3, vignette=0.1)


def painted_landscape(seed, w=1600, h=1200, palette=None, variant=0, finish=True) -> Image.Image:
    """Painted landscape with textured sky, mountains, ground, trees (photo-like finish).
    variant != 0 keeps sky, mountains and palette but moves trees/lake/sun (a different
    picture of the same place)."""
    r = rng_for("land", seed)
    pal = palette or r.choice(["day", "day", "dusk", "fog", "autumn"])
    top, bottom, far, near, ground, sun = PALETTES[pal]
    horizon = int(h * r.uniform(0.5, 0.66))
    yy = np.linspace(0, 1, horizon, dtype=np.float32)[:, None, None]
    sky = np.array(top, np.float32) * (1 - yy) + np.array(bottom, np.float32) * yy
    sky = np.repeat(sky, w, axis=1)
    if pal not in ("night",):
        clouds = value_noise(np_rng("clouds", seed), horizon, w, (3, 6, 12, 24))
        cl = np.clip((clouds - 0.55) * 2.5, 0, 1)[..., None]
        sky = sky * (1 - 0.6 * cl) + 245 * 0.6 * cl
    img = np.zeros((h, w, 3), np.float32)
    img[:horizon] = sky
    gy = np.linspace(0, 1, h - horizon, dtype=np.float32)[:, None, None]
    g = np.array(ground, np.float32) * (1 - 0.5 * gy)
    tex = value_noise(np_rng("ground", seed), h - horizon, w, (8, 16, 48, 128, 256))[..., None]
    img[horizon:] = g * (0.75 + 0.5 * tex)
    im = Image.fromarray(np.clip(img, 0, 255).astype(np.uint8))
    d = ImageDraw.Draw(im)
    rv = rng_for("land-var", seed, variant)
    rad = int(min(w, h) * r.uniform(0.035, 0.07))
    sx, sy = rv.randint(rad, w - rad), rv.randint(rad, max(rad + 1, int(horizon * 0.5)))
    d.ellipse([sx - rad, sy - rad, sx + rad, sy + rad], fill=sun)
    for col, base, amp, rough in ((far, horizon - h * 0.17, h * 0.12, h * 0.05),
                                  (near, horizon - h * 0.05, h * 0.08, h * 0.04)):
        pts = _ridge(r, w, base, amp, rough)
        d.polygon(pts + [(w, horizon + 2), (0, horizon + 2)], fill=col)
    if rv.random() < 0.5:   # a lake
        ly = horizon + int((h - horizon) * rv.uniform(0.1, 0.3))
        d.ellipse([rv.randint(-w // 4, w // 4), ly, rv.randint(w // 2, w + w // 4), ly + int((h - horizon) * 0.35)],
                  fill=lerp(bottom, top, 0.45))
    for _ in range(rv.randint(5, 16)):   # trees
        tx = rv.randint(0, w)
        ty = rv.randint(horizon, h)
        th = int((ty - horizon + 40) * rv.uniform(0.4, 0.9))
        tw = max(4, th // 3)
        d.polygon([(tx, ty - th), (tx - tw, ty), (tx + tw, ty)], fill=lerp(near, (10, 40, 20), rv.uniform(0.4, 0.8)))
        d.rectangle([tx - tw // 8, ty, tx + tw // 8, ty + th // 8], fill=(60, 40, 25))
    if pal == "night":     # a few lights
        for _ in range(rv.randint(6, 20)):
            lx, ly = rv.randint(0, w), rv.randint(horizon - int(h * 0.05), h)
            rr = rv.randint(2, 6)
            d.ellipse([lx - rr, ly - rr, lx + rr, ly + rr], fill=(255, 220, 150))
    if not finish:
        return im
    return photo_finish(im, ("land", seed, variant), noise=4.0 if pal != "night" else 3.0, blur=0.8)


def dark_photo(seed, w=1600, h=1200) -> Image.Image:
    """Very dark night photo (must not look like a grey/black damage block). The level
    stays above 0 so the sensor noise is not clipped away."""
    im = landscape(seed, w, h, palette="night", finish=False)
    a = np.asarray(im, np.float32) * 0.45 + 10
    a += np_rng("dark", seed).normal(0, 3.5, a.shape)
    return Image.fromarray(np.clip(a, 0, 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(0.5))


def room(seed, w, h, outdoor=None) -> Image.Image:
    """Background for pictures with people: a background photo, out of focus as with a
    portrait lens (outdoor is accepted for compatibility; all backgrounds are outdoors)."""
    r = rng_for("room", seed)
    im = landscape(10_000 + seed, w, h, palette="nature", finish=False)
    return im.filter(ImageFilter.GaussianBlur(max(w, h) * r.uniform(0.002, 0.005)))


def painted_room(seed, w, h) -> Image.Image:
    """Painted party room (not used for photos any more: CLIP takes it for a greeting card)."""
    r = rng_for("room", seed)
    wall = r.choice([(214, 196, 170), (180, 196, 214), (225, 220, 205), (160, 120, 100), (120, 140, 120), (200, 170, 190)])
    floor_y = int(h * r.uniform(0.62, 0.8))
    a = np.zeros((h, w, 3), np.float32)
    yy = np.linspace(0.85, 1.05, floor_y, dtype=np.float32)[:, None, None]
    a[:floor_y] = np.array(wall, np.float32) * yy
    tex = value_noise(np_rng("wall", seed), floor_y, w, (4, 16, 64))[..., None]
    a[:floor_y] *= 0.9 + 0.2 * tex
    floor = np.array(r.choice([(120, 80, 50), (90, 70, 60), (150, 140, 130), (70, 60, 55)]), np.float32)
    ft = value_noise(np_rng("floor", seed), h - floor_y, w, (8, 32, 128))[..., None]
    a[floor_y:] = floor * (0.8 + 0.4 * ft)
    return Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))


# --------------------------------------------------------------------------- people
class Faces:
    def __init__(self, cache: str):
        self.cache = cache
        self.crops: dict[str, Image.Image] = {}

    def fetch(self) -> None:
        for pid, src in FACES.items():
            path = os.path.join(self.cache, src["file"])
            fetch(src["url"], src["sha256"], path)
            self.crops[pid] = self._crop(path, src["box"])

    @staticmethod
    def _crop(path: str, box) -> Image.Image:
        """Head and upper body (down to the lower edge of the portrait) as RGBA with soft
        edges: a narrow oval around the head and a widening torso, so little of the
        studio backdrop remains. Returned at a fixed scale: the face is 200 px high."""
        im = Image.open(path).convert("RGB")
        W, H = im.size
        x1, y1, x2, y2 = box[0] * W, box[1] * H, box[2] * W, box[3] * H
        fw, fh = x2 - x1, y2 - y1
        cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
        l, t = max(0, cx - 1.7 * fw), max(0, cy - 0.95 * fh)
        r, b = min(W, cx + 1.7 * fw), min(H, cy + 4.0 * fh)
        crop = im.crop((int(l), int(t), int(r), int(b)))
        s = 200 / fh
        crop = crop.resize((max(1, round(crop.width * s)), max(1, round(crop.height * s))), Image.LANCZOS)
        m = Image.new("L", crop.size, 0)
        md = ImageDraw.Draw(m)
        cw, ch = crop.size
        hx, hy = (cx - l) * s, (cy - t) * s             # face centre in the crop
        md.ellipse([hx - 150, hy - 185, hx + 150, hy + 150], fill=255)                  # head + hair
        md.polygon([(hx - 110, hy + 120), (hx + 110, hy + 120), (hx + 330, hy + 300),
                    (cw, ch), (0, ch), (hx - 330, hy + 300)], fill=255)                  # neck, shoulders
        m = m.filter(ImageFilter.GaussianBlur(14))
        crop.putalpha(m)
        crop.info["face"] = ((cx - l) * s, (cy - t) * s)      # face centre in the crop
        return crop

    def paste(self, canvas: Image.Image, pid: str, face_h: float, cx: float, cy: float, key,
              mirror=None, light=None) -> list[float]:
        """Paste person pid with a face height of face_h px, face centre at (cx, cy).
        Returns the normalised face box in the canvas."""
        r = rng_for("paste", *key)
        crop = self.crops[pid]
        fcx, fcy = crop.info["face"]
        s = face_h / 200
        im = crop.resize((max(1, round(crop.width * s)), max(1, round(crop.height * s))), Image.LANCZOS)
        if mirror if mirror is not None else r.random() < 0.5:
            im = ImageOps.mirror(im)
            fcx = crop.width - fcx
        ang = r.uniform(-6, 6)
        light = light if light is not None else r.uniform(0.75, 1.12)
        rgb, alpha = im.convert("RGB"), im.getchannel("A")
        tint = np.array([r.uniform(0.94, 1.06), 1.0, r.uniform(0.94, 1.06)], np.float32) * light
        rgb = Image.fromarray(np.clip(np.asarray(rgb, np.float32) * tint, 0, 255).astype(np.uint8))
        im = rgb.copy()
        im.putalpha(alpha)
        im = im.rotate(ang, resample=Image.BICUBIC, expand=False)
        x0, y0 = int(cx - fcx * s), int(cy - fcy * s)
        canvas.paste(im, (x0, y0), im)
        W, H = canvas.size
        hw = face_h * 0.42
        return [round(max(0, (cx - hw) / W), 4), round(max(0, (cy - face_h / 2) / H), 4),
                round(min(1, (cx + hw) / W), 4), round(min(1, (cy + face_h / 2) / H), 4)]


def _sha(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest()


def people_scene(fc: Faces, seed, w, h, persons: list[str], size=(0.13, 0.2), finish=True, outdoor=None):
    """A group picture: persons side by side in front of a room/garden. Returns (im, faces)."""
    r = rng_for("people", seed)
    im = room(seed, w, h, outdoor).convert("RGB")
    n = len(persons)
    faces = []
    slots = list(range(n))
    r.shuffle(slots)
    for k, pid in enumerate(persons):
        fh = h * r.uniform(*size)
        if n == 1:
            cx = w * r.uniform(0.3, 0.7)
        else:
            cx = w * (0.12 + 0.76 * (slots[k] + 0.5) / n) + r.uniform(-0.03, 0.03) * w
        crop = fc.crops[pid]
        below = (crop.height - crop.info["face"][1]) * fh / 200       # body below the face centre
        cy = max(h * r.uniform(0.3, 0.5), h - below + 2)              # bodies reach the lower edge
        box = fc.paste(im, pid, fh, cx, cy, ("people", seed, k))
        faces.append({"person": pid, "box": box})
    if finish:
        im = photo_finish(im, ("people", seed), noise=4.0, blur=0.9, vignette=0.2)
    return im, faces


def selfie(fc: Faces, seed, w, h, pid):
    r = rng_for("selfie", seed)
    im = room(seed + 777, w, h).convert("RGB").filter(ImageFilter.GaussianBlur(6))
    fh = h * r.uniform(0.28, 0.4)
    box = fc.paste(im, pid, fh, w * r.uniform(0.38, 0.62), h * r.uniform(0.38, 0.5), ("selfie", seed))
    return photo_finish(im, ("selfie", seed), noise=4.0, blur=0.7), [{"person": pid, "box": box}]


# --------------------------------------------------------------------------- graphics
NAMES = "de"          # --names: language of folder/file names and of painted texts


def L(de, en):
    """German (default, unchanged) or English variant of a name or painted text."""
    return en if NAMES == "en" else de


EN_DIRS = {"Fotos": "Photos", "Handy": "Phone", "Kaputt": "Broken", "Event": "Event", "Sicherung": "Backup",
           "Handy Kopie": "Phone copy", "OneDrive Event": "OneDrive Event", "Dropbox": "Dropbox", "Bilder": "Pictures",
           "Screenshots": "Screenshots", "Regression": "Regression", "Ersatz": "Replacements", "Heil": "Healthy",
           "Unsicher Test": "Unsure test", "Original": "Original", "Kopie": "Copy", "WhatsApp Test": "WhatsApp test",
           "Videos": "Videos", "Reisen": "Travels", "Portugal": "Portugal", "Kamera": "Camera",
           "WhatsApp": "WhatsApp", "Personenvideos": "People videos", "Videodubletten": "Video duplicates"}
EN_FILES = (("Foto ", "Photo "), ("Hintergrund ", "Background "), ("Logo Entwurf", "Logo draft"),
            ("Spruch ", "Quote "), ("Notizen", "Notes"), ("Dokument", "Document"), ("Flasche", "Bottle"),
            ("Nachtaufnahme", "Night shot"), ("Serie Foto ", "Series photo "), ("Urlaubsbild", "Holiday picture"))


def en_name(part: str) -> str:
    if part in EN_DIRS:
        return EN_DIRS[part]
    for de, en in EN_FILES:
        if part.startswith(de):
            return en + part[len(de):]
    return part


QUOTES_EN = [
    "Live every day like it's Friday.",
    "Coffee first. Then save the world.",
    "Laughing is free. Use it often.",
    "Tidiness is half of life. I live in the other half.",
    "Make today ridiculously amazing.",
    "Good morning! Start the day with a smile.",
    "Monday is just a day. A long one.",
    "Do more of what makes you happy.",
    "I'm not lazy, I'm in energy saving mode.",
    "Happy Birthday! All the best to you!",
    "Keep calm and drink tea.",
    "Friends are the family you choose.",
    "Life is short. Eat the cake.",
    "Good morning! Have a wonderful day.",
]
POSTS_EN = [
    "Who else opened the fridge and forgot what they wanted?",
    "My alarm clock and I decided to go separate ways today.",
    "Unpopular opinion: Pizza tastes better on day two.",
    "Quick poll: socks in bed, yes or no?",
    "Plot twist: the meeting could have been an email.",
]
QUOTES = [
    "Lebe jeden Tag, als wäre heute Freitag.",
    "Kaffee zuerst. Dann die Welt retten.",
    "Wer lacht, hat noch Reserven.",
    "Ordnung ist das halbe Leben. Ich lebe in der anderen Hälfte.",
    "Make today ridiculously amazing.",
    "Good morning! Start the day with a smile.",
    "Montag ist auch nur ein Tag. Ein langer.",
    "Do more of what makes you happy.",
    "Ich bin nicht faul, ich bin im Energiesparmodus.",
    "Happy Birthday! Alles Gute zum Geburtstag!",
    "Keep calm and drink tea.",
    "Freunde sind die Familie, die man sich aussucht.",
    "Life is short. Eat the cake.",
    "Guten Morgen! Einen schönen Tag wünsche ich dir.",
]
POSTS = [
    "Wer hat auch schon mal den Kühlschrank geöffnet und vergessen, was er wollte?",
    "Mein Wecker und ich haben heute beschlossen, getrennte Wege zu gehen.",
    "Unpopular opinion: Pizza tastes better on day two.",
    "Kurze Umfrage: Socken im Bett ja oder nein?",
    "Plot twist: the meeting could have been an email.",
]


def quote_picture(seed, w=1080, h=1080, text=None) -> Image.Image:
    r = rng_for("quote", seed)
    c1 = r.choice([(250, 220, 120), (120, 190, 230), (240, 150, 160), (150, 210, 150), (60, 60, 90), (245, 240, 230)])
    c2 = lerp(c1, (255, 255, 255) if sum(c1) < 400 else (0, 0, 0), 0.25)
    a = np.zeros((h, w, 3), np.float32)
    yy = np.linspace(0, 1, h, dtype=np.float32)[:, None, None]
    a[:] = np.array(c1, np.float32) * (1 - yy) + np.array(c2, np.float32) * yy   # vertical: rows differ
    im = Image.fromarray(a.astype(np.uint8))
    d = ImageDraw.Draw(im)
    fg = (255, 255, 255) if sum(c1) < 400 else (40, 30, 30)
    for _ in range(r.randint(3, 8)):     # decoration: hearts/flowers as circles
        x, y, s = r.randint(0, w), r.randint(0, h), r.randint(w // 40, w // 12)
        d.ellipse([x - s, y - s, x + s, y + s], fill=lerp(c1, (255, 255, 255), 0.4))
    text_block(d, text or L(QUOTES, QUOTES_EN)[seed % len(QUOTES)], font(int(w * r.uniform(0.07, 0.09))),
               (int(w * 0.08), int(h * 0.15), int(w * 0.92), int(h * 0.8)), fg)
    d.text((w * 0.5, h * 0.9), "* * *", font=font(int(w * 0.04)), fill=fg, anchor="mm")
    return im


def meme(seed, w=1200, h=900) -> Image.Image:
    """Image macro: a picture with big white captions with black outline at top and bottom."""
    r = rng_for("meme", seed)
    im = landscape(20_000 + seed, w, h, finish=True)
    d = ImageDraw.Draw(im)
    f = font(int(h * 0.11))
    tops = L(["WHEN THE WEEKEND", "WENN DER KAFFEE", "ME AFTER ONE", "NIEMAND:"],
             ["WHEN THE WEEKEND", "WHEN THE COFFEE", "ME AFTER ONE", "NOBODY:"])
    bots = L(["IS FINALLY HERE", "ENDLICH WIRKT", "GYM SESSION", "ICH UM 3 UHR NACHTS"],
             ["IS FINALLY HERE", "FINALLY KICKS IN", "GYM SESSION", "ME AT 3 AM"])
    k = r.randrange(len(tops))
    text_block(d, tops[k], f, (20, 10, w - 20, int(h * 0.25)), (255, 255, 255), stroke=6, stroke_fill=(0, 0, 0))
    text_block(d, bots[k], f, (20, int(h * 0.72), w - 20, h - 10), (255, 255, 255), stroke=6, stroke_fill=(0, 0, 0))
    return im


def text_post(seed, w=1080, h=1500, crop=False) -> Image.Image:
    """Screenshot of an anonymous text post app: coloured card with white text, vote arrows."""
    r = rng_for("post", seed)
    bg = r.choice([(255, 145, 50), (60, 170, 220), (140, 200, 80), (220, 70, 90), (160, 110, 210)])
    im = Image.new("RGB", (w, h), (245, 245, 245))
    d = ImageDraw.Draw(im)
    d.rectangle([0, 0, w, int(h * 0.06)], fill=lerp(bg, (0, 0, 0), 0.25))
    d.text((w * 0.04, h * 0.015), "12:34", font=font(int(h * 0.022)), fill=(255, 255, 255))
    card = (0, int(h * 0.08), w, int(h * 0.86))
    d.rectangle(card, fill=bg)
    text_block(d, r.choice(L(POSTS, POSTS_EN)), font(int(w * 0.065)), (int(w * 0.07), card[1] + 40, int(w * 0.82), card[3] - 120),
               (255, 255, 255), align="left")
    x = int(w * 0.9)
    d.polygon([(x, card[1] + h * 0.3), (x - 30, card[1] + h * 0.34), (x + 30, card[1] + h * 0.34)], fill=(255, 255, 255))
    d.text((x, card[1] + h * 0.37), str(r.randint(5, 400)), font=font(40), fill=(255, 255, 255), anchor="mm")
    d.polygon([(x, card[1] + h * 0.44), (x - 30, card[1] + h * 0.40), (x + 30, card[1] + h * 0.40)], fill=(255, 255, 255))
    d.text((w * 0.07, card[3] - 70), L("vor {} Min. · 2 km", "{} min ago · 2 km").format(r.randint(2, 50)), font=font(32), fill=(255, 255, 255))
    for i in range(3):     # tab bar with vertical structure (rows differ)
        cx = int(w * (0.2 + 0.3 * i))
        d.ellipse([cx - 28, int(h * 0.9), cx + 28, int(h * 0.9) + 56], outline=(120, 120, 120), width=5)
    if crop:
        im = im.crop((0, card[1], w, card[3]))
    return im


def screenshot(seed, w=1080, h=2340, kind="phone") -> Image.Image:
    r = rng_for("shot", seed)
    dark = r.random() < 0.3
    bg = (30, 32, 36) if dark else (250, 250, 250)
    fg = (220, 220, 220) if dark else (40, 40, 40)
    accent = r.choice([(33, 150, 243), (76, 175, 80), (233, 30, 99), (255, 152, 0), (0, 150, 136)])
    im = Image.new("RGB", (w, h), bg)
    d = ImageDraw.Draw(im)
    small = font(max(18, w // 40))
    if kind == "phone":
        d.rectangle([0, 0, w, int(h * 0.04)], fill=lerp(bg, accent, 0.2))
        d.text((30, int(h * 0.008)), f"{r.randint(7, 22)}:{r.randint(10, 59)}", font=small, fill=fg)
        d.rectangle([0, int(h * 0.04), w, int(h * 0.09)], fill=accent)
        d.text((40, int(h * 0.055)), r.choice(L(["Nachrichten", "Einstellungen", "Kalender", "Chat", "Wetter"],
                                                   ["Messages", "Settings", "Calendar", "Chat", "Weather"])),
               font=font(w // 20), fill=(255, 255, 255))
        y = int(h * 0.11)
        bubble = r.random() < 0.5
        while y < h * 0.86:
            if bubble:
                left = r.random() < 0.5
                bw = r.randint(int(w * 0.3), int(w * 0.7))
                bh = r.randint(70, 200)
                x0 = 30 if left else w - 30 - bw
                d.rounded_rectangle([x0, y, x0 + bw, y + bh], 24, fill=lerp(bg, accent, 0.35 if left else 0.6))
                text_block(d, r.choice(L(POSTS + QUOTES, POSTS_EN + QUOTES_EN)), small, (x0 + 20, y + 10, x0 + bw - 20, y + bh - 10), fg, align="left")
                y += bh + 30
            else:
                d.ellipse([40, y, 120, y + 80], fill=lerp(bg, accent, 0.5))
                d.text((150, y + 5), r.choice(L(["Sonnig, 21 °C", "Termin um 14:00", "Update verfügbar", "WLAN verbunden",
                                                 "Akku 54 %", "3 neue Nachrichten"],
                                                ["Sunny, 21 °C", "Meeting at 2 pm", "Update available", "Wi-Fi connected",
                                                 "Battery 54 %", "3 new messages"])), font=small, fill=fg)
                d.rounded_rectangle([150, y + 50, r.randint(400, w - 60), y + 70], 8, fill=lerp(bg, fg, 0.3))
                y += 130
        d.rectangle([0, int(h * 0.93), w, h], fill=lerp(bg, fg, 0.06))
        for i in range(4):
            cx = int(w * (0.125 + 0.25 * i))
            d.ellipse([cx - 26, int(h * 0.945), cx + 26, int(h * 0.945) + 52], outline=accent, width=5)
    else:   # desktop window
        d.rectangle([0, 0, w, 40], fill=(60, 60, 70))
        for i, c in enumerate([(240, 90, 80), (240, 190, 60), (90, 200, 90)]):
            d.ellipse([12 + 26 * i, 12, 28 + 26 * i, 28], fill=c)
        d.rectangle([0, 40, int(w * 0.18), h - 48], fill=lerp(bg, accent, 0.12))
        y = 70
        while y < h - 120:
            d.rounded_rectangle([int(w * 0.22), y, r.randint(int(w * 0.4), w - 40), y + 22], 6, fill=lerp(bg, fg, 0.5))
            y += r.choice([40, 40, 60, 120])
        d.rectangle([0, h - 48, w, h], fill=(40, 40, 50))
        for i in range(6):
            d.rounded_rectangle([20 + 56 * i, h - 42, 60 + 56 * i, h - 6], 8, fill=lerp((40, 40, 50), accent, 0.3 + 0.1 * i))
    return im


def whiteboard(seed, w=2000, h=1500) -> Image.Image:
    r = rng_for("board", seed)
    im = painted_room(seed + 5000, w, h).convert("RGB")
    d = ImageDraw.Draw(im)
    l, t, rr, b = int(w * r.uniform(0.06, 0.12)), int(h * 0.1), int(w * r.uniform(0.88, 0.94)), int(h * 0.8)
    d.rectangle([l - 14, t - 14, rr + 14, b + 14], fill=(170, 170, 175))
    board = np.zeros((b - t, rr - l, 3), np.float32)
    gx = np.linspace(0.88, 1.0, rr - l, dtype=np.float32)[None, :, None]
    gy = np.linspace(1.0, 0.92, b - t, dtype=np.float32)[:, None, None]
    board[:] = 243 * gx * gy
    im.paste(Image.fromarray(board.astype(np.uint8)), (l, t))
    d = ImageDraw.Draw(im)
    f = font(int(h * 0.045))
    y = t + 40
    lines = L(["Projektplan Q3", "1. Ideen sammeln", "2. Prototyp bauen", "3. Testen + Feedback",
               "-> Termin: Freitag", "Budget?  Team?  Raum?", "TODO: Angebote vergleichen"],
              ["Project plan Q3", "1. Collect ideas", "2. Build prototype", "3. Test + feedback",
               "-> Deadline: Friday", "Budget?  Team?  Room?", "TODO: compare offers"])
    r.shuffle(lines)
    for _ in range(r.randint(3, 6)):        # wiped marker traces
        x, yy = r.randint(l, rr - 300), r.randint(t, b - 60)
        d.line([x, yy, x + r.randint(150, 400), yy + r.randint(-20, 20)], fill=(222, 224, 226), width=r.randint(20, 40))
    for ln in lines[: r.randint(4, 7)]:
        col = r.choice([(20, 40, 140), (20, 20, 20), (160, 20, 20), (20, 110, 40)])
        layer = Image.new("L", (rr - l, int(f.size * 1.6)), 0)
        ImageDraw.Draw(layer).text((40 + r.randint(0, 80), 4), ln, font=f, fill=255, stroke_width=2, stroke_fill=255)
        layer = layer.rotate(r.uniform(-2.5, 2.5), resample=Image.BICUBIC)
        im.paste(Image.new("RGB", layer.size, col), (l, y), layer)
        y += int(f.size * 1.7)
    d = ImageDraw.Draw(im)
    d.rectangle([rr - 300, t + 50, rr - 60, t + 250], outline=(160, 20, 20), width=6)
    d.line([rr - 300, t + 280, rr - 120, b - 60], fill=(20, 40, 140), width=6)
    d.rectangle([l - 10, b + 14, rr + 10, b + 40], fill=(150, 150, 155))      # marker tray
    # slight perspective
    a = np.asarray(im)
    src = np.float32([[0, 0], [w, 0], [w, h], [0, h]])
    k = r.uniform(0.02, 0.05) * w
    dst = np.float32([[k, r.uniform(0, 0.03) * h], [w - k * 0.3, 0], [w, h], [0, h - r.uniform(0, 0.03) * h]])
    a = cv2.warpPerspective(a, cv2.getPerspectiveTransform(src, dst), (w, h), borderMode=cv2.BORDER_REPLICATE)
    return photo_finish(Image.fromarray(a), ("board", seed), noise=4.0, blur=1.0, vignette=0.3)


def paper(seed, w=1500, h=2000, handwritten=False) -> Image.Image:
    """A photographed page (document or handwritten notes) on a desk."""
    r = rng_for("paper", seed)
    desk = np.zeros((h, w, 3), np.float32)
    desk[:] = r.choice([(120, 90, 60), (90, 90, 95), (160, 130, 100)])
    desk *= (0.85 + 0.3 * value_noise(np_rng("desk", seed), h, w, (8, 32, 128)))[..., None]
    im = Image.fromarray(desk.astype(np.uint8))
    d = ImageDraw.Draw(im)
    l, t, rr, b = int(w * 0.1), int(h * 0.06), int(w * 0.9), int(h * 0.94)
    d.rectangle([l, t, rr, b], fill=(240, 238, 230) if handwritten else (246, 246, 244))
    y = t + 60
    if handwritten:
        for i in range(r.randint(10, 16)):
            d.line([l + 20, y + 40, rr - 20, y + 40], fill=(170, 190, 220), width=2)
            if r.random() < 0.85:
                txt = r.choice(L(["Milch, Brot, Eier", "Anrufen: Werkstatt", "Geschenk besorgen!", "Mo 18 Uhr Training",
                                  "Ideen: Garten, Urlaub", "nicht vergessen", "Rechnung bezahlen", "Liste für Samstag"],
                                 ["Milk, bread, eggs", "Call: garage", "Buy a present!", "Mon 6 pm training",
                                  "Ideas: garden, holiday", "don't forget", "Pay the bill", "List for Saturday"]))
                d.text((l + 40 + r.randint(0, 60), y), txt, font=font(44), fill=(30, 40, 120))
            y += 80
    else:
        d.text((l + 60, y), L("Rechnung Nr. 0000-TEST", "Invoice no. 0000-TEST"), font=font(56), fill=(20, 20, 20))
        y += 120
        for i in range(r.randint(16, 24)):
            lw = r.randint(int((rr - l) * 0.5), rr - l - 120)
            d.text((l + 60, y), "Lorem ipsum dolor sit amet, consetetur sadipscing"[: lw // 20], font=font(30), fill=(50, 50, 50))
            y += 52
        d.rectangle([rr - 420, y + 20, rr - 60, y + 90], outline=(20, 20, 20), width=3)
        d.text((rr - 400, y + 35), L("Summe 42,00 EUR", "Total EUR 42.00"), font=font(34), fill=(20, 20, 20))
    a = np.asarray(im)
    src = np.float32([[0, 0], [w, 0], [w, h], [0, h]])
    k = r.uniform(0.01, 0.04)
    dst = np.float32([[k * w, k * h], [w * (1 - k / 2), 0], [w, h], [0, h * (1 - k)]])
    a = cv2.warpPerspective(a, cv2.getPerspectiveTransform(src, dst), (w, h), borderMode=cv2.BORDER_REPLICATE)
    return photo_finish(Image.fromarray(a), ("paper", seed), noise=4.0, blur=0.9, vignette=0.35, gain=r.uniform(0.85, 1.0))


def bottle_photo(seed, w=1536, h=2048) -> Image.Image:
    """A photo of a bottle on a table in front of a blurred background (an ordinary photo:
    must not be taken for a graphic). The glass is shaded like a cylinder."""
    r = rng_for("bottle", seed)
    im = room(seed + 9000, w, h).convert("RGB")
    a = np.asarray(im, np.float32).copy()
    ty = int(h * 0.7)
    wood = value_noise(np_rng("table", seed), h - ty, w, (4, 16, 64, 256))
    grain = 0.85 + 0.3 * wood[..., None]
    a[ty:] = np.array((150, 105, 65), np.float32) * grain * np.linspace(0.8, 1.05, h - ty)[:, None, None]
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    cx = w * r.uniform(0.44, 0.56)
    bw = w * 0.13                                  # half width of the body
    base = ty + h * 0.06
    top = base - h * 0.42
    neck_w, neck_top = bw * 0.32, top - h * 0.17
    shoulder = np.clip((yy - (top - h * 0.06)) / (h * 0.06), 0, 1)
    half = np.where(yy >= top, bw, neck_w + (bw - neck_w) * shoulder)
    half = np.where(yy < top - h * 0.06, neck_w, half)
    inside = (np.abs(xx - cx) <= half) & (yy >= neck_top) & (yy <= base)
    u = np.clip((xx - cx) / np.maximum(half, 1), -1, 1)
    shade = 0.35 + 0.65 * np.sqrt(np.clip(1 - u * u, 0, 1))          # cylinder
    spec = np.exp(-((u + 0.45) / 0.08) ** 2) * 0.9                    # highlight
    glass = np.array((95, 45, 12), np.float32)
    col = glass[None, None, :] * shade[..., None] + 255 * spec[..., None]
    label = (yy > top + h * 0.12) & (yy < top + h * 0.28)
    col = np.where((label & inside)[..., None], np.array((232, 220, 190), np.float32) * shade[..., None], col)
    cap = inside & (yy < neck_top + h * 0.035)
    col = np.where(cap[..., None], np.array((190, 160, 60), np.float32) * shade[..., None], col)
    a = np.where(inside[..., None], col, a)
    # shadow on the table and a soft reflection
    sh = np.zeros((h, w), np.float32)
    sh[int(base):int(base + h * 0.03), int(cx - bw):int(cx + bw * 2.2)] = 0.45
    sh = cv2.GaussianBlur(sh, (0, 0), w * 0.02)
    a *= (1 - sh)[..., None]
    im = Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))
    d = ImageDraw.Draw(im)
    d.rectangle([cx - bw * 0.5, top + h * 0.17, cx + bw * 0.5, top + h * 0.19], fill=(120, 35, 25))
    return photo_finish(im.filter(ImageFilter.GaussianBlur(1.2)), ("bottle", seed), noise=4.0, blur=0.8, vignette=0.3)


# --------------------------------------------------------------------------- damage
def truncate(data: bytes, frac: float) -> bytes:
    return data[: int(len(data) * frac)]


def zero_pad(data: bytes, frac: float) -> bytes:
    cut = int(len(data) * frac)
    return data[:cut] + b"\x00" * (len(data) - cut)


def strip_eoi(data: bytes) -> bytes:
    assert data.endswith(b"\xff\xd9")
    return data[:-2]


def _scan_start(data: bytes) -> int:
    pos = 2
    while pos + 4 <= len(data):
        marker = data[pos + 1]
        seglen = int.from_bytes(data[pos + 2:pos + 4], "big")
        if marker == 0xDA:
            return pos + 2 + seglen
        pos += 2 + seglen
    raise ValueError("no SOS")


def corrupt_scan(data: bytes, at: float, key) -> bytes:
    """Bit rot inside the entropy-coded data: a stray restart marker where none belongs.
    libjpeg reports 'Corrupt JPEG data: premature end of data segment' and the picture
    breaks from there (the file keeps its size)."""
    pos = _scan_start(data) + int((len(data) - _scan_start(data)) * at)
    return data[:pos] + b"\xff\xd3" + data[pos + 2:]


def garble_scan(data: bytes, at: float, key, n: int = 32) -> bytes:
    """Worse bit rot: an invalid marker followed by garbage - the decoder gives up
    ('broken data stream'), only the part before it can be shown."""
    pos = _scan_start(data) + int((len(data) - _scan_start(data)) * at)
    r = rng_for("rot", *key)
    junk = bytes([0xFF, 0x7A]) + bytes(r.randrange(0, 255) for _ in range(n - 2))
    return data[:pos] + junk + data[pos + n:]


def break_header(data: bytes) -> bytes:
    """Undecodable: the start-of-image marker is lost; everything else stays byte-identical."""
    return b"\x00\x00" + data[2:]


def grey_bottom(im: Image.Image, frac: float) -> Image.Image:
    im = im.convert("RGB").copy()
    w, h = im.size
    im.paste((128, 128, 128), (0, int(h * (1 - frac)), w, h))
    return im


def repeat_last_row(im: Image.Image, frac: float) -> Image.Image:
    """Typical for some broken decodes: the last intact row is repeated to the bottom (stripes)."""
    a = np.asarray(im.convert("RGB")).copy()
    h = a.shape[0]
    y = int(h * (1 - frac))
    a[y:] = a[y - 1]
    return Image.fromarray(a)


# --------------------------------------------------------------------------- the library
class Library:
    def __init__(self, out: str, layout: str, cache: str):
        self.out = out
        self.prefix = "testuser/files" if layout == "nextcloud" else ""
        self.root = os.path.join(out, self.prefix) if self.prefix else out
        self.faces = Faces(cache)
        self.manifest: dict[str, dict] = {}
        self.regression: list[dict] = []

    def rel(self, *parts) -> str:
        if NAMES == "en":
            parts = tuple(en_name(p) for p in parts)
        return "/".join(p for p in (self.prefix, *parts) if p)

    def path(self, rel: str) -> str:
        return os.path.join(self.out, rel)

    def note(self, rel: str, **info) -> None:
        self.manifest.setdefault(rel, {"expect": "ok"}).update(info)

    # ------------------------------------------------------------------ build
    def build(self) -> None:
        self.faces.fetch()
        load_photos(self.faces.cache)
        self.handy()
        self.kaputt()
        self.event()
        self.onedrive()
        self.screenshots()
        self.dropbox()
        self.regression_set()
        self.unsure()
        self.whatsapp_test()
        self.videos()
        self.travels()
        self.face_videos()
        self.video_dupes()

    # ------------------------------------------------------------------ Fotos/Handy + Sicherung/Handy Kopie
    def handy(self) -> None:
        r = rng_for("handy")
        when = dt.datetime(2019, 4, 6, 9, 12, 5)
        self.handy_files = []
        persons = list(FACES)
        sizes = [(1600, 1200), (1600, 1200), (1920, 1080), (1200, 1600), (2016, 1512)]
        i = 0
        bursts = {6: 3, 15: 2, 27: 2}     # index -> number of shots
        while len(self.handy_files) < 40:
            when += dt.timedelta(days=r.randint(2, 30), minutes=r.randint(0, 600), seconds=r.randint(0, 59))
            w, h = sizes[i % len(sizes)]
            name = f"IMG_{when:%Y%m%d_%H%M%S}"
            faces = []
            if i % 7 == 3:
                im, faces = selfie(self.faces, 100 + i, w, h, persons[i % len(persons)])
            elif i % 11 == 5:
                im, faces = people_scene(self.faces, 100 + i, w, h, r.sample(persons, 2))
            else:
                im = landscape(100 + i, w, h)
            if i == 2 and pillow_heif is not None:          # one HEIC
                rel = self.rel("Fotos", "Handy", name + ".HEIC")
                ensure_dir(self.path(rel))
                im.save(self.path(rel), "HEIF", quality=80, exif=exif_bytes(when, PHONE, gps_for((rel,))))
                set_time(self.path(rel), when)
                self.note(rel, kind="heic", faces=faces)
                self.handy_files.append(rel)
                i += 1
                continue
            rel = self.rel("Fotos", "Handy", name + ".jpg")
            if i == 9:          # really broken original (bit rot): its copy in "Handy Kopie" is broken, too
                data = garble_scan(jpeg_bytes(im, when, PHONE, 92, gps_for((rel,))), 0.55, (rel,))
                write(self.path(rel), data, when)
                self.note(rel, expect="certain", kinds=["decode_error", "corrupt_data"], kind="bitrot")
                self.handy_files.append(rel)
                i += 1
                continue
            save_jpeg(im, self.path(rel), when, PHONE, 92, gps_for((rel,)))
            self.note(rel, kind="photo", faces=faces)
            self.handy_files.append(rel)
            if i == 0:          # live photo: picture + short video with the same name
                mov = self.rel("Fotos", "Handy", name + ".MOV")
                write(self.path(mov), tiny_mov(), when)
                self.manifest[mov] = {"expect": "companion", "of": rel}
            if i in bursts:     # series: same scene, slightly moved, 1 s apart
                self.manifest[rel]["series"] = True
                for k in range(1, bursts[i]):
                    w2 = when + dt.timedelta(seconds=k)
                    m = np.float32([[1, 0, -0.005 * k * w], [0, 1, -0.002 * k * h]])
                    shifted = Image.fromarray(cv2.warpAffine(np.asarray(im), m, im.size, flags=cv2.INTER_CUBIC,
                                                             borderMode=cv2.BORDER_REFLECT))
                    shifted = photo_finish(shifted, ("burst", i, k), noise=2.0, blur=0, vignette=0)
                    rel2 = self.rel("Fotos", "Handy", f"IMG_{w2:%Y%m%d_%H%M%S}.jpg")
                    save_jpeg(shifted, self.path(rel2), w2, PHONE, 92, gps_for((rel,)))
                    self.note(rel2, kind="burst", similar_to=rel, faces=[])
                    self.handy_files.append(rel2)
            i += 1
        self.handy_files = self.handy_files[:40]
        for rel in self.handy_files:
            dst = self.rel("Sicherung", "Handy Kopie", rel.rsplit("/", 1)[-1])
            copy(self.path(rel), self.path(dst))
            self.note(dst, **{k: v for k, v in self.manifest[rel].items() if k != "similar_to"}, dupe_of=rel)

    # ------------------------------------------------------------------ Fotos/Kaputt
    def kaputt(self) -> None:
        cands = [rel for rel in self.handy_files if rel.endswith(".jpg") and self.manifest[rel]["expect"] == "ok"
                 and self.manifest[rel].get("kind") == "photo" and not self.manifest[rel].get("faces")
                 and not self.manifest[rel].get("series")]
        plan = [("truncated", 0.6), ("gray", 0.3), ("zero", 0.55), ("truncated", 0.45), ("stripes", 0.25), ("zero", 0.7)]
        for (kind, frac), rel in zip(plan, cands[1:]):
            name = rel.rsplit("/", 1)[-1]
            src = self.path(self.rel("Sicherung", "Handy Kopie", name))
            dst_rel = self.rel("Fotos", "Kaputt", name)
            data = open(src, "rb").read()
            if kind == "truncated":
                out, kinds = truncate(data, frac), ["truncated", "corrupt_data"]
            elif kind == "zero":
                out, kinds = zero_pad(data, frac), ["zero_padded"]
            else:
                with Image.open(src) as im:
                    ex = im.info.get("exif")
                    bad = grey_bottom(im, frac) if kind == "gray" else repeat_last_row(im, frac)
                buf = io.BytesIO()
                bad.save(buf, "JPEG", quality=90, exif=ex)
                out, kinds = buf.getvalue(), ["gray_area"]
            ensure_dir(self.path(dst_rel))
            open(self.path(dst_rel), "wb").write(out)
            st = os.stat(src)
            os.utime(self.path(dst_rel), (st.st_atime, st.st_mtime))
            self.note(dst_rel, expect="certain", kinds=kinds, kind=f"broken-{kind}",
                      replacement=self.rel("Sicherung", "Handy Kopie", name))

    # ------------------------------------------------------------------ Fotos/Event
    def event(self) -> None:
        r = rng_for("event")
        when = dt.datetime(2022, 7, 16, 14, 2, 0)
        self.event_files = []
        self.event_healthy: dict[str, bytes] = {}
        persons = list(FACES)
        broken = {9: "noeoi", 19: "rot", 33: "truncated", 47: "header"}
        for i in range(60):
            when += dt.timedelta(minutes=r.randint(1, 9), seconds=r.randint(0, 59))
            w, h = (2048, 1365) if i % 9 != 4 else (1365, 2048)
            n = r.choice([1, 2, 2, 3, 3, 4])
            im, faces = people_scene(self.faces, 500 + i, w, h, r.sample(persons, n),
                                     size=(0.1, 0.17) if n > 2 else (0.13, 0.22))
            rel = self.rel("Fotos", "Event", f"DSC_{i + 1:04d}.JPG")
            data = jpeg_bytes(im, when, CAMERA, 92, None)
            self.event_healthy[rel] = data
            kind = broken.get(i)
            if kind == "noeoi":
                write(self.path(rel), strip_eoi(data), when)
                self.note(rel, expect="certain", kinds=["truncated"], kind="broken-noeoi", faces=faces)
            elif kind == "rot":
                write(self.path(rel), corrupt_scan(data, 0.6, (rel,)), when)
                self.note(rel, expect="certain", kinds=["corrupt_data"], kind="broken-bitrot", faces=faces)
            elif kind == "truncated":
                write(self.path(rel), truncate(data, 0.7), when)
                self.note(rel, expect="certain", kinds=["truncated"], kind="broken-truncated", faces=faces)
            elif kind == "header":
                write(self.path(rel), break_header(data), when)
                self.note(rel, expect="certain", kinds=["decode_error"], kind="broken-header", method="bytes")
            else:
                write(self.path(rel), data, when)
                self.note(rel, kind="photo", faces=faces)
            self.event_files.append((rel, when, im, faces))
            if kind:
                self.manifest[rel]["replacement_in"] = self.rel("Sicherung", "OneDrive Event")

    # ------------------------------------------------------------------ Sicherung/OneDrive Event
    def onedrive(self) -> None:
        od = ("Sicherung", "OneDrive Event")
        full = {i for i in range(60) if i % 3 == 0} | {9, 19, 33, 47}
        for i, (rel, when, im, faces) in enumerate(self.event_files):
            name = rel.rsplit("/", 1)[-1]
            small = im.resize((1600, round(1600 * im.height / im.width)) if im.width >= im.height
                              else (round(1600 * im.width / im.height), 1600), Image.LANCZOS)
            dst = self.rel(*od, name)
            save_jpeg(small, self.path(dst), when, CAMERA, 72)
            self.note(dst, kind="reduced-copy", similar_to=rel, faces=faces)
            if i in full:      # byte copies of the healthy originals (second upload, renamed)
                dst2 = self.rel(*od, name.replace(".JPG", " (1).JPG"))
                write(self.path(dst2), self.event_healthy[rel], when)
                self.note(dst2, kind="full-copy", faces=faces,
                          **({"dupe_of": rel} if self.manifest[rel]["expect"] == "ok" else {"healthy_copy_of": rel}))
                if self.manifest[rel]["expect"] != "ok":
                    self.manifest[rel]["replacement"] = dst2
        # more pictures of the same evening that are only in the backup
        r = rng_for("event-extra")
        when = dt.datetime(2022, 7, 16, 21, 30, 0)
        persons = list(FACES)
        n_files = sum(1 for k in self.manifest if k.startswith(self.rel(*od) + "/"))
        k = 0
        while n_files < 150:
            when += dt.timedelta(minutes=r.randint(1, 6), seconds=r.randint(0, 59))
            n = r.choice([0, 1, 2, 3])
            if n:
                im, faces = people_scene(self.faces, 900 + k, 1600, 1067, r.sample(persons, n))
            else:
                im, faces = landscape(900 + k, 1600, 1067, palette=r.choice(["dusk", "night", "day"])), []
            dst = self.rel(*od, f"DSC_{61 + k:04d}.JPG")
            save_jpeg(im, self.path(dst), when, CAMERA, 85)
            self.note(dst, kind="photo", faces=faces)
            k += 1
            n_files += 1

    # ------------------------------------------------------------------ Bilder/Screenshots
    def screenshots(self) -> None:
        r = rng_for("shots")
        when = dt.datetime(2023, 2, 1, 18, 0, 0)
        self.shot_files = []
        for i in range(30):
            when += dt.timedelta(days=r.randint(1, 20), minutes=r.randint(0, 900), seconds=r.randint(0, 59))
            if i % 5 == 4:
                im, name = screenshot(300 + i, 1920, 1080, "desktop"), f"Screenshot {when:%Y-%m-%d %H%M%S}.png"
            else:
                im, name = screenshot(300 + i), f"Screenshot_{when:%Y%m%d-%H%M%S}.png"
            rel = self.rel("Bilder", "Screenshots", name)
            if i % 8 == 7:      # some as JPEG
                rel = rel[:-4] + ".jpg"
                save_jpeg(im, self.path(rel), when, exif=False, q=88)
            else:
                ensure_dir(self.path(rel))
                im.save(self.path(rel), "PNG")
                set_time(self.path(rel), when)
            self.note(rel, kind="screenshot", category="screenshot")
            self.shot_files.append(rel)

    # ------------------------------------------------------------------ Sicherung/Dropbox
    def dropbox(self) -> None:
        r = rng_for("dropbox")
        db = ("Sicherung", "Dropbox")
        persons = list(FACES)
        when = dt.datetime(2020, 3, 2, 10, 0, 0)
        n = 0
        self.dropbox_unique = []
        # camera uploads: landscapes, a few people, very dark night photos
        for i in range(13):
            when += dt.timedelta(days=r.randint(3, 25), minutes=r.randint(0, 500), seconds=r.randint(0, 59))
            rel = self.rel(*db, f"Foto {when:%Y-%m-%d %H.%M.%S}.jpg")
            faces = []
            if i % 3 == 2:
                im, kind = dark_photo(700 + i, 1600, 1200), "dark"
            elif i % 5 == 1:
                im, faces = people_scene(self.faces, 700 + i, 1600, 1200, r.sample(persons, 2))
                kind = "photo"
            else:
                im, kind = landscape(700 + i, *((1600, 1200) if i % 4 else (1200, 1600))), "photo"
            save_jpeg(im, self.path(rel), when, PHONE, 88, gps_for((rel,)))
            self.note(rel, kind=kind, faces=faces)
            self.dropbox_unique.append(rel)
            n += 1
        # WhatsApp images: no EXIF, 1600 px long edge, quality ~70
        wa_when = dt.datetime(2021, 1, 9, 12, 0, 0)
        for i in range(62):
            wa_when += dt.timedelta(days=r.randint(1, 9), minutes=r.randint(0, 600))
            rel = self.rel(*db, f"IMG-{wa_when:%Y%m%d}-WA{i % 7:04d}.jpg")
            faces, cat = [], None
            kind = (0, 1, 2, 1, 4, 5, 1, 2)[i % 8]
            if kind == 0:
                im, faces = people_scene(self.faces, 1200 + i, 2000, 1500, r.sample(persons, r.choice([3, 4])),
                                         size=(0.11, 0.17))
                sub = "photo_people"
            elif kind == 1:
                im, sub = landscape(1200 + i, 2000, 1500), "photo_nofaces"
            elif kind == 2:
                im, sub, cat = quote_picture(1200 + i), "meme", "meme"
            elif kind == 4:
                im, faces = selfie(self.faces, 1200 + i, 1500, 2000, persons[i % len(persons)])
                sub = "photo_people"
            else:
                im, sub, cat = text_post(1200 + i, crop=True), "meme", "meme"
            if max(im.size) > 1600:
                im = whatsapp(im)
            save_jpeg(im, self.path(rel), wa_when, exif=False, q=70)
            self.note(rel, kind="whatsapp", wa_sub=sub, faces=faces, **({"category": cat} if cat else {}))
            n += 1
        # saved from Facebook
        for i in range(6):
            wa_when += dt.timedelta(days=r.randint(1, 20))
            ms = int(wa_when.replace(tzinfo=dt.timezone.utc).timestamp() * 1000) + r.randint(0, 999)
            rel = self.rel(*db, f"FB_IMG_{ms}.jpg")
            im = quote_picture(1400 + i) if i % 2 else meme(1400 + i)
            save_jpeg(im, self.path(rel), wa_when, exif=False, q=80)
            self.note(rel, kind="facebook", category="meme")
            n += 1
        # other formats and plain graphics
        when += dt.timedelta(days=3)
        rel = self.rel(*db, f"Foto {when:%Y-%m-%d %H.%M.%S}.webp")
        ensure_dir(self.path(rel))
        landscape(1500, 1600, 1200).save(self.path(rel), "WEBP", quality=85,
                                          exif=exif_bytes(when, PHONE, gps_for((rel,))))
        set_time(self.path(rel), when)
        self.note(rel, kind="webp")
        for i, (col, ext) in enumerate((((230, 80, 60), "png"), ((40, 90, 160), "jpg"), ((250, 250, 250), "png"))):
            when += dt.timedelta(days=5)
            rel = self.rel(*db, f"Hintergrund {i + 1}.{ext}")
            im = Image.new("RGB", (1080, 1080), col)
            if ext == "png":
                ensure_dir(self.path(rel))
                im.save(self.path(rel), "PNG")
                set_time(self.path(rel), when)
            else:
                save_jpeg(im, self.path(rel), when, exif=False, q=90)
            self.note(rel, kind="single-colour")
        when += dt.timedelta(days=2)
        rel = self.rel(*db, "Logo Entwurf.png")
        im = Image.new("RGB", (800, 600), (255, 255, 255))
        d = ImageDraw.Draw(im)
        d.ellipse([250, 100, 550, 400], fill=(30, 120, 200))
        d.text((400, 480), L("Vereinsfest", "Club party"), font=font(60), fill=(30, 30, 30), anchor="mm")
        ensure_dir(self.path(rel))
        im.save(self.path(rel), "PNG")
        set_time(self.path(rel), when)
        self.note(rel, kind="graphic")

    # ------------------------------------------------------------------ Regression
    def regression_set(self) -> None:
        R = ("Regression",)
        cases = []

        def add(rel, expect, note, kind, replacement=None):
            cases.append({"path": rel, "expect": expect, "replacement": replacement, "note": note, "kind": kind})

        # A: WhatsApp copy cut off -> the camera original is the replacement
        when_a = dt.datetime(2017, 4, 10, 18, 22, 5)
        a = landscape(4001, 2048, 1536, palette="day")
        ersatz_a = self.rel(*R, "Ersatz", f"{when_a:%Y-%m-%d %H.%M.%S}.jpg")
        save_jpeg(a, self.path(ersatz_a), when_a, PHONE, 90, gps_for((ersatz_a,)))
        self.note(ersatz_a, kind="replacement")
        ka = self.rel(*R, "Kaputt", "IMG-20170412-WA0003.jpg")
        write(self.path(ka), truncate(jpeg_bytes(whatsapp(a), exif=False, q=70), 0.5), when_a + dt.timedelta(days=2))
        self.note(ka, expect="certain", kinds=["truncated"], kind="broken-truncated", replacement=ersatz_a)
        add(ka, "certain_with", "WhatsApp abgeschnitten", "broken", ersatz_a.rsplit("/", 1)[-1])

        # B: WhatsApp copy with a grey area -> camera original; a series shot next to it must not win
        when_b = dt.datetime(2017, 8, 3, 11, 40, 51)
        big = people_scene(self.faces, 4002, 2400, 1536, ["p2", "p4"], finish=False, outdoor=True)[0]
        b = photo_finish(big.crop((0, 0, 2048, 1536)), ("regB",), noise=4.0, blur=0.9)
        b2 = photo_finish(big.crop((60, 0, 2108, 1536)), ("regB2",), noise=4.0, blur=0.9)
        ersatz_b = self.rel(*R, "Ersatz", f"{when_b:%Y-%m-%d %H.%M.%S}.jpg")
        save_jpeg(b, self.path(ersatz_b), when_b, PHONE, 90)
        series_b = self.rel(*R, "Ersatz", f"{when_b + dt.timedelta(seconds=2):%Y-%m-%d %H.%M.%S}.jpg")
        save_jpeg(b2, self.path(series_b), when_b + dt.timedelta(seconds=2), PHONE, 90)
        kb = self.rel(*R, "Kaputt", "IMG-20170805-WA0011.jpg")
        write(self.path(kb), truncate(jpeg_bytes(whatsapp(b), exif=False, q=70), 0.6), when_b + dt.timedelta(days=2))
        self.note(kb, expect="certain", kinds=["truncated"], kind="broken-truncated", replacement=ersatz_b,
                  not_replacement=[series_b])
        self.note(ersatz_b, kind="replacement")
        self.note(series_b, kind="series", not_replacement_for=kb)
        add(kb, "certain_with", "WhatsApp abgeschnitten (grau)", "broken", ersatz_b.rsplit("/", 1)[-1])

        # C: broken WhatsApp picture whose only look-alike is a different picture of the same place
        when_c = dt.datetime(2018, 5, 20, 16, 5, 0)
        c = landscape(4003, 2048, 1536, palette="autumn", variant=0)
        c2 = Image.fromarray(cv2.warpAffine(np.asarray(c), np.float32([[1.02, 0, -30], [0, 1.02, -25]]), c.size,
                                            flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REFLECT))
        c2 = photo_finish(c2, ("regC2",), noise=3.0, blur=0.6, vignette=0, gain=1.04)
        kc = self.rel(*R, "Kaputt", "IMG-20180520-WA0007.jpg")
        write(self.path(kc), truncate(jpeg_bytes(whatsapp(c), exif=False, q=70), 0.55), when_c)
        other = self.rel(*R, "Kaputt", "IMG-20180521-WA0101.jpg")
        save_jpeg(whatsapp(c2), self.path(other), when_c + dt.timedelta(days=1), exif=False, q=70)
        self.note(kc, expect="certain", kinds=["truncated"], kind="broken-truncated", replacement=None,
                  not_replacement=[other])
        self.note(other, kind="lookalike")
        add(kc, "certain_without", "WA0101 ist ein anderes Bild", "broken")
        add(other, "ok", "ähnliches, aber anderes Bild", "photo")
        add(ersatz_a, "ok", "", "photo")
        add(ersatz_b, "ok", "", "photo")
        add(series_b, "ok", "Serienbild, darf nicht als Ersatz gewählt werden", "photo")

        # healthy pictures that a naive grey-area rule would flag
        heil = ("Regression", "Heil")
        when = dt.datetime(2016, 9, 1, 8, 0, 0)

        def put(name, im, note, kind, category=None, camera=None, q=88, ext=None, gps=False):
            nonlocal when
            when += dt.timedelta(days=11, hours=3, minutes=17)
            rel = self.rel(*heil, name)
            save_jpeg(im, self.path(rel), when, camera, q, gps_for((rel,)) if gps else None, exif=bool(camera))
            self.note(rel, kind=kind, **({"category": category} if category else {}))
            add(rel, "ok", note, kind)
            return rel

        self.quotes = []
        self.quotes.append(put("Spruch 1.jpeg", quote_picture(5001, 1080, 1080), "Spruchbild", "meme", "meme"))
        for k in range(1, 4):
            self.quotes.append(put(f"Spruch {k + 1}.jpg", quote_picture(5001 + k, *((1080, 1350) if k == 2 else (1080, 1080))),
                                   "Spruchbild", "meme", "meme"))
        put("Meme.jpg", meme(5010), "Meme", "meme", "meme")
        self.posts = [put(f"Textpost {k + 1}.jpg", text_post(5020 + k), "Textpost", "meme", "meme") for k in range(3)]
        for k in range(2):
            put(f"Whiteboard {k + 1}.jpg", whiteboard(5031 + k), "Whiteboard", "document", "document", PHONE, 90)
        put("Notizen.jpg", paper(5040, handwritten=True), "Notizzettel", "document", "document", PHONE, 90)
        put("Dokument.jpg", paper(5041), "Dokument", "document", "document", PHONE, 90)
        put("Flasche.jpg", bottle_photo(5050), "Flasche", "photo", None, PHONE, 90, gps=True)
        put("Nachtaufnahme.jpg", dark_photo(5060, 2048, 1536), "Dunkles Foto", "dark", None, PHONE, 88, gps=True)
        # a camera picture with a vendor trailer after the end of the JPEG (e.g. Samsung 'SEFT')
        when += dt.timedelta(days=9)
        rel = self.rel(*heil, f"{when:%Y%m%d_%H%M%S}.jpg")
        data = jpeg_bytes(landscape(5070, 2048, 1536), when, PHONE, 90, gps_for((rel,)))
        trailer = b"\x00\x00SEFH" + bytes(rng_for("seft").randrange(0, 255) for _ in range(3000)) + b"SEFT"
        write(self.path(rel), data + trailer, when)
        self.note(rel, kind="photo-trailer")
        add(rel, "ok", "JPEG mit Anhang nach dem Bildende (SEFT)", "photo")
        self.regression = cases

    # ------------------------------------------------------------------ Unsicher Test
    def unsure(self) -> None:
        """Same recipe as tests/e2e_v46.py unsure_fixture(): a broken original whose only
        candidate (same name and time) is a different picture."""
        when = dt.datetime(2020, 9, 12, 15, 33, 20)
        pic = ImageOps.mirror(landscape(6001, 1600, 1200, palette="day"))
        name = f"Serie Foto {when:%Y-%m-%d %H.%M.%S}.jpg"
        data = jpeg_bytes(pic, when, PHONE, 90)
        o = self.rel("Unsicher Test", "Original", name)
        k = self.rel("Unsicher Test", "Kopie", name)
        write(self.path(o), truncate(data, 0.55), when)
        save_jpeg(ImageOps.flip(pic), self.path(k), when, PHONE, 90)
        self.note(o, expect="certain", kinds=["truncated"], kind="broken-truncated", replacement=None, not_replacement=[k])
        self.note(k, kind="unsure-candidate")

    # ------------------------------------------------------------------ WhatsApp Test
    def whatsapp_test(self) -> None:
        wa = ("WhatsApp Test",)
        when = dt.datetime(2021, 6, 12, 19, 4, 33)
        # square quote picture under a WhatsApp name (copy of a regression picture)
        rel = self.rel(*wa, f"WhatsApp Image {when:%Y-%m-%d} at {when:%H.%M.%S}.jpeg")
        copy(self.path(self.quotes[1]), self.path(rel))
        self.note(rel, kind="meme", category="meme", wa_sub="meme", dupe_of=self.quotes[1])
        # cropped text post
        rel = self.rel(*wa, "IMG-20210614-WA0001.jpg")
        with Image.open(self.path(self.posts[0])) as im:
            w, h = im.size
            cropped = im.convert("RGB").crop((0, int(h * 0.08), w, int(h * 0.86)))
        save_jpeg(cropped, self.path(rel), when + dt.timedelta(days=2), exif=False, q=75)
        self.note(rel, kind="meme", category="meme", wa_sub="meme")
        # a quote picture only recognisable by the WhatsApp folder
        rel = self.rel(*wa, f"{when + dt.timedelta(days=3):%Y-%m-%d %H.%M.%S}.jpg")
        copy(self.path(self.quotes[2]), self.path(rel))
        self.note(rel, kind="meme", category="meme", wa_sub="meme", wa_folder_only=True, dupe_of=self.quotes[2])
        # a screenshot
        src = next(s for s in self.shot_files if s.endswith(".png") and "Screenshot_" in s)
        rel = self.rel(*wa, src.rsplit("/", 1)[-1])
        copy(self.path(src), self.path(rel))
        self.note(rel, kind="screenshot", category="screenshot", wa_sub="screenshot", dupe_of=src)

    # ------------------------------------------------------------------ Personenvideos (faces on videos)
    def face_videos(self) -> None:
        """Two clips with a person (added later, own top folder so no other count changes):
        one shows the person from the start (face on the poster frame), in the other the
        person only appears after 40 % (poster frame without a face, later frames with)."""
        if not have_ffmpeg():
            return
        fps, n = 10, 40
        for k, (when, start) in enumerate(((dt.datetime(2023, 6, 10, 10, 15, 0), 0),
                                           (dt.datetime(2023, 6, 10, 10, 18, 30), 16))):
            im, faces = people_scene(self.faces, 9200 + k, 720, 480, ["p1"], size=(0.32, 0.36))
            empty = room(9200 + k, 720, 480).convert("RGB")
            a, b = np.asarray(im), np.asarray(empty)
            frames = [np.ascontiguousarray((a if i >= start else b)[:, i * 2:i * 2 + 640]) for i in range(n)]
            rel = self.rel("Personenvideos", f"VID_{when:%Y%m%d_%H%M%S}.mp4")
            encode_video(self.path(rel), frames, fps, when)
            set_time(self.path(rel), when)
            self.note(rel, kind="video-face", media="video", duration=n / fps, persons=["p1"],
                      face_from=start / n, taken_at=when.isoformat())

    # ------------------------------------------------------------------ Videodubletten (same content, other files)
    def video_dupes(self) -> None:
        """Content-identical videos with different files and dates (own top folder, added later,
        so no other count changes): a camera clip, a smaller re-encoded WhatsApp forward one day
        later, a re-saved copy with black bars (pillarbox) three days later, a copy stored
        sideways with a rotation tag (shown upright), a byte copy, and a different clip of the
        same length as a negative."""
        if not have_ffmpeg():
            return
        vd = ("Videodubletten",)
        fps, secs = 10, 6
        base_when = dt.datetime(2024, 2, 18, 10, 15, 0)
        frames = pan_frames(landscape(9300, 640, 240), 320, 240, secs * fps)
        base = self.rel(*vd, f"VID_{base_when:%Y%m%d_%H%M%S}.mp4")
        encode_video(self.path(base), frames, fps, base_when, crf=24)
        set_time(self.path(base), base_when)
        self.note(base, kind="video-dupe-base", media="video", duration=secs, width=320, height=240,
                  taken_at=base_when.isoformat(), content_group="vd1")
        # WhatsApp forward: smaller, more compressed, no metadata, date only in the name
        when = base_when + dt.timedelta(days=1)
        rel = self.rel(*vd, f"VID-{when:%Y%m%d}-WA0003.mp4")
        reencode_video(self.path(base), self.path(rel), (224, 168), crf=34)
        set_time(self.path(rel), when)
        self.note(rel, kind="video-dupe", media="video", content_group="vd1", similar_to=base, video_hints=["whatsapp"])
        # re-saved three days later with black bars left and right (another format)
        when = base_when + dt.timedelta(days=3)
        rel = self.rel(*vd, f"VID-{when:%Y%m%d}-WA0007.mp4")
        ensure_dir(self.path(rel))
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", self.path(base),
                        "-vf", "scale=192:144:flags=bicubic,pad=256:144:32:0:black", *X264, "-crf", "30", *BITEXACT,
                        self.path(rel)], check=True)
        set_time(self.path(rel), when)
        self.note(rel, kind="video-dupe", media="video", content_group="vd1", similar_to=base, letterbox=True)
        # stored sideways with a rotation tag: players (and ffmpeg) show it upright again
        when = base_when + dt.timedelta(days=2)
        rel = self.rel(*vd, f"VID_{when:%Y%m%d}_090000.mp4")
        side = [np.ascontiguousarray(np.rot90(f, -1)) for f in frames]   # clockwise; the tag turns it back
        encode_video(self.path(rel), side, fps, when, crf=30, rotate=90)
        set_time(self.path(rel), when)
        self.note(rel, kind="video-dupe", media="video", content_group="vd1", similar_to=base, rotated=True)
        # byte copy under another name (identical)
        rel = self.rel(*vd, "Kopie", f"VID_{base_when:%Y%m%d_%H%M%S}.mp4")
        copy(self.path(base), self.path(rel))
        self.note(rel, kind="video-dupe", media="video", content_group="vd1", dupe_of=base)
        # negative: another clip of exactly the same length and size
        when = base_when + dt.timedelta(minutes=20)
        rel = self.rel(*vd, f"VID_{when:%Y%m%d_%H%M%S}.mp4")
        encode_video(self.path(rel), pan_frames(landscape(9301, 640, 240), 320, 240, secs * fps),
                     fps, when, crf=24)
        set_time(self.path(rel), when)
        self.note(rel, kind="video-dupe-negative", media="video", duration=secs, content_group=None)

    # ------------------------------------------------------------------ Fotos/Videos (+ copies in Sicherung)
    def videos(self) -> None:
        """Real (tiny) H.264 clips: normal clips with creation_time, one rotated, a very short
        one, a screen recording in phone format, a truncated (broken) one; a byte copy and a
        smaller re-encoded WhatsApp copy in the backup folders. Skipped without ffmpeg."""
        if not have_ffmpeg():
            print("ffmpeg not found - no videos generated", file=sys.stderr)
            return
        vd = ("Fotos", "Videos")
        fps = 10
        clips = [  # time, seconds, landscape pool, rotation
            (dt.datetime(2022, 5, 14, 10, 15, 30), 6, None, 0),
            (dt.datetime(2022, 8, 12, 17, 42, 5), 5, "nature", 0),
            (dt.datetime(2022, 10, 2, 11, 3, 44), 4, None, 90),
        ]
        self.video_files = []
        for k, (when, secs, pal, rot) in enumerate(clips):
            rel = self.rel(*vd, f"VID_{when:%Y%m%d_%H%M%S}.mp4")
            pic = landscape(9100 + k, 640, 240, palette=pal)
            encode_video(self.path(rel), pan_frames(pic, 320, 240, secs * fps), fps, when, rotate=rot)
            set_time(self.path(rel), when)
            w, h = (240, 320) if rot in (90, 270) else (320, 240)
            self.note(rel, kind="video", media="video", duration=secs, width=w, height=h, taken_at=when.isoformat())
            self.video_files.append(rel)
        a, b = self.video_files[0], self.video_files[1]
        # very short clip (2 s)
        when = dt.datetime(2022, 9, 3, 12, 0, 1)
        rel = self.rel(*vd, f"VID_{when:%Y%m%d_%H%M%S}.mp4")
        encode_video(self.path(rel), pan_frames(landscape(9111, 640, 240, palette="nature"), 320, 240, 2 * fps), fps, when)
        set_time(self.path(rel), when)
        self.note(rel, kind="video-short", media="video", duration=2, video_hints=["short"])
        # screen recording in phone format (no camera data)
        when = dt.datetime(2023, 3, 2, 14, 22, 10)
        rel = self.rel(*vd, f"Screen Recording {when:%Y-%m-%d} at {when:%H.%M.%S}.mp4")
        tall = Image.new("RGB", (1080, 4680))
        tall.paste(screenshot(9120), (0, 0))
        tall.paste(screenshot(9121), (0, 2340))
        encode_video(self.path(rel), scroll_frames(tall, 240, 520, 4 * fps), fps, when)
        set_time(self.path(rel), when)
        self.note(rel, kind="video-screen", media="video", duration=4, video_hints=["screen"])
        # broken: a clip cut off after 40 % (moov at the start, the frames at the end are missing)
        when = dt.datetime(2022, 11, 20, 9, 30, 0)
        rel = self.rel(*vd, f"VID_{when:%Y%m%d_%H%M%S}.mp4")
        tmp = self.path(rel)[:-4] + ".full.mp4"
        encode_video(tmp, pan_frames(landscape(9133, 640, 240), 320, 240, 6 * fps), fps, when)
        with open(tmp, "rb") as f:
            data = f.read()
        os.remove(tmp)
        write(self.path(rel), truncate(data, 0.4), when)
        self.note(rel, kind="video-broken", media="video", expect="certain", kinds=["decode_error"])
        # byte copy of clip b in the backup folder (exact duplicate)
        rel = self.rel("Sicherung", "Videos", b.rsplit("/", 1)[-1])
        copy(self.path(b), self.path(rel))
        self.note(rel, kind="video", media="video", dupe_of=b)
        # smaller re-encoded copy of clip a under a WhatsApp name (similar duplicate, date from the name)
        rel = self.rel("Sicherung", "Dropbox", f"VID-{clips[0][0]:%Y%m%d}-WA0001.mp4")
        reencode_video(self.path(a), self.path(rel), (224, 168))
        set_time(self.path(rel), clips[0][0] + dt.timedelta(days=1))
        self.note(rel, kind="video-whatsapp", media="video", similar_to=a, video_hints=["whatsapp"],
                  taken_at=clips[0][0].replace(hour=0, minute=0, second=0).isoformat())

    # ------------------------------------------------------------------ Reisen (events, places, undated copies)
    def travels(self) -> None:
        """Organize fixtures in their own top folder (other suites never select it): a trip with
        GPS positions in two real cities three days apart (two events with place names), a
        second picture with the same file name (conflict in the folder structure), and undated
        WhatsApp-like copies (suggested additions) plus one undated picture that fits nothing."""
        r = rng_for("travels")
        trip = ("Reisen", "Portugal")
        stops = [  # first picture, number, city centre
            (dt.datetime(2023, 5, 12, 10, 0, 0), 8, (38.7223, -9.1393)),    # Lisbon
            (dt.datetime(2023, 5, 15, 11, 0, 0), 7, (41.1496, -8.6110)),    # Porto
        ]
        persons = list(FACES)
        self.trip_files: list[list[tuple[str, Image.Image, dt.datetime]]] = []
        for k, (when, n, (la, lo)) in enumerate(stops):
            files = []
            for i in range(n):
                when += dt.timedelta(minutes=r.randint(15, 40), seconds=r.randint(0, 59))
                gps = (la + r.uniform(-0.01, 0.01), lo + r.uniform(-0.01, 0.01))
                if i in (1, 4):
                    im, faces = people_scene(self.faces, 7000 + k * 20 + i, 1600, 1200, persons[:2])
                else:
                    im, faces = landscape(7000 + k * 20 + i, 1600, 1200, palette="nature" if i % 2 else None), []
                rel = self.rel(*trip, f"IMG_{when:%Y%m%d_%H%M%S}.jpg")
                save_jpeg(im, self.path(rel), when, PHONE, 90, gps)
                self.note(rel, kind="trip", event=k, gps=list(gps), faces=faces)
                files.append((rel, im, when))
            self.trip_files.append(files)
        # same file name as a Lisbon picture, another picture (conflict in the target folder)
        rel0, _im0, when0 = self.trip_files[0][2]
        when = when0 + dt.timedelta(minutes=1)
        rel = self.rel("Reisen", "Portugal", "Kamera", rel0.rsplit("/", 1)[-1])
        save_jpeg(landscape(7090, 1600, 1200), self.path(rel), when, CAMERA, 90, (stops[0][2][0], stops[0][2][1]))
        self.note(rel, kind="trip", event=0, same_name_as=rel0)
        # undated copies (no EXIF): two with a WhatsApp date, one without, one that fits no event
        wa = ("Reisen", "WhatsApp")
        copies = [
            (f"IMG-{self.trip_files[0][1][2]:%Y%m%d}-WA0001.jpg", self.trip_files[0][1], 0),
            (f"IMG-{self.trip_files[1][2][2]:%Y%m%d}-WA0002.jpg", self.trip_files[1][2], 1),
            (L("Urlaubsbild.jpg", "Holiday picture.jpg"), self.trip_files[0][4], 0),
        ]
        for name, (src_rel, im, when), k in copies:
            rel = self.rel(*wa, name)
            save_jpeg(whatsapp(im, 1280), self.path(rel), when + dt.timedelta(days=1), exif=False, q=78)
            self.note(rel, kind="undated-copy", event=k, similar_to=src_rel, undated=True)
        rel = self.rel(*wa, "IMG-20230513-WA0003.jpg")
        save_jpeg(whatsapp(landscape(7095, 1600, 1200, palette="night"), 1280), self.path(rel),
                  dt.datetime(2023, 5, 13, 20, 0, 0), exif=False, q=78)
        self.note(rel, kind="undated", event=None, undated=True)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("out", help="output folder (created; should be empty)")
    ap.add_argument("--layout", choices=("nextcloud", "folder"), default="nextcloud")
    ap.add_argument("--names", choices=("de", "en"), default="de",
                    help="folder/file names and painted texts: de (default, used by the tests) or en (screenshots)")
    ap.add_argument("--cache", default=None, help="download cache for the face sources (default <out>/../fixture-cache)")
    ap.add_argument("--meta", default=None, help="where regression.json and manifest.json go (default <out>)")
    a = ap.parse_args()
    out = os.path.abspath(a.out)
    if os.path.exists(out) and any(os.scandir(out)):
        sys.exit(f"{out} is not empty - remove it first (the generator never overwrites)")
    os.makedirs(out, exist_ok=True)
    cache = a.cache or os.path.join(os.path.dirname(out), "fixture-cache")
    meta = a.meta or out
    t0 = time.time()
    global NAMES
    NAMES = a.names
    lib = Library(out, a.layout, cache)
    lib.build()
    os.makedirs(meta, exist_ok=True)
    with open(os.path.join(meta, "regression.json"), "w", encoding="utf-8") as f:
        json.dump(lib.regression, f, ensure_ascii=False, indent=1)
    with open(os.path.join(meta, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump({"layout": a.layout, "prefix": lib.prefix, "names": a.names,
                   "dirs": {k: (en_name(k) if a.names == "en" else k) for k in EN_DIRS}, "files": lib.manifest}, f, ensure_ascii=False, indent=1)
    counts: dict[str, int] = {}
    size = 0
    for dp, _dn, fns in os.walk(lib.root):
        for fn in fns:
            counts[os.path.relpath(dp, lib.root)] = counts.get(os.path.relpath(dp, lib.root), 0) + 1
            size += os.path.getsize(os.path.join(dp, fn))
    for k in sorted(counts):
        print(f"{counts[k]:5d}  {k}")
    print(f"{sum(counts.values())} files, {size / 1e6:.1f} MB, {time.time() - t0:.0f} s")


if __name__ == "__main__":
    main()
