#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Minimal WebDAV server for the tests (standard library only, synthetic data only).

  python3 tests/webdav_server.py <root folder> <port> <user> <password>

PROPFIND (Depth 0/1), GET (Range), HEAD, PUT (If-None-Match: *), MKCOL, MOVE (Overwrite: F),
DELETE, Basic auth. Test controls (with auth): POST /__ctl/break?bytes=N - the next file
download stops after N bytes (connection closed), to test resuming; GET /__ctl/stats - number
of requests per method.
"""
import base64
import email.utils
import os
import shutil
import sys
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from xml.sax.saxutils import escape

ROOT, PORT, USER, PASS = sys.argv[1], int(sys.argv[2]), sys.argv[3], sys.argv[4]
AUTH = "Basic " + base64.b64encode(f"{USER}:{PASS}".encode()).decode()
STATE = {"break": None, "stats": {}, "auth_seen": []}
LOCK = threading.Lock()


class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def _path(self, raw=None):
        p = urllib.parse.unquote(urllib.parse.urlsplit(raw or self.path).path)
        full = os.path.realpath(os.path.join(ROOT, p.lstrip("/")))
        if not (full == os.path.realpath(ROOT) or full.startswith(os.path.realpath(ROOT) + os.sep)):
            return None, p
        return full, p

    def _send(self, code, body=b"", ctype="text/plain", extra=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _auth(self):
        with LOCK:
            STATE["stats"][self.command] = STATE["stats"].get(self.command, 0) + 1
            STATE["auth_seen"].append(self.headers.get("User-Agent", ""))
        if self.headers.get("Authorization") != AUTH:
            self._send(401, b"auth", extra={"WWW-Authenticate": 'Basic realm="test"'})
            return False
        return True

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(n) if n else b""

    def do_OPTIONS(self):
        self._send(200, extra={"DAV": "1,2", "Allow": "OPTIONS, PROPFIND, GET, HEAD, PUT, MKCOL, MOVE, DELETE"})

    def do_PROPFIND(self):
        if not self._auth():
            return
        self._body()
        full, p = self._path()
        if not full or not os.path.exists(full):
            return self._send(404)
        depth = self.headers.get("Depth", "1")
        items = [full]
        if os.path.isdir(full) and depth != "0":
            items += [os.path.join(full, n) for n in sorted(os.listdir(full))]
        out = ['<?xml version="1.0" encoding="utf-8"?><d:multistatus xmlns:d="DAV:">']
        for it in items:
            rel = "/" + os.path.relpath(it, ROOT).replace(os.sep, "/").lstrip(".")
            rel = rel if rel != "/" else "/"
            st = os.stat(it)
            isdir = os.path.isdir(it)
            href = urllib.parse.quote(rel + ("/" if isdir and not rel.endswith("/") else ""))
            out.append(f"<d:response><d:href>{escape(href)}</d:href><d:propstat><d:prop>"
                       f"<d:resourcetype>{'<d:collection/>' if isdir else ''}</d:resourcetype>"
                       + ("" if isdir else f"<d:getcontentlength>{st.st_size}</d:getcontentlength>")
                       + f"<d:getlastmodified>{email.utils.formatdate(st.st_mtime, usegmt=True)}</d:getlastmodified>"
                       f"<d:getetag>\"{int(st.st_mtime)}-{st.st_size}\"</d:getetag>"
                       "</d:prop><d:status>HTTP/1.1 200 OK</d:status></d:propstat></d:response>")
        out.append("</d:multistatus>")
        self._send(207, "".join(out).encode(), "application/xml; charset=utf-8")

    def do_GET(self):
        if not self._auth():
            return
        if self.path.startswith("/__ctl/stats"):
            import json
            return self._send(200, json.dumps(STATE["stats"]).encode(), "application/json")
        full, _ = self._path()
        if not full or not os.path.isfile(full):
            return self._send(404)
        size = os.path.getsize(full)
        start = 0
        rng = self.headers.get("Range", "")
        if rng.startswith("bytes="):
            start = int(rng[6:].split("-")[0] or 0)
        with LOCK:
            brk, STATE["break"] = STATE["break"], None
        self.send_response(206 if start else 200)
        self.send_header("Content-Length", str(size - start))
        if start:
            self.send_header("Content-Range", f"bytes {start}-{size - 1}/{size}")
        self.send_header("Content-Type", "application/octet-stream")
        self.end_headers()
        with open(full, "rb") as f:
            f.seek(start)
            if brk is not None:
                self.wfile.write(f.read(brk))
                self.wfile.flush()
                self.close_connection = True
                self.connection.shutdown(2)
                return
            shutil.copyfileobj(f, self.wfile)

    def do_HEAD(self):
        if not self._auth():
            return
        full, _ = self._path()
        if not full or not os.path.exists(full):
            return self._send(404)
        self._send(200)

    def do_POST(self):
        if not self._auth():
            return
        self._body()
        if self.path.startswith("/__ctl/break"):
            q = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            STATE["break"] = int(q.get("bytes", ["1000"])[0])
            return self._send(200, b"ok")
        self._send(405)

    def do_PUT(self):
        if not self._auth():
            return
        data = self._body()
        full, _ = self._path()
        if not full:
            return self._send(403)
        if self.headers.get("If-None-Match") == "*" and os.path.exists(full):
            return self._send(412)
        if not os.path.isdir(os.path.dirname(full)):
            return self._send(409)
        with open(full, "wb") as f:
            f.write(data)
        self._send(201)

    def do_MKCOL(self):
        if not self._auth():
            return
        self._body()
        full, _ = self._path()
        if not full:
            return self._send(403)
        if os.path.exists(full):
            return self._send(405)
        if not os.path.isdir(os.path.dirname(full)):
            return self._send(409)
        os.mkdir(full)
        self._send(201)

    def do_MOVE(self):
        if not self._auth():
            return
        full, _ = self._path()
        dest, _ = self._path(self.headers.get("Destination", ""))
        if not full or not dest or not os.path.exists(full):
            return self._send(404)
        if os.path.exists(dest) and self.headers.get("Overwrite", "T") == "F":
            return self._send(412)
        if not os.path.isdir(os.path.dirname(dest)):
            return self._send(409)
        os.replace(full, dest)
        self._send(201)

    def do_DELETE(self):
        if not self._auth():
            return
        full, _ = self._path()
        if not full or not os.path.exists(full):
            return self._send(404)
        shutil.rmtree(full) if os.path.isdir(full) else os.unlink(full)
        self._send(204)


if __name__ == "__main__":
    os.makedirs(ROOT, exist_ok=True)
    ThreadingHTTPServer(("0.0.0.0", PORT), H).serve_forever()
