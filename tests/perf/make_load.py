#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Synthetic load-test library: many small pictures, a few thousand short videos and some
large files. Only generated content (noise, gradients, shapes) - no real photos.

  python3 make_load.py <out> [--images 100000] [--videos 3000] [--large 6]

Layout: <out>/<year>/<year>-<month>/<event NNNN>/IMG_<n>.jpg (about 100 per folder), every
20th picture has an exact copy and every 25th a smaller re-saved copy in <out>/Sicherung/...,
videos in <out>/Videos/<year>/VID_<n>.mp4 (1 s, tiny), large files in <out>/Gross/.
Runs inside the KoalaSift image (Pillow, pillow-heif, ffmpeg). Deterministic per index.
"""
import argparse
import datetime as dt
import os
import shutil
import subprocess
import sys
from concurrent.futures import ProcessPoolExecutor

import numpy as np
from PIL import Image

BASE = dt.datetime(2015, 1, 1, 8, 0, 0)


def picture(i: int, w: int = 160, h: int = 120) -> Image.Image:
    r = np.random.default_rng(i)
    y, x = np.mgrid[0:h, 0:w].astype(np.float32)
    c = r.uniform(0, 255, 3)
    d = r.uniform(-1.5, 1.5, 3)
    img = np.stack([c[k] + d[k] * (x if k % 2 else y) for k in range(3)], -1)
    for _ in range(4):                                     # a few shapes so pHashes differ
        cx, cy, rr = r.uniform(0, w), r.uniform(0, h), r.uniform(8, 40)
        m = (x - cx) ** 2 + (y - cy) ** 2 < rr * rr
        img[m] = r.uniform(0, 255, 3)
    img += r.normal(0, 6, img.shape)
    return Image.fromarray(np.clip(img, 0, 255).astype(np.uint8))


def exif(when: dt.datetime) -> bytes:
    ex = Image.Exif()
    ex[0x010F] = "LoadCam"
    ex[0x0110] = "Model 1"
    ex.get_ifd(0x8769)[0x9003] = when.strftime("%Y:%m:%d %H:%M:%S")
    return ex.tobytes()


def one(args) -> int:
    out, i = args
    when = BASE + dt.timedelta(minutes=37 * i)
    folder = os.path.join(out, f"{when:%Y}", f"{when:%Y-%m}", f"Ereignis {i // 100:04d}")
    os.makedirs(folder, exist_ok=True)
    p = os.path.join(folder, f"IMG_{i:06d}.jpg")
    if os.path.exists(p):
        return 0
    im = picture(i)
    im.save(p, "JPEG", quality=85, exif=exif(when))
    ts = when.timestamp()
    os.utime(p, (ts, ts))
    if i % 20 == 0:
        d = os.path.join(out, "Sicherung", f"{when:%Y}")
        os.makedirs(d, exist_ok=True)
        shutil.copy2(p, os.path.join(d, f"IMG_{i:06d}.jpg"))
    if i % 25 == 0:
        d = os.path.join(out, "Sicherung", "Klein", f"{when:%Y}")
        os.makedirs(d, exist_ok=True)
        im.resize((120, 90), Image.LANCZOS).save(os.path.join(d, f"IMG-{when:%Y%m%d}-WA{i % 10000:04d}.jpg"), "JPEG", quality=70)
    return 1


def video(args) -> int:
    out, i = args
    when = BASE + dt.timedelta(hours=29 * i)
    d = os.path.join(out, "Videos", f"{when:%Y}")
    os.makedirs(d, exist_ok=True)
    p = os.path.join(d, f"VID_{when:%Y%m%d_%H%M%S}_{i:05d}.mp4")
    if os.path.exists(p):
        return 0
    frames = b"".join(np.asarray(picture(500000 + i * 7 + k, 64, 48)).tobytes() for k in range(5))
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", "64x48", "-r", "5",
                    "-i", "-", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-threads", "1",
                    "-metadata", f"creation_time={when:%Y-%m-%dT%H:%M:%S}.000000Z", p], input=frames, check=True)
    return 1


def large(out: str, n: int) -> None:
    d = os.path.join(out, "Gross")
    os.makedirs(d, exist_ok=True)
    for k in range(n):
        kind = ("jpg", "png", "heic")[k % 3]
        p = os.path.join(d, f"GROSS_{k:02d}.{kind}")
        if os.path.exists(p):
            continue
        w, h = (8660, 5773) if kind == "jpg" else (6000, 4500)     # 50 MP / 27 MP
        im = picture(900000 + k, 433, 289).resize((w, h), Image.BICUBIC)
        noise = np.random.default_rng(k).normal(0, 8, (h, w, 1)).astype(np.int16)
        im = Image.fromarray(np.clip(np.asarray(im, np.int16) + noise, 0, 255).astype(np.uint8))
        when = BASE + dt.timedelta(days=k)
        if kind == "jpg":
            im.save(p, "JPEG", quality=92, exif=exif(when))
        elif kind == "png":
            im.save(p, "PNG", compress_level=1)
        else:
            import pillow_heif
            pillow_heif.register_heif_opener()
            im.save(p, "HEIF", quality=80)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--images", type=int, default=100000)
    ap.add_argument("--videos", type=int, default=3000)
    ap.add_argument("--large", type=int, default=6)
    ap.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 2) - 2))
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    with ProcessPoolExecutor(a.jobs) as ex:
        n = sum(ex.map(one, ((a.out, i) for i in range(a.images)), chunksize=500))
        print(f"pictures written: {n}", flush=True)
        v = sum(ex.map(video, ((a.out, i) for i in range(a.videos)), chunksize=20))
        print(f"videos written: {v}", flush=True)
    large(a.out, a.large)
    print("large files done", flush=True)


if __name__ == "__main__":
    sys.exit(main())
