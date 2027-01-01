# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Map view: pictures with a GPS position on a map (off by default).

The positions never leave the server: the browser gets them from KoalaSift and draws the map
with Leaflet (served by KoalaSift, no CDN). Only the map images (tiles) come from the internet,
and only after the user switched the map on and confirmed the notice. They are fetched by the
server (tile proxy /api/map/tile/z/x/y.png) with its own User-Agent and kept in a local cache
(data/cache/tiles, at least 7 days, size limit), as the OpenStreetMap tile usage policy asks;
the provider sees the server's internet address and which map area is shown. A custom tile
server can be set instead (URL with {z}, {x}, {y}).
"""
from __future__ import annotations

import hashlib
import os
import re
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from .config import settings
from .db import get_con, get_prefs
from .i18n import M

OSM_URL = "https://tile.openstreetmap.org/{z}/{x}/{y}.png"
OSM_ATTRIBUTION = "© OpenStreetMap contributors"
MIN_AGE = 7 * 86400
MAX_ZOOM = 19
_lock = threading.Lock()
_net = {"last": 0.0, "n": 0}


class MapError(ValueError):
    pass


def check_url(url: str) -> str:
    u = (url or "").strip()
    if not u:
        return ""
    if not re.match(r"^https?://[^\s/@]+(/[^\s]*)?$", u) or not all(k in u for k in ("{z}", "{x}", "{y}")):
        raise MapError(M("map.bad_url"))
    return u


def config(con=None) -> dict:
    p = get_prefs(con or get_con())
    custom = p.get("map_provider") == "custom" and p.get("map_tile_url")
    url = p.get("map_tile_url") if custom else OSM_URL
    host = re.sub(r"^https?://([^/]+).*$", r"\1", url or "")
    return {"on": bool(p.get("map_on")) and bool(p.get("map_ack")), "asked": bool(p.get("map_ack")),
            "provider": "custom" if custom else "osm", "tile_url": p.get("map_tile_url") or "", "host": host,
            "attribution": p.get("map_attribution") or (OSM_ATTRIBUTION if not custom else host),
            "cache_mb": int(p.get("map_cache_mb") or 200), "last_net": _net["last"] or None}


def user_agent() -> str:
    from .version import VERSION
    return f"KoalaSift/{VERSION} (self-hosted photo tool; +https://github.com/szillm/koalasift)"


def cache_dir(url: str) -> Path:
    return settings.data_dir / "cache" / "tiles" / hashlib.sha256(url.encode()).hexdigest()[:12]


def tile(z: int, x: int, y: int, con=None) -> tuple[bytes, str, str]:
    """(bytes, content type, 'cache' | 'net'). Raises MapError when the map is off."""
    c = config(con)
    if not c["on"]:
        raise MapError(M("map.off"))
    if not (0 <= z <= MAX_ZOOM and 0 <= x < 2 ** z and 0 <= y < 2 ** z):
        raise MapError(M("map.bad_tile"))
    url = (c["tile_url"] if c["provider"] == "custom" else OSM_URL)
    d = cache_dir(url)
    f = d / str(z) / str(x) / f"{y}.png"
    try:
        st = f.stat()
        if time.time() - st.st_mtime < max(MIN_AGE, float(get_prefs().get("map_cache_days") or 30) * 86400):
            return f.read_bytes(), "image/png", "cache"
    except OSError:
        pass
    src = url.replace("{z}", str(z)).replace("{x}", str(x)).replace("{y}", str(y)).replace("{s}", "a")
    req = urllib.request.Request(src, headers={"User-Agent": user_agent(), "Accept": "image/png,image/*"})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            data = r.read(2_000_000)
            ctype = r.headers.get("Content-Type", "image/png").split(";")[0]
    except (urllib.error.URLError, OSError) as e:
        if f.exists():                               # offline: an old tile is better than none
            return f.read_bytes(), "image/png", "cache"
        raise MapError(M("map.fetch_failed", error=type(e).__name__)) from None
    if not ctype.startswith("image/"):
        raise MapError(M("map.fetch_failed", error="content"))
    _net["last"] = time.time()
    _net["n"] += 1
    try:
        f.parent.mkdir(parents=True, exist_ok=True)
        tmp = f.with_suffix(".part")
        tmp.write_bytes(data)
        os.replace(tmp, f)
        if _net["n"] % 200 == 0:
            threading.Thread(target=trim_cache, args=(c["cache_mb"],), daemon=True).start()
    except OSError:
        pass
    return data, ctype, "net"


def trim_cache(limit_mb: int) -> int:
    """Remove the oldest tiles above the size limit. Returns the number removed."""
    root = settings.data_dir / "cache" / "tiles"
    with _lock:
        files = []
        for dp, _, fns in os.walk(root):
            for n in fns:
                p = os.path.join(dp, n)
                try:
                    st = os.stat(p)
                    files.append((st.st_mtime, st.st_size, p))
                except OSError:
                    pass
        total = sum(s for _, s, _ in files)
        limit = limit_mb * 1024 * 1024
        files.sort()
        n = 0
        for _, s, p in files:
            if total <= limit:
                break
            try:
                os.unlink(p)
                total -= s
                n += 1
            except OSError:
                pass
    return n


def points(media: str = "", year: str = "", source: str = "", kept: bool = False) -> dict:
    """Positions of the pictures in the current selection (one per content)."""
    from . import bins, sources
    from .catalog import get_catalog
    con = get_con()
    src_lib = sources.by_prefix(source) if source else None
    keep = (set(bins.paths(con, "keep")) | {p for (p,) in con.execute("SELECT path FROM st.file_flags WHERE flag='keep'")}) if kept else None
    out, seen, years = [], set(), set()
    no_pos = 0
    for f in get_catalog().files.values():
        if not sources.in_filter(f["path"]):
            continue
        if media and sources.media_of(f) != media:
            continue
        if src_lib is not None and sources.library_of(f["path"]) is not src_lib:
            continue
        if keep is not None and f["path"] not in keep:
            continue
        y = (f.get("taken_at") or "")[:4]
        lat, lon = f.get("lat"), f.get("lon")
        if lat is None or lon is None:
            no_pos += 1
            continue
        if y.isdigit():
            years.add(y)
        if year and y != year:
            continue
        if f["sha256"] in seen:
            continue
        seen.add(f["sha256"])
        out.append([f["id"], round(lat, 6), round(lon, 6)])
    return {"points": out, "total": len(out), "without_position": no_pos, "years": sorted(years, reverse=True)}


def place(lat: float, lon: float) -> str | None:
    from . import geo
    if not geo.present():
        return None
    r = geo.nearest(lat, lon)
    return f"{r[0]}, {r[1]}" if r else None


def in_bbox(f: dict, bbox: tuple[float, float, float, float]) -> bool:
    s, w, n, e = bbox
    lat, lon = f.get("lat"), f.get("lon")
    if lat is None or lon is None:
        return False
    return s <= lat <= n and (w <= lon <= e if w <= e else (lon >= w or lon <= e))


def parse_bbox(v: str) -> tuple[float, float, float, float] | None:
    try:
        s, w, n, e = (float(x) for x in (v or "").split(","))
    except ValueError:
        return None
    if not (-90 <= s <= n <= 90 and -180 <= w <= 180 and -180 <= e <= 180):
        return None
    return s, w, n, e
