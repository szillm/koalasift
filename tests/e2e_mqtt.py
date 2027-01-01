#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""MQTT / Home Assistant on the TEST instance against a local eclipse-mosquitto container with
login (started here, removed at the end). Synthetic data only.

Checked: off by default; bad host/port/prefix refused; connection test with wrong and right
password; the password is stored encrypted and never returned; discovery config messages for all
sensors (retained), state and availability; the event after a scan; no paths or file names in
any message; switching off stops publishing.

  KS_URL=http://<ip>:8766 KS_PASS=<pw> python3 tests/e2e_mqtt.py
"""
import json
import os
import secrets
import subprocess
import sys
import tempfile
import time
import urllib.parse

sys.path.insert(0, os.path.dirname(__file__))
import e2e_test as E  # noqa: E402

check, req = E.check, E.req
NAME = "koalasift-test-mqtt"
PORT = int(os.environ.get("KS_MQTT_TEST_PORT", "18883"))
HOST = urllib.parse.urlparse(E.URL).hostname
USER = "kstest"
PW = "mq-" + secrets.token_urlsafe(12)
PREFIX = "kstest15"


def docker(*args, check_rc=False):
    p = subprocess.run(["docker", *args], capture_output=True, text=True)
    if check_rc and p.returncode:
        raise AssertionError(p.stderr[-300:])
    return p


def start_broker(cfgdir):
    with open(os.path.join(cfgdir, "mosquitto.conf"), "w") as f:
        f.write("listener 1883\nallow_anonymous false\npassword_file /mosquitto/config/passwd\n")
    docker("run", "--rm", "-v", f"{cfgdir}:/mosquitto/config", "--user", f"{os.getuid()}:{os.getgid()}",
           "eclipse-mosquitto:2", "mosquitto_passwd", "-b", "-c", "/mosquitto/config/passwd", USER, PW, check_rc=True)
    os.chmod(os.path.join(cfgdir, "passwd"), 0o600)
    docker("run", "-d", "--name", NAME, "--label", "org.koalasift.project=koalasift", "--user", f"{os.getuid()}:{os.getgid()}",
           "-p", f"{PORT}:1883", "-v", f"{cfgdir}:/mosquitto/config:ro", "eclipse-mosquitto:2", check_rc=True)
    for _ in range(30):
        logs = docker("logs", NAME)
        if "running" in logs.stdout + logs.stderr:
            return
        time.sleep(0.5)


def sub(seconds, topic="#"):
    """All messages (retained ones first) for a few seconds: [(topic, payload)]."""
    p = docker("exec", NAME, "mosquitto_sub", "-u", USER, "-P", PW, "-t", topic, "-v", "-W", str(seconds))
    out = []
    for line in p.stdout.splitlines():
        t, _, payload = line.partition(" ")
        out.append((t, payload))
    return out


def main():
    code, _, _ = E.raw_post("/api/login", {"username": E.USER, "password": E.PASS}, use_jar=True)
    check("login", code == 200)
    cfgdir = tempfile.mkdtemp(prefix="ks-mqtt-", dir=os.environ.get("KS_TMP", "data"))
    cfgdir = os.path.abspath(cfgdir)
    docker("rm", "-f", NAME)
    try:
        start_broker(cfgdir)
        run()
    finally:
        req("PUT", "/api/mqtt", {"on": False, "host": "", "user": "", "password": ""})
        docker("rm", "-f", NAME)
        subprocess.run(["rm", "-rf", cfgdir])
        check("broker container removed", NAME not in docker("ps", "-a", "--format", "{{.Names}}").stdout)
    failed = [r for r in E.results if not r[1]]
    print(f"\n{len(E.results) - len(failed)}/{len(E.results)} checks passed")
    sys.exit(1 if failed else 0)


def run():
    c = req("GET", "/api/mqtt")
    check("MQTT off by default", c["on"] is False and c["port"] == 1883 and c["prefix"] == "koalasift", str(c))
    for bad in ({"host": "a b"}, {"host": "x/y"}, {"port": 70000}, {"port": "x"}, {"prefix": "a/#"}, {"on": True, "host": ""}):
        req("PUT", "/api/mqtt", bad, expect=400)
    check("bad host, port, prefix refused; on without host refused", True)
    r = req("POST", "/api/mqtt/test", {"host": HOST, "port": PORT, "user": USER, "password": "wrong"}, expect=400)
    check("connection test: wrong password reported", "wrong" not in json.dumps(r) and r.get("detail"), str(r))
    r = req("POST", "/api/mqtt/test", {"host": HOST, "port": PORT + 1, "user": USER, "password": PW}, expect=400)
    check("connection test: no broker reported", r.get("detail"), str(r))
    r = req("POST", "/api/mqtt/test", {"host": HOST, "port": PORT, "user": USER, "password": PW})
    check("connection test with values not saved yet", r.get("ok") is True, str(r))
    c = req("PUT", "/api/mqtt", {"host": HOST, "port": PORT, "user": USER, "password": PW, "prefix": PREFIX, "discovery": True})
    check("settings saved, password never returned", c["has_password"] and PW not in json.dumps(c) and c["user"] == USER, str(c))
    db = E.sh(E.APP, "python -c \"import sqlite3;print(chr(10).join(sqlite3.connect('/data/state/state.db').iterdump()))\"")
    check("password not stored in plain text", db and PW not in db, f"{len(db)} bytes dumped")
    r = req("POST", "/api/mqtt/test", {})
    check("connection test with the saved login", r.get("ok") is True, str(r))
    c = req("PUT", "/api/mqtt", {"on": True})
    time.sleep(3)
    msgs = sub(3)
    topics = {t: p for t, p in msgs}
    need = [f"homeassistant/sensor/koalasift/{k}/config" for k in ("inbox", "to_review", "last_scan", "last_scan_result", "version",
                                                                   "latest_version", "last_backup")]
    need.append("homeassistant/binary_sensor/koalasift/scan_running/config")
    check("discovery config messages for all sensors (retained)", all(t in topics for t in need), str(sorted(topics))[:400])
    check("availability online", topics.get(f"{PREFIX}/availability") == "online")
    st = json.loads(topics.get(f"{PREFIX}/state") or "{}")
    check("state with inbox, to review, last scan, scan running, versions, backups",
          {"inbox", "to_review", "last_scan", "last_scan_result", "scan_running", "version", "latest_version", "last_backup",
           "last_own_backup"} <= set(st) and st["scan_running"] == "OFF" and isinstance(st["to_review"], int), str(st))
    cfg = json.loads(topics.get(need[0]) or "{}")
    check("discovery: device, state topic, expiry", cfg.get("state_topic") == f"{PREFIX}/state" and cfg.get("device", {}).get("name") == "KoalaSift"
          and cfg.get("expire_after"), str(cfg)[:300])
    g = req("GET", "/api/mqtt")
    check("last successful send shown", g["last_ok"] and not g["last_error"], str(g))

    # event after a scan
    import threading
    got = {}

    def listen():
        got["msgs"] = sub(150, f"{PREFIX}/event")
    th = threading.Thread(target=listen)
    th.start()
    time.sleep(2)
    req("POST", "/api/scan/start", {})
    j = E.wait_job()
    t0 = time.time()
    while th.is_alive() and time.time() - t0 < 160:
        time.sleep(2)
        if got.get("msgs"):
            break
    th.join(170)
    ev = [json.loads(p) for t, p in got.get("msgs", []) if t == f"{PREFIX}/event"]
    check("event after the scan", j["status"] == "done" and ev and ev[-1]["kind"] == "scan_done" and ev[-1]["result"] == "ok"
          and {"new", "moved", "gone", "scheduled", "at"} <= set(ev[-1]), str(ev)[:300])
    allmsgs = sub(3)
    lib_names = [f["name"] for f in req("GET", "/api/review?unreviewed=0&limit=200")["items"]]
    blob = " ".join(p for _, p in allmsgs + got.get("msgs", []))
    check("no paths or file names in any message", "/library" not in blob and "testuser" not in blob
          and not any(n in blob for n in lib_names if len(n) > 6), blob[:300])

    # switched off: nothing sent any more
    req("PUT", "/api/mqtt", {"on": False})
    before = req("GET", "/api/mqtt")["last_ok"]
    r = req("POST", "/api/mqtt/publish")
    check("switched off: nothing sent", r["sent"] is False and req("GET", "/api/mqtt")["last_ok"] == before)


if __name__ == "__main__":
    main()
