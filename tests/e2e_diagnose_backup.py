#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Diagnostics and the backup of KoalaSift's own data on the TEST instance (synthetic data).

Checked:
  diagnose: rights and free space per source and target, app and worker status, models,
            database check (quick and full), last scan, external connections; the copied
            report contains no user names, paths, hosts or passwords;
  backup:   on by default at 03:15, the first automatic backup is written by the idle worker
            (when the chain runs after 03:15); wrong folder and time refused; "Jetzt sichern"
            writes an archive with only the databases, manifest and journal (no key, no
            thumbnails); a stored password stays encrypted inside; the command line lists it;
            retention keeps 7 daily + 4 weekly and never touches other files;
  restore:  preview with counts; wrong word refused; an album created after the backup is gone
            after restoring; the current state was saved first ("pre-restore"); app and worker
            restart by themselves.

  KS_URL=http://<ip>:8766 KS_PASS=<pw> python3 tests/e2e_diagnose_backup.py
"""
import datetime as dt
import json
import os
import subprocess
import sys
import time
import urllib.parse

sys.path.insert(0, os.path.dirname(__file__))
import e2e_test as E  # noqa: E402

check, req = E.check, E.req
PLAIN = "plain-mq-" + "7" * 10


def root(cmd, container=None):
    p = subprocess.run(["docker", "exec", "--user", "0", container or E.APP, "sh", "-c", cmd], capture_output=True, text=True)
    return p.stdout.strip()


def login():
    code, _, _ = E.raw_post("/api/login", {"username": E.USER, "password": E.PASS}, use_jar=True)
    return code == 200


def wait_back(timeout=120):
    t0 = time.time()
    time.sleep(3)
    while time.time() - t0 < timeout:
        try:
            r = req("GET", "/api/health", expect=None)
            if isinstance(r, dict) and r.get("version"):
                return True
        except Exception:
            pass
        time.sleep(2)
    return False


def started_at(c):
    return subprocess.run(["docker", "inspect", "-f", "{{.State.StartedAt}}", c], capture_output=True, text=True).stdout.strip()


def main():
    check("login", login())
    try:
        run()
    finally:
        req("PUT", "/api/mqtt", {"user": "", "password": ""}, expect=None)
        for a in req("GET", "/api/albums")["items"]:
            if a["name"].startswith("KS15 "):
                req("DELETE", f"/api/albums/{a['id']}")
        root("rm -f /data/backups/koalasift-backup-2025*.tar.gz /data/backups/fremd.txt")
    failed = [r for r in E.results if not r[1]]
    print(f"\n{len(E.results) - len(failed)}/{len(E.results)} checks passed")
    sys.exit(1 if failed else 0)


def run():
    # ---- diagnose
    req("PUT", "/api/selfbackup", {"dir": ""})          # default folder (an earlier run may have left another)
    d = req("GET", "/api/diagnose")
    check("diagnose: sources with rights and free space", d["sources"] and all(s["exists"] and s["read"] and s["free"] for s in d["sources"]),
          str(d["sources"])[:300])
    check("diagnose: write right where needed", all(s["write"] or not s["need_write"] for s in d["sources"]))
    check("diagnose: targets incl. the backup folder", any(t["kind"] == "selfbackup" and t["write"] for t in d["targets"]), str(d["targets"]))
    check("diagnose: app and worker running", d["processes"]["app"]["ok"] and d["processes"]["worker"]["ok"], str(d["processes"]))
    check("diagnose: PUID/PGID shown", "puid" in d and "pgid" in d)
    check("diagnose: models listed", {m["key"] for m in d["models"]} >= {"faces", "clip"}, str(d["models"]))
    check("diagnose: quick database check ok", d["integrity"]["index"]["ok"] and d["integrity"]["state"]["ok"], str(d["integrity"]))
    i = req("POST", "/api/diagnose/integrity", {"full": True})
    check("diagnose: full integrity check ok", i["full"] and i["index"]["result"] == "ok" and i["state"]["result"] == "ok", str(i))
    check("diagnose: last scan with age", d["last_scan"]["at"] and d["last_scan"]["status"] == "done", str(d["last_scan"]))
    check("diagnose: connections listed", {c["key"] for c in d["connections"]} >= {"update_check", "map", "mqtt", "models"})
    req("PUT", "/api/mqtt", {"user": "ha", "password": PLAIN})
    rep = req("GET", "/api/diagnose/report")["text"]
    host = urllib.parse.urlparse(E.URL).hostname
    names = [lib["name"] for lib in req("GET", "/api/me").get("libraries", [])]
    bad = [w for w in [E.USER, E.PASS, PLAIN, "testuser", "/library", host, "/data/", *names] if w and w in rep]
    check("report: anonymous (no user, paths, hosts, passwords, source names)", not bad, str(bad))
    check("report: useful content", "KoalaSift" in rep and "source 1" in rep and "worker:" in rep, rep[:300])

    # ---- own backup: defaults and the first automatic backup
    sb = req("GET", "/api/selfbackup")
    check("backup: on by default at 03:15, default folder", sb["on"] and sb["time"] == "03:15" and sb["dir_is_default"], str(sb)[:300])
    now = dt.datetime.now()
    if now.hour * 60 + now.minute >= 3 * 60 + 20:
        auto = [x for x in sb["items"] if not x["label"]]
        check("backup: first automatic backup written by the idle worker", auto and sb["last"], str([x["name"] for x in sb["items"]]))
    req("PUT", "/api/selfbackup", {"dir": "/etc/koala"}, expect=400)
    req("PUT", "/api/selfbackup", {"dir": "/library/testuser/files/Sicherung-KS"}, expect=400)
    check("backup: folder in /etc or inside the picture source refused, nothing created",
          root("ls -d /etc/koala /library/testuser/files/Sicherung-KS 2>/dev/null") == "")
    req("PUT", "/api/selfbackup", {"time": "25:61"}, expect=400)
    check("backup: bad folder and time refused", True)
    r = req("PUT", "/api/selfbackup", {"time": "03:15"})
    check("backup: time saved", r["time"] == "03:15")

    b = req("POST", "/api/selfbackup/create")
    check("backup now: archive with counts", b["name"].startswith("koalasift-backup-") and b["counts"].get("files", 0) > 50, str(b)[:300])
    members = root(f"tar tzf /data/backups/{b['name']}").split()
    check("backup: only databases, manifest and journal", set(members) >= {"index.db", "state.db", "manifest.json"}
          and all(m in ("index.db", "state.db", "manifest.json") or (m.startswith("journal/") and m.endswith(".jsonl")) for m in members),
          str(members)[:300])
    check("backup: no key, no thumbnails, no caches", not any(x in " ".join(members) for x in ("secret", ".key", "thumb", "cache", ".webp")))
    hits = root(f"cd /tmp && rm -rf ksbt && mkdir ksbt && tar xzf /data/backups/{b['name']} -C ksbt && grep -rc '{PLAIN}' ksbt | grep -v ':0' ; rm -rf ksbt")
    check("backup: stored password stays encrypted inside", hits == "", hits)
    cli = subprocess.run(["docker", "exec", E.APP, "python", "-m", "koalasift.selfbackup", "list"], capture_output=True, text=True)
    check("command line: list shows the backup", b["name"] in cli.stdout, (cli.stdout + cli.stderr)[-300:])
    sb2 = req("GET", "/api/selfbackup")
    check("last own backup known (statistics, diagnose, MQTT read it here)", sb2["last"] and abs(sb2["last"] - b["created"]) < 5
          and sb2["age_days"] is not None and sb2["age_days"] < 0.01, str({k: sb2[k] for k in ("last", "age_days")}))

    # ---- retention
    base = dt.datetime.now() - dt.timedelta(days=400)
    names = []
    for k in range(40):
        t = base + dt.timedelta(days=k * 3)
        names.append(f"koalasift-backup-{t:%Y%m%d}-031500.tar.gz")
    root("cd /data/backups && for n in " + " ".join(names) + " ; do cp " + b["name"] + " $n; done; echo x > fremd.txt; chown 33:0 * 2>/dev/null")
    root("touch /data/backups/fremd.txt")
    r = subprocess.run(["docker", "exec", E.APP, "python", "-c",
                        "from koalasift import selfbackup; print(len(selfbackup.prune()))"], capture_output=True, text=True)
    left = [x for x in req("GET", "/api/selfbackup")["items"] if not x["label"]]
    check("retention: at most 7 daily + 4 weekly automatic backups", 0 < len(left) <= 11, f"{len(left)} left, removed {r.stdout.strip()}")
    check("retention: other files in the folder untouched", root("ls /data/backups/fremd.txt") == "/data/backups/fremd.txt")

    # ---- restore
    pv = req("GET", f"/api/selfbackup/preview?name={b['name']}")
    check("restore preview: date, entries, albums, persons", pv["created"] and {"files", "albums", "persons"} <= set(pv["counts"])
          and "current" in pv, str(pv)[:300])
    req("GET", "/api/selfbackup/preview?name=../../etc/passwd", expect=400)
    check("restore preview: only backup names", True)
    albums_before = len(req("GET", "/api/albums")["items"])
    req("POST", "/api/albums", {"name": "KS15 nach der Sicherung"})
    r = req("POST", "/api/selfbackup/restore", {"name": b["name"], "confirm": "ja"}, expect=400)
    check("restore: wrong word refused", "WIEDERHERSTELLEN" in json.dumps(r) or "RESTORE" in json.dumps(r), str(r)[:200])
    t_app, t_wk = started_at(E.APP), started_at(E.WORKER)
    r = req("POST", "/api/selfbackup/restore", {"name": b["name"], "confirm": "WIEDERHERSTELLEN"})
    check("restore: done, current state saved first", r["restored"] == b["name"] and r["saved_before"].endswith("-pre-restore.tar.gz"), str(r))
    ok = wait_back()
    time.sleep(40)                                  # the worker notices the request in its loop (30 s)
    check("restore: app restarted by itself", ok and started_at(E.APP) != t_app, f"{t_app} -> {started_at(E.APP)}")
    check("restore: worker restarted by itself", started_at(E.WORKER) != t_wk, f"{t_wk} -> {started_at(E.WORKER)}")
    check("login after the restart", login())
    al = req("GET", "/api/albums")["items"]
    check("restore: state of the backup (album created later is gone)", len(al) == albums_before
          and not any(a["name"] == "KS15 nach der Sicherung" for a in al), str([a["name"] for a in al]))
    check("restore: pre-restore backup listed", any(x["name"] == r["saved_before"] for x in req("GET", "/api/selfbackup")["items"]))
    d = req("GET", "/api/diagnose")
    check("after the restore: databases ok, worker running", d["integrity"]["index"]["ok"] and d["processes"]["worker"]["ok"], str(d["processes"]))


if __name__ == "__main__":
    main()
