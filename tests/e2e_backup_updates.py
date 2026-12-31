#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Version notice and backup warning on the TEST instance, against a local mock server (no
request to GitHub, no contact with a real backup service).

The mock (started here, port KS_MOCK_PORT, default 8797) answers
  GET  /releases/latest              like the GitHub releases API (version set by the test)
  POST /v1/runs                      a backup service status endpoint (Basic auth checked, backup age set by the test)
The test instance must have KS_UPDATE_URL=http://<host>:<port>/releases/latest in its .env.

Version notice: off / on, newer version found, no notice for an older one, at most one request
a day (a second status call does not ask again), pre-releases ignored. Backup warning: not set
up = no warning; backup service API with login (password stored encrypted, never returned), recent backup =
no warning, old backup = warning, wrong password = warning with error; path: recent file = no
warning, missing path = warning.

  KS_URL=http://<ip>:8766 KS_PASS=<pw> python3 tests/e2e_backup_updates.py
"""
import base64
import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

sys.path.insert(0, os.path.dirname(__file__))
import e2e_test as E  # noqa: E402

check, req, sh = E.check, E.req, E.sh
PORT = int(os.environ.get("KS_MOCK_PORT", "8797"))
HOST = urlparse(E.URL).hostname
STATE = {"version": "v99.0.0", "prerelease": False, "hits": 0, "backup_age_days": 1.0, "bk_hits": 0}
BK_USER, BK_PASS = "backup-tester", "bk-" + os.urandom(6).hex()


class Mock(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _json(self, code, data):
        raw = json.dumps(data).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        if self.path == "/releases/latest":
            STATE["hits"] += 1
            STATE["ua"] = self.headers.get("User-Agent")
            return self._json(200, {"tag_name": STATE["version"], "html_url": "https://example.invalid/release",
                                    "draft": False, "prerelease": STATE["prerelease"]})
        self._json(404, {})

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        self.rfile.read(n)
        if self.path == "/v1/runs":
            STATE["bk_hits"] += 1
            want = "Basic " + base64.b64encode(f"{BK_USER}:{BK_PASS}".encode()).decode()
            if self.headers.get("Authorization") != want:
                return self._json(401, {"code": "unauthenticated"})
            end = int((time.time() - STATE["backup_age_days"] * 86400) * 1000)
            ops = [{"id": "1", "status": "STATUS_SUCCESS", "unixTimeStartMs": str(end - 60000), "unixTimeEndMs": str(end),
                    "operationBackup": {}},
                   {"id": "2", "status": "STATUS_ERROR", "unixTimeEndMs": str(int(time.time() * 1000)), "operationBackup": {}},
                   {"id": "3", "status": "STATUS_SUCCESS", "unixTimeEndMs": str(int(time.time() * 1000)), "operationPrune": {}}]
            return self._json(200, {"runs": ops})
        self._json(404, {})


def main():
    srv = ThreadingHTTPServer(("0.0.0.0", PORT), Mock)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    code, _, _ = E.raw_post("/api/login", {"username": E.USER, "password": E.PASS}, use_jar=True)
    check("login", code == 200)
    try:
        updates()
        backup()
    finally:
        req("PUT", "/api/prefs", {"update_check": "off"})
        req("PUT", "/api/backup", {"kind": "", "user": "", "password": ""})
        srv.shutdown()
    failed = [r for r in E.results if not r[1]]
    print(f"\n{len(E.results) - len(failed)}/{len(E.results)} checks passed")
    sys.exit(1 if failed else 0)


def updates():
    u = req("GET", "/api/updates")
    check("not asked yet on a new installation: no check", u["check"] == "" and u["asked"] is False and not u["newer"], str(u))
    check("no request while not asked", STATE["hits"] == 0)
    req("PUT", "/api/prefs", {"update_check": "maybe"}, expect=400)
    req("PUT", "/api/prefs", {"update_check": "on"})
    u = req("POST", "/api/updates/check", {})
    check("newer version found", u["newer"] is True and u["latest"] == "99.0.0" and u["notes"], str(u))
    check("update command shown", "docker compose pull" in u["command"])
    check("plain request without installation data", STATE.get("ua") == "KoalaSift", str(STATE.get("ua")))
    hits = STATE["hits"]
    for _ in range(3):
        req("GET", "/api/updates")
    time.sleep(1)
    check("at most one request a day (status calls use the stored answer)", STATE["hits"] == hits, f"{hits} -> {STATE['hits']}")
    STATE["version"] = "v0.1.0"
    u = req("POST", "/api/updates/check", {})
    check("older version: no notice", u["newer"] is False and u["latest"] == "0.1.0", str(u))
    STATE.update(version="v99.1.0", prerelease=True)
    u = req("POST", "/api/updates/check", {})
    check("pre-release ignored", u["newer"] is False, str(u))
    STATE["prerelease"] = False
    req("PUT", "/api/prefs", {"update_check": "off"})
    u = req("GET", "/api/updates")
    check("off: no version shown", u["latest"] == "" and not u["newer"])
    req("POST", "/api/updates/check", {}, expect=400)


def backup():
    s = req("GET", "/api/backup/status?fresh=1")
    check("not set up: no warning", s["configured"] is False and s["stale"] is False, str(s))
    url = f"http://{HOST}:{PORT}/v1/runs"
    cfg = req("PUT", "/api/backup", {"kind": "api", "url": url, "user": BK_USER, "password": BK_PASS, "days": 2})
    check("password never returned", "password" not in cfg and cfg["has_password"] is True and BK_PASS not in json.dumps(cfg), str(cfg))
    check("password not in the settings", BK_PASS not in json.dumps(req("GET", "/api/prefs")))
    db = sh(E.APP, "python -c \"import sqlite3;c=sqlite3.connect('/data/state/state.db');print(c.execute('SELECT blob FROM credentials ORDER BY at DESC LIMIT 1').fetchone()[0])\"")
    check("password stored encrypted", db.startswith("ks1:") and BK_PASS not in db, db[:12])
    s = req("GET", "/api/backup/status?fresh=1")
    check("backup API: recent backup, no warning", s["configured"] and s["stale"] is False and 0.9 < (s["age_days"] or 0) < 1.1, str(s))
    STATE["backup_age_days"] = 3.5
    s = req("GET", "/api/backup/status?fresh=1")
    check("backup API: backup older than 2 days, warning", s["stale"] is True and s["age_days"] > 3, str(s))
    check("only successful backup runs count", s["age_days"] > 3)
    req("PUT", "/api/backup", {"password": "wrong"})
    s = req("GET", "/api/backup/status?fresh=1")
    check("backup API: wrong login, warning with error", s["stale"] is True and s["error"], str(s))
    req("PUT", "/api/backup", {"kind": "api", "url": "ftp://x"}, expect=400)
    sh(E.APP, "touch /data/state/.ks-test-backup-marker")
    req("PUT", "/api/backup", {"kind": "path", "path": "/data/state/.ks-test-backup-marker", "days": 2})
    s = req("GET", "/api/backup/status?fresh=1")
    check("path: recent file, no warning", s["stale"] is False and s["age_days"] is not None and s["age_days"] < 0.1, str(s))
    sh(E.APP, "touch -d '5 days ago' /data/state/.ks-test-backup-marker")
    s = req("GET", "/api/backup/status?fresh=1")
    check("path: file 5 days old, warning", s["stale"] is True and s["age_days"] > 4.5, str(s))
    req("PUT", "/api/backup", {"path": "/data/state/does-not-exist"})
    s = req("GET", "/api/backup/status?fresh=1")
    check("path: missing, warning", s["stale"] is True and s["error"] == "not_found", str(s))
    sh(E.APP, "rm -f /data/state/.ks-test-backup-marker")


if __name__ == "__main__":
    main()
