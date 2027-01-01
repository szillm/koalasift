# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Labelled synthetic pictures for measuring the junk detection (memes, screenshots, documents,
failed shots) against normal photos. Seeds differ from the test library, so nothing overlaps.

The label is the file name prefix: meme_, shot_, doc_, fail_, photo_. Names carry no other hint
(no "Screenshot", no WhatsApp pattern), so only the picture content and the file properties count.

    python bench_draw.py <out folder> --cache <fixture cache> [--n 24] [--seed 5000]
"""
import argparse
import datetime as dt
import os
import random
import sys

from PIL import ImageFilter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import generate as G  # noqa: E402

LABELS = ("meme", "shot", "doc", "fail", "photo")


def draw(out: str, cache: str, n: int, seed0: int) -> dict[str, int]:
    os.makedirs(out, exist_ok=True)
    G.load_photos(cache)
    fc = G.Faces(cache)
    fc.fetch()
    pids = sorted(G.FACES)
    when0 = dt.datetime(2024, 5, 4, 10, 0)
    counts = {k: 0 for k in LABELS}

    def save(label, i, im, camera=None, png=False, q=88):
        when = when0 + dt.timedelta(hours=7 * i + LABELS.index(label))
        path = os.path.join(out, f"{label}_{i:03d}.{'png' if png else 'jpg'}")
        if png:
            im.save(path, "PNG")
            G.set_time(path, when)
        else:
            G.save_jpeg(im, path, when, camera=camera, q=q)
        counts[label] += 1

    for i in range(n):
        s = seed0 + i
        r = random.Random(s)
        # memes and text pictures: no camera, JPEG like saved from a messenger or the web
        k = i % 3
        im = G.meme(s) if k == 0 else G.quote_picture(s) if k == 1 else G.text_post(s, crop=r.random() < 0.5)
        save("meme", i, im, q=80)
        # screenshots: phone or desktop size, PNG or JPEG
        kind = "phone" if i % 2 == 0 else "desktop"
        w, h = (1080, 2340) if kind == "phone" else (1920, 1080)
        save("shot", i, G.screenshot(s, w, h, kind=kind), png=i % 4 != 3)
        # photographed documents: whiteboard, printed page, handwritten notes (with camera)
        k = i % 3
        im = G.whiteboard(s) if k == 0 else G.paper(s, handwritten=(k == 2))
        save("doc", i, im, camera=G.CAMERA)
        # failed shots: almost black, or strongly blurred camera pictures
        if i % 2 == 0:
            im = G.dark_photo(s)
        else:
            im = G.landscape(s, variant=i).filter(ImageFilter.GaussianBlur(14 + r.random() * 8))
        save("fail", i, im, camera=G.CAMERA)
        # normal photos: landscapes, people scenes, selfies, rooms (with camera)
        k = i % 4
        if k == 0:
            im = G.landscape(s + 1, variant=i)
        elif k == 1:
            im = G.people_scene(fc, s, 1600, 1200, r.sample(pids, 2 + r.randrange(2)))
        elif k == 2:
            im = G.selfie(fc, s, 1200, 1600, r.choice(pids))
        else:
            im = G.room(s, 1600, 1200)
        if isinstance(im, tuple):                # people scenes also return the face boxes
            im = im[0]
        save("photo", i, im, camera=G.CAMERA)
    return counts


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--cache", required=True)
    ap.add_argument("--n", type=int, default=24)
    ap.add_argument("--seed", type=int, default=5000)
    a = ap.parse_args()
    print(draw(a.out, a.cache, a.n, a.seed))


if __name__ == "__main__":
    main()
