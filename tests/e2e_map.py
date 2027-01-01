#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Map view on the TEST instance. Map tiles come from a local stub server started here - never
from the real OpenStreetMap servers. Synthetic data only (GPS positions on the open Atlantic).

Checked: off by default, tiles refused while off; switching on needs the confirmed notice; own
tile address checked; tiles fetched through the server with KoalaSift's own User-Agent and cached
(second request from the cache, stale tile when the provider is offline); invalid tiles refused;
positions of all pictures with GPS (one per content) and the count without position; filters;
the rectangle selection (bbox) in review mode; the privacy list shows the connection; switched off
again: tiles refused.

  KS_URL=http://<ip>:8766 KS_PASS=<pw> python3 tests/e2e_map.py
"""
import http.server
import io
import os
import sys
import threading
import urllib.parse

sys.path.insert(0, os.path.dirname(__file__))
import e2e_test as E  # noqa: E402

check, req = E.check, E.req
HOST = urllib.parse.urlparse(E.URL).hostname
PORT = int(os.environ.get("KS_TILE_STUB_PORT", "18890"))
SEEN = []


def png():
    from PIL import Image
    b = io.BytesIO()
    Image.new("RGB", (256, 256), (170, 211, 223)).save(b, "PNG")
    return b.getvalue()


try:
    TILE = png()
except Exception:                                    # no Pillow on the host: a fixed 1x1 PNG
    TILE = bytes.fromhex("89504e470d0a1a0a0000000d4948445200000001000000010806000000"
                         "1f15c4890000000d49444154789c6360f8cf000000030101005fcd8d1d0000000049454e44ae426082")


class Stub(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        SEEN.append((self.path, self.headers.get("User-Agent", "")))
        parts = self.path.strip("/").split("/")
        if len(parts) == 4 and parts[0] == "tiles" and parts[3].endswith(".png"):
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.send_header("Content-Length", str(len(TILE)))
            self.end_headers()
            self.wfile.write(TILE)
        else:
            self.send_response(404)
            self.end_headers()

    def log_message(self, *a):
        pass


def tile(z, x, y, expect=200):
    import urllib.request
    r = urllib.request.Request(f"{E.URL}/api/map/tile/{z}/{x}/{y}.png", headers={"X-KoalaSift": "1"})
    try:
        with E.opener.open(r, timeout=60) as resp:
            return resp.status, resp.headers.get("X-KS-Tile"), resp.read()
    except urllib.error.HTTPError as e:
        return e.code, None, e.read()


def main():
    code, _, _ = E.raw_post("/api/login", {"username": E.USER, "password": E.PASS}, use_jar=True)
    check("login", code == 200)
    srv = http.server.ThreadingHTTPServer(("0.0.0.0", PORT), Stub)
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    try:
        run(srv)
    finally:
        try:
            srv.shutdown()
            srv.server_close()
        except Exception:
            pass
        req("PUT", "/api/map", {"on": False, "provider": "osm", "tile_url": ""})
        E.sh(E.APP, "rm -rf /data/cache/tiles")
    failed = [r for r in E.results if not r[1]]
    print(f"\n{len(E.results) - len(failed)}/{len(E.results)} checks passed")
    sys.exit(1 if failed else 0)


def run(srv):
    m = req("GET", "/api/map")
    check("map off by default, notice not confirmed yet", m["on"] is False and m["asked"] is False and m["provider"] == "osm"
          and m["host"] == "tile.openstreetmap.org", str(m))
    code, _, _ = tile(3, 4, 2)
    check("tiles refused while the map is off", code == 409, str(code))
    req("PUT", "/api/map", {"on": True}, expect=400)
    check("switching on without the confirmed notice refused", True)
    for bad in ("ftp://x/{z}/{x}/{y}.png", f"http://{HOST}:{PORT}/tiles/a.png", "javascript:alert(1)"):
        req("PUT", "/api/map", {"provider": "custom", "tile_url": bad}, expect=400)
    check("bad tile addresses refused", True)
    url = f"http://{HOST}:{PORT}/tiles/{{z}}/{{x}}/{{y}}.png"
    req("PUT", "/api/map", {"provider": "custom", "tile_url": url, "attribution": "Test-Kacheln"})
    m = req("PUT", "/api/map", {"on": True, "ack": True})
    check("switched on after the notice, own tile server", m["on"] and m["asked"] and m["provider"] == "custom"
          and m["host"] == f"{HOST}:{PORT}" and m["attribution"] == "Test-Kacheln", str(m))

    SEEN.clear()
    code, src, data = tile(3, 4, 2)
    check("tile loaded through the server", code == 200 and src == "net" and data[:4] == b"\x89PNG", f"{code} {src}")
    check("provider sees KoalaSift's own User-Agent, not the browser", SEEN and SEEN[0][1].startswith("KoalaSift/")
          and "github.com" in SEEN[0][1], str(SEEN[:1]))
    code, src, _ = tile(3, 4, 2)
    check("second request from the cache", code == 200 and src == "cache" and len(SEEN) == 1, f"{src} {len(SEEN)}")
    code, _, _ = tile(25, 0, 0)
    check("invalid zoom refused", code == 404, str(code))
    code, _, _ = tile(2, 9, 0)
    check("tile outside the grid refused", code == 404, str(code))
    m = req("GET", "/api/map")
    check("last internet load shown", m["last_net"], str(m.get("last_net")))
    srv.shutdown()
    srv.server_close()
    code, src, _ = tile(3, 4, 2)
    check("provider offline: cached tile still shown", code == 200 and src == "cache", f"{code} {src}")
    code, _, _ = tile(4, 1, 1)
    check("provider offline: missing tile reported, no crash", code == 409, str(code))

    # positions
    p = req("GET", "/api/map/points")
    allf = req("GET", "/api/review?unreviewed=0&limit=100000")["items"]
    gps_shas = {f["sha256"] for f in allf if f.get("has_gps")}
    check("positions of the pictures with GPS (one per content)", p["total"] > 10 and abs(p["total"] - len(gps_shas)) <= 2,
          f"{p['total']} vs {len(gps_shas)} with GPS")
    check("count without position", p["without_position"] > 0, str(p["without_position"]))
    check("positions are plausible numbers", all(-90 <= a <= 90 and -180 <= b <= 180 for _, a, b in p["points"]))
    pv = req("GET", "/api/map/points?media=video")
    ids = {f["id"]: f for f in allf}
    check("media filter", all(ids.get(i, {}).get("media") == "video" for i, _, _ in pv["points"]))
    if p["years"]:
        py = req("GET", f"/api/map/points?year={p['years'][0]}")
        check("year filter", py["total"] <= p["total"] and all((ids.get(i, {}).get("taken_at") or "").startswith(p["years"][0])
                                                               for i, _, _ in py["points"] if i in ids))
    r = req("GET", f"/api/map/place?lat={p['points'][0][1]}&lon={p['points'][0][2]}")
    check("place name answer (offline list, may be empty on the ocean)", "place" in r)

    # rectangle selection -> review
    lats = sorted(a for _, a, _ in p["points"])
    lons = sorted(b for _, _, b in p["points"])
    s, n = lats[0] - 0.0001, lats[len(lats) // 2]
    w, e = lons[0] - 0.0001, lons[-1] + 0.0001
    inside = {i for i, a, b in p["points"] if s <= a <= n and w <= b <= e}
    rv = req("GET", f"/api/review?bbox={s},{w},{n},{e}&unreviewed=0&limit=100000")
    got_sha = {f["sha256"] for f in rv["items"]}
    want_sha = {ids[i]["sha256"] for i in inside if i in ids}
    check("rectangle: review mode shows exactly the pictures inside", got_sha == want_sha and 0 < len(want_sha) < len(gps_shas),
          f"{len(got_sha)} vs {len(want_sha)}")
    req("GET", "/api/review?bbox=1,2,x,4", expect=400)
    check("rectangle: bad value refused", True)

    # privacy list
    conns = {c["key"]: c for c in req("GET", "/api/privacy")["connections"]}
    check("privacy list: map connection with host and state", conns["map"]["on"] and conns["map"]["host"] == f"{HOST}:{PORT}",
          str(conns.get("map")))
    check("privacy list: all connections", {"update_check", "map", "webdav_sources", "webdav_export", "mqtt", "backup_api", "models"}
          <= set(conns), str(sorted(conns)))

    m = req("PUT", "/api/map", {"on": False})
    code, _, _ = tile(3, 4, 2)
    check("switched off: no tiles any more, not even from the cache", not m["on"] and code == 409, str(code))
    m = req("PUT", "/api/map", {"on": True})
    check("switching on again needs no second notice", m["on"])
    req("PUT", "/api/map", {"on": False, "provider": "osm"})


if __name__ == "__main__":
    main()
