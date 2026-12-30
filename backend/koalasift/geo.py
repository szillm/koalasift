# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Offline reverse geocoding for event names: GPS position -> nearest city.

Uses the GeoNames "cities15000" list (all places with more than 15,000 inhabitants,
CC BY 4.0, https://www.geonames.org/). It is not part of the image: the user downloads it
on the Events page (job "geonames", about 3 MB zipped), into data/models/geonames, and can
delete it again under Settings -> Models & storage. Without it events simply have no place.
"""
from __future__ import annotations

import io
import os
import shutil
import urllib.request
import zipfile
from pathlib import Path

import numpy as np

from .config import settings
from .i18n import M

URL = os.environ.get("KS_GEONAMES_URL", "https://download.geonames.org/export/dump/cities15000.zip")
TXT = "cities15000.txt"
NPZ = "cities15000.npz"
MAX_KM = 50.0
NEAR_KM = 8.0                 # see nearest()
EARTH_KM = 6371.0


def data_dir() -> Path:
    return settings.data_dir / "models" / "geonames"


def present() -> bool:
    return (data_dir() / NPZ).is_file()


def download(job=None) -> None:
    """Download the zip, keep only the parsed arrays (names, country codes, positions)."""
    d = data_dir()
    d.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(URL, headers={"User-Agent": "KoalaSift"})
    buf = io.BytesIO()
    with urllib.request.urlopen(req, timeout=60) as r:
        total = int(r.headers.get("Content-Length") or 0)
        if job:
            job.update(force=True, phase=M("geo.phase_loading"), total=total, done=0,
                       bytes_total=total, bytes_done=0)
        done = 0
        while True:
            chunk = r.read(1 << 18)
            if not chunk:
                break
            buf.write(chunk)
            done += len(chunk)
            if job:
                job.update(done=done, bytes_done=done)
                job.checkpoint()
    with zipfile.ZipFile(buf) as z:
        name = next(n for n in z.namelist() if n.endswith(".txt"))
        text = z.read(name).decode("utf-8")
    names, cc, lat, lon, pop = [], [], [], [], []
    for line in text.splitlines():
        p = line.split("\t")
        if len(p) < 15:
            continue
        if p[7] == "PPLX":          # section of a city (district): the city itself is listed too
            continue
        try:
            la, lo = float(p[4]), float(p[5])
        except ValueError:
            continue
        names.append(p[1])
        cc.append(p[8])
        lat.append(la)
        lon.append(lo)
        pop.append(int(p[14] or 0))
    if not names:
        raise RuntimeError(M("geo.empty"))
    tmp = d / (NPZ + ".part.npz")
    np.savez_compressed(tmp, names=np.array(names), cc=np.array(cc), lat=np.array(lat, np.float32),
                        lon=np.array(lon, np.float32), pop=np.array(pop, np.int64))
    os.replace(tmp, d / NPZ)
    _Cities._inst = None
    if job:
        job.update(force=True, message=M("geo.loaded", n=len(names)))


def remove() -> None:
    shutil.rmtree(data_dir(), ignore_errors=True)
    _Cities._inst = None


class _Cities:
    _inst = None

    def __init__(self):
        z = np.load(data_dir() / NPZ)
        self.names, self.cc = z["names"], z["cc"]
        self.lat = np.radians(z["lat"].astype(np.float64))
        self.lon = np.radians(z["lon"].astype(np.float64))
        self.pop = z["pop"] if "pop" in z else np.zeros(len(self.names), np.int64)

    @classmethod
    def get(cls) -> "_Cities | None":
        if cls._inst is None and present():
            cls._inst = cls()
        return cls._inst


def distance_km(a: tuple[float, float], b: tuple[float, float]) -> float:
    """Great-circle distance (haversine) between two (lat, lon) positions in degrees."""
    la1, lo1, la2, lo2 = map(np.radians, (a[0], a[1], b[0], b[1]))
    h = np.sin((la2 - la1) / 2) ** 2 + np.cos(la1) * np.cos(la2) * np.sin((lo2 - lo1) / 2) ** 2
    return float(2 * EARTH_KM * np.arcsin(min(1.0, np.sqrt(h))))


def nearest(lat: float, lon: float, max_km: float = MAX_KM) -> tuple[str, str] | None:
    """(city, country code) of the nearest listed place within max_km, else None."""
    c = _Cities.get()
    if c is None or lat is None or lon is None:
        return None
    la, lo = np.radians(lat), np.radians(lon)
    h = np.sin((c.lat - la) / 2) ** 2 + np.cos(la) * np.cos(c.lat) * np.sin((c.lon - lo) / 2) ** 2
    d = 2 * EARTH_KM * np.arcsin(np.minimum(1.0, np.sqrt(h)))
    i = int(np.argmin(d))
    if d[i] > max_km:
        return None
    # a photo taken in a big city is often closer to a listed suburb or district than to the
    # city's centre point: among the places only slightly farther away, take the largest
    near = np.flatnonzero(d <= d[i] + NEAR_KM)
    if len(near) > 1:
        i = int(near[np.argmax(c.pop[near])])
    return str(c.names[i]), str(c.cc[i])
