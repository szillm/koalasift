#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Plain checks (no server) for 0.15: search terms (German -> English), text check of sensitive
pictures, MQTT packets, map helpers, retention of the own backups.

  python3 tests/test_015.py
"""
import datetime as dt
import json
import os
import socket
import sys
import tempfile
import threading
import time
from pathlib import Path

os.environ.setdefault("KS_SECRET_KEY", "test-secret-" + "x" * 20)
os.environ.setdefault("KS_DATA_DIR", tempfile.mkdtemp(prefix="ks-test-"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))

from koalasift import mapview, mqtt, search, selfbackup, sensitive  # noqa: E402

results = []


def check(name, cond, detail=""):
    results.append((name, bool(cond)))
    print(("PASS " if cond else "FAIL ") + name + (f"  ({detail})" if detail and not cond else ""), flush=True)


# ------------------------------------------------------------ search
T = search.translate
check("search: German word translated", T("Strand") == "beach", T("Strand"))
check("search: several words", T("Hund im Schnee") == "dog in the snow", T("Hund im Schnee"))
check("search: compound split", T("Geburtstagskuchen") == "birthday cake", T("Geburtstagskuchen"))
check("search: English stays English", T("dog on the beach") == "dog on the beach", T("dog on the beach"))
check("search: unknown word kept", T("Xylofonzz") == "xylofonzz", T("Xylofonzz"))
check("search: umlauts", T("Sonnenuntergang") == "sunset", T("Sonnenuntergang"))
check("search: prompt", search.prompt_for("Katze") == "a photo of cat", search.prompt_for("Katze"))
check("search: empty query", search.prompt_for("") == "" and T(None) == "")

# ------------------------------------------------------------ sensitive: text check
A = sensitive.analyse_text
r = A("Rechnung Nr. 4711\nIBAN DE89 3704 0044 0532 0130 00\nBetrag 12,50 EUR")
check("text: valid IBAN is a strong hit (document)", r["strong"].get("document") == 1, r)
check("text: keyword hits counted", r["hits"]["document"] >= 2, r)
r = A("IBAN DE00 3704 0044 0532 0130 00")
check("text: wrong IBAN check digits are no strong hit", "document" not in r["strong"], r)
r = A("VISA 4111 1111 1111 1111 valid thru 12/29")
check("text: Luhn-valid card number", r["strong"].get("bank_card") == 1, r)
r = A("Kundennummer 4111 1111 1111 1112")
check("text: card number with wrong check digit ignored", "bank_card" not in r["strong"], r)
r = A("P<DEUMUSTERMANN<<ERIKA<<<<<<<<<<<<<<<<<<<<<<\nC01X00T478DEU6408125F2702283<<<<<<<<<<<<<<<4")
check("text: passport machine zone", r["strong"].get("id_card") == 1, r)
r = A("Ihr Bestätigungscode lautet 482913")
check("text: code with digits counts as secret", r["hits"]["secret"] >= 1, r)
r = A("Rezept: 1x täglich, Arzt Dr. Beispiel, Apotheke")
check("text: prescription keywords", r["hits"]["prescription"] >= 2, r)
r = A("Sonniger Tag am See mit Freunden")
check("text: ordinary text gives nothing", not r["strong"] and not any(r["hits"].values()), r)
check("text: result holds numbers only, never the text",
      all(isinstance(v, int) for d in (r["hits"], r["strong"]) for v in d.values())
      and "See" not in json.dumps(A("Sonniger Tag am See")))

TH = sensitive.thresholds({})
J = sensitive.judge
check("judge: strong hit is certain", J(None, {"hits": {}, "strong": {"bank_card": 1}}, TH) == ("bank_card", "certain"))
check("judge: CLIP high + matching keyword is certain", J(("document", 0.8, 0.9), {"hits": {"document": 1}}, TH) == ("document", "certain"))
check("judge: CLIP only is suspect", J(("id_card", 0.5, 0.6), None, TH) == ("id_card", "suspect"))
check("judge: two keywords without CLIP are certain", J(None, {"hits": {"prescription": 2}}, TH) == ("prescription", "certain"))
check("judge: weak CLIP and no text: nothing", J(("document", 0.2, 0.2), {"hits": {}}, TH) is None)
check("judge: thresholds from settings", J(("id_card", 0.5, 0.6), None, sensitive.thresholds({"sensitive_clip_suspect": 0.6})) is None)

# ------------------------------------------------------------ MQTT packets against a tiny fake broker
check("mqtt: remaining length 0", mqtt._remaining(0) == b"\x00")
check("mqtt: remaining length 127", mqtt._remaining(127) == b"\x7f")
check("mqtt: remaining length 128", mqtt._remaining(128) == b"\x80\x01")
check("mqtt: remaining length 16383", mqtt._remaining(16383) == b"\xff\x7f")
check("mqtt: string prefix", mqtt._enc_str("ab") == b"\x00\x02ab")


def fake_broker(code=0):
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    got = {"data": b""}

    def run():
        c, _ = srv.accept()
        c.settimeout(3)
        buf = b""
        try:
            while len(buf) < 2:
                buf += c.recv(4096)
            c.sendall(bytes([0x20, 2, 0, code]))
            while True:
                chunk = c.recv(4096)
                if not chunk:
                    break
                buf += chunk
        except OSError:
            pass
        got["data"] = buf
        c.close()
        srv.close()
    t = threading.Thread(target=run, daemon=True)
    t.start()
    return srv.getsockname()[1], got, t


port, got, th = fake_broker()
cl = mqtt.Client("127.0.0.1", port, "ha-user", "s3cret-pw", client_id="ks-test")
check("mqtt: password never in repr", "s3cret" not in repr(cl) and "ha-user" not in repr(cl), repr(cl))
cl.connect(will=("koalasift/availability", "offline"))
cl.publish("koalasift/state", json.dumps({"inbox": 3}), retain=True)
cl.close()
th.join(3)
d = got["data"]
check("mqtt: CONNECT packet with protocol 4", d[:1] == b"\x10" and b"\x00\x04MQTT\x04" in d[:20], d[:20])
check("mqtt: flags user+password+will retain+clean", (d[d.index(b"MQTT") + 5]) == 0x80 | 0x40 | 0x20 | 0x04 | 0x02)
check("mqtt: retained PUBLISH sent", b"\x31" in d and b"koalasift/state" in d and b'{"inbox": 3}' in d)
check("mqtt: DISCONNECT at the end", d.endswith(b"\xe0\x00"))
port, got, th = fake_broker(code=5)
try:
    mqtt.Client("127.0.0.1", port, "u", "wrong").connect()
    check("mqtt: refused login raises", False)
except mqtt.MqttError as e:
    check("mqtt: refused login raises", "wrong" not in str(e), str(e))
th.join(3)
try:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    free = s.getsockname()[1]
    s.close()
    mqtt.Client("127.0.0.1", free, timeout=2).connect()
    check("mqtt: no broker raises", False)
except mqtt.MqttError:
    check("mqtt: no broker raises", True)
disc = mqtt.discovery("koalasift")
topics = [t for t, _ in disc]
check("mqtt: discovery topics", "homeassistant/sensor/koalasift/inbox/config" in topics
      and "homeassistant/binary_sensor/koalasift/scan_running/config" in topics and len(disc) >= 9, topics)
check("mqtt: discovery only uses the state topic", all(json.loads(p)["state_topic"] == "koalasift/state" for _, p in disc))

# ------------------------------------------------------------ map helpers
check("map: OSM url without custom is fine", mapview.check_url("") == "")
check("map: custom url with placeholders", mapview.check_url("https://tiles.example.org/{z}/{x}/{y}.png").startswith("https://"))
for bad in ("ftp://x/{z}/{x}/{y}", "https://x.org/tiles.png", "https://login@tiles/{z}/{x}/{y}", "javascript:alert(1)"):
    try:
        mapview.check_url(bad)
        check(f"map: bad url refused: {bad}", False)
    except mapview.MapError:
        check(f"map: bad url refused: {bad}", True)
check("map: bbox parsed", mapview.parse_bbox("38.6,-9.3,38.8,-9.0") == (38.6, -9.3, 38.8, -9.0))
check("map: bad bbox refused", mapview.parse_bbox("x") is None and mapview.parse_bbox("50,0,40,1") is None
      and mapview.parse_bbox("0,0,95,1") is None)
B = (38.6, -9.3, 38.8, -9.0)
check("map: point inside", mapview.in_bbox({"lat": 38.7, "lon": -9.1}, B))
check("map: point outside", not mapview.in_bbox({"lat": 40.0, "lon": -9.1}, B))
check("map: without position never inside", not mapview.in_bbox({"lat": None, "lon": None}, B))
check("map: box across the date line", mapview.in_bbox({"lat": 0, "lon": 179.5}, (-1, 179, 1, -179))
      and not mapview.in_bbox({"lat": 0, "lon": 0}, (-1, 179, 1, -179)))
check("map: own user agent", mapview.user_agent().startswith("KoalaSift/") and "github.com" in mapview.user_agent())

# ------------------------------------------------------------ own backups: names, schedule, retention
check("backup: name pattern", selfbackup.NAME_RE.match("koalasift-backup-20260512-031500.tar.gz")
      and selfbackup.NAME_RE.match("koalasift-backup-20260512-031500-pre-restore.tar.gz")
      and not selfbackup.NAME_RE.match("koalasift-backup-2026.tar.gz") and not selfbackup.NAME_RE.match("photo.jpg"))
check("backup: archive members whitelisted", selfbackup.MEMBERS_RE.match("index.db") and selfbackup.MEMBERS_RE.match("journal/a-1.jsonl")
      and not selfbackup.MEMBERS_RE.match("../etc/passwd") and not selfbackup.MEMBERS_RE.match("secret.key"))


def at(h, m, day=12):
    return time.mktime((2026, 5, day, h, m, 0, 0, 0, -1))


P = {"selfbackup_on": True, "selfbackup_time": "03:15", "selfbackup_day": ""}
check("backup: not due before 03:15", not selfbackup.due(P, at(3, 14)))
check("backup: due at 03:15", selfbackup.due(P, at(3, 15)))
check("backup: once a day", not selfbackup.due({**P, "selfbackup_day": "2026-05-12"}, at(9, 0)))
check("backup: off never due", not selfbackup.due({**P, "selfbackup_on": False}, at(9, 0)))
check("backup: switched on after the time waits for the next night", selfbackup.arm(P, at(9, 0)) == {"selfbackup_day": "2026-05-12"})

tgt = Path(tempfile.mkdtemp(prefix="ks-bk-"))
start = dt.datetime(2026, 5, 31, 3, 15)
for i in range(60):                                   # 60 nightly backups
    (tgt / f"koalasift-backup-{(start - dt.timedelta(days=i)).strftime('%Y%m%d-%H%M%S')}.tar.gz").write_bytes(b"x")
for i in range(7):                                    # 7 manual / pre-restore backups
    (tgt / f"koalasift-backup-{(start - dt.timedelta(days=i, hours=5)).strftime('%Y%m%d-%H%M%S')}-manual.tar.gz").write_bytes(b"x")
(tgt / "notes.txt").write_text("mine")
(tgt / "koalasift-backup-broken.tar.gz").write_bytes(b"x")
removed = selfbackup.prune(tgt)
left = sorted(n for n in os.listdir(tgt) if selfbackup.NAME_RE.match(n))
auto = [n for n in left if not n.endswith("-manual.tar.gz")]
manual = [n for n in left if n.endswith("-manual.tar.gz")]
check("backup: 7 daily + 4 weekly kept", len(auto) == 11, f"{len(auto)} {auto}")
check("backup: newest 7 days all kept", all(f"koalasift-backup-{(start - dt.timedelta(days=i)).strftime('%Y%m%d')}-031500.tar.gz" in auto for i in range(7)))
check("backup: weekly ones are from different weeks", len({dt.datetime.strptime(n[17:25], "%Y%m%d").isocalendar()[:2] for n in auto[:4]}) == 4, auto[:4])
check("backup: last 5 labelled kept", len(manual) == 5, manual)
check("backup: foreign files untouched", (tgt / "notes.txt").exists() and (tgt / "koalasift-backup-broken.tar.gz").exists())
check("backup: prune reports removed names", len(removed) == 60 + 7 - 11 - 5, len(removed))

failed = [r for r in results if not r[1]]
print(f"\n{len(results) - len(failed)}/{len(results)} checks passed")
sys.exit(1 if failed else 0)
