"""Regression test: duplicate ranking must sort mixed lists of photos and videos.

The library selection sorts all archive files with dupes.rank_key. A photo with camera data and
a video of unknown duration at the same resolution used to reach a position where one tuple held
a date string and the other a number (TypeError, HTTP 500 on /api/library/selection).

Run inside the image:  docker run --rm -i -v "$PWD/backend/koalasift:/app/koalasift:ro" \
    --entrypoint python <image> - < tests/unit_rank_key.py
"""
import itertools
import random

from koalasift import dupes

base = dict(integrity="ok", width=1920, height=1080)
photos = [dict(base, id=i, path=f"/a/p{i}.jpg", media="photo", taken_at=t, role=r, size=s, make=m)
          for i, (t, r, s, m) in enumerate(itertools.product(
              [None, "2020-01-01"], ["original", None], [100, 200], ["Cam", None]))]
videos = [dict(base, id=100 + i, path=f"/a/v{i}.mp4", media="video", duration=d, size=1000,
               taken_at=t, role=r)
          for i, (d, t, r) in enumerate(itertools.product([0, 10], [None, "2021-01-01"], ["original", None]))]

files = photos + videos
rnd = random.Random(1)
for _ in range(300):
    rnd.shuffle(files)
    sorted(files, key=dupes.rank_key)

# video order unchanged: intact > resolution > bit rate > oldest date > role "original"
order = [(round(dupes.bitrate(v)), v["taken_at"], v["role"]) for v in sorted(videos, key=dupes.rank_key)]
assert order[0] == (800, "2021-01-01", "original"), order
assert order[-1] == (0, None, None), order
# photo order unchanged: camera EXIF > role "original" > oldest date > larger file
first = sorted(photos, key=dupes.rank_key)[0]
assert (first["make"], first["role"], first["taken_at"], first["size"]) == ("Cam", "original", "2020-01-01", 200)
print("unit_rank_key OK")
