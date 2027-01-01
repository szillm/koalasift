# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""MQTT status for Home Assistant (optional, off by default).

A small MQTT 3.1.1 publisher (standard library only: CONNECT, PUBLISH QoS 0, DISCONNECT, plain
TCP or TLS). The worker publishes, when something changed and at least every 10 minutes:

  <prefix>/state        JSON: inbox, to_review, scan_running, last_scan, last_scan_result,
                        version, latest_version, last_backup, last_own_backup   (retained)
  <prefix>/availability "online"                                                  (retained)
  <prefix>/event        JSON after every finished scan (the nightly one too): kind, result,
                        new, moved, gone, scheduled, at                           (not retained)

plus Home Assistant discovery config messages below homeassistant/ (retained), so the sensors appear
by themselves. Only numbers, times, version strings and a short result word are sent - never
file names, paths, picture contents or personal names. The password is stored encrypted.
"""
from __future__ import annotations

import json
import logging
import socket
import ssl
import struct
import time

from .db import get_con, get_prefs, set_prefs
from .i18n import M

log = logging.getLogger("koalasift.mqtt")
_last = {"payload": None, "at": 0.0, "disc": None}
SENSORS = [  # key, name (en), device class, unit, icon
    ("inbox", "New in inbox", None, None, "mdi:inbox-arrow-down"),
    ("to_review", "To review", None, None, "mdi:image-search"),
    ("last_scan", "Last scan", "timestamp", None, "mdi:magnify-scan"),
    ("last_scan_result", "Last scan result", None, None, "mdi:check-circle-outline"),
    ("version", "Installed version", None, None, "mdi:package-variant"),
    ("latest_version", "Available version", None, None, "mdi:package-up"),
    ("last_backup", "Last backup", "timestamp", None, "mdi:backup-restore"),
    ("last_own_backup", "Last KoalaSift data backup", "timestamp", None, "mdi:database-export"),
]


EXPIRE = 1800   # seconds: the state is sent at least every 10 minutes; older values show as unavailable
# (a clean disconnect does not send the "offline" will, so a stopped KoalaSift would look online)


class MqttError(ValueError):
    pass


def _enc_str(s: str) -> bytes:
    b = s.encode()
    return struct.pack("!H", len(b)) + b


def _remaining(n: int) -> bytes:
    out = bytearray()
    while True:
        d, n = n % 128, n // 128
        out.append(d | (0x80 if n else 0))
        if not n:
            return bytes(out)


class Client:
    def __init__(self, host: str, port: int = 1883, user: str = "", password: str = "", tls: bool = False,
                 client_id: str = "koalasift", timeout: float = 8.0, insecure: bool = False):
        self.host, self.port, self.user, self.password = host, int(port), user or "", password or ""
        self.tls, self.client_id, self.timeout, self.insecure = tls, client_id, timeout, insecure
        self.sock = None

    def __repr__(self) -> str:                      # never shows the password
        return f"<mqtt {self.host}:{self.port} tls={self.tls}>"

    def connect(self, will: tuple[str, str] | None = None) -> None:
        try:
            raw = socket.create_connection((self.host, self.port), timeout=self.timeout)
        except OSError as e:
            raise MqttError(M("mqtt.no_connection", error=e.strerror or type(e).__name__)) from None
        if self.tls:
            ctx = ssl.create_default_context()
            if self.insecure:
                ctx.check_hostname = False
                ctx.verify_mode = ssl.CERT_NONE
            try:
                raw = ctx.wrap_socket(raw, server_hostname=self.host)
            except (ssl.SSLError, OSError) as e:
                raw.close()
                raise MqttError(M("mqtt.tls_failed", error=type(e).__name__)) from None
        self.sock = raw
        flags = 0x02                                 # clean session
        payload = _enc_str(self.client_id)
        if will:
            flags |= 0x04 | 0x20                     # will, will retain, QoS 0
            payload += _enc_str(will[0]) + _enc_str(will[1])
        if self.user:
            flags |= 0x80
            payload += _enc_str(self.user)
            if self.password:
                flags |= 0x40
                payload += _enc_str(self.password)
        var = _enc_str("MQTT") + bytes([4, flags]) + struct.pack("!H", 60)
        body = var + payload
        self.sock.sendall(bytes([0x10]) + _remaining(len(body)) + body)
        try:
            ack = self._read(4)
        except OSError:
            self.close()
            raise MqttError(M("mqtt.no_answer")) from None
        if len(ack) < 4 or ack[0] != 0x20:
            self.close()
            raise MqttError(M("mqtt.no_answer"))
        if ack[3] != 0:
            self.close()
            raise MqttError(M("mqtt.refused_auth") if ack[3] in (4, 5) else M("mqtt.refused", code=ack[3]))

    def _read(self, n: int) -> bytes:
        buf = b""
        while len(buf) < n:
            chunk = self.sock.recv(n - len(buf))
            if not chunk:
                break
            buf += chunk
        return buf

    def publish(self, topic: str, payload: str, retain: bool = False) -> None:
        body = _enc_str(topic) + payload.encode()
        self.sock.sendall(bytes([0x30 | (0x01 if retain else 0)]) + _remaining(len(body)) + body)

    def close(self) -> None:
        if self.sock:
            try:
                self.sock.sendall(b"\xe0\x00")       # DISCONNECT
            except OSError:
                pass
            try:
                self.sock.close()
            except OSError:
                pass
            self.sock = None


# ---------------------------------------------------------------- settings
def config(con=None) -> dict:
    from .backup import _cred
    con = con or get_con()
    p = get_prefs(con)
    cred = _cred(con, "mqtt")
    return {"on": bool(p.get("mqtt_on")), "host": p.get("mqtt_host") or "", "port": int(p.get("mqtt_port") or 1883),
            "tls": bool(p.get("mqtt_tls")), "prefix": p.get("mqtt_prefix") or "koalasift",
            "discovery": bool(p.get("mqtt_discovery", True)), "user": cred["user"], "has_password": bool(cred["password"])}


def _check(body: dict) -> dict:
    vals = {}
    if "host" in body:
        h = str(body.get("host") or "").strip()
        if h and (len(h) > 253 or any(c in h for c in "/ @:?#")):
            raise MqttError(M("mqtt.bad_host"))
        vals["mqtt_host"] = h
    if "port" in body:
        try:
            port = int(body.get("port") or 1883)
        except (TypeError, ValueError):
            raise MqttError(M("mqtt.bad_port")) from None
        if not 0 < port < 65536:
            raise MqttError(M("mqtt.bad_port"))
        vals["mqtt_port"] = port
    if "prefix" in body:
        pre = str(body.get("prefix") or "koalasift").strip().strip("/")
        if not pre or any(c in pre for c in "#+ ") or len(pre) > 80:
            raise MqttError(M("mqtt.bad_prefix"))
        vals["mqtt_prefix"] = pre
    for k in ("on", "tls", "discovery"):
        if k in body:
            vals["mqtt_" + k] = bool(body.get(k))
    return vals


def save(body: dict, con=None) -> dict:
    from .backup import save_cred
    con = con or get_con()
    vals = _check(body)
    if vals.get("mqtt_on") and not (vals.get("mqtt_host") or get_prefs(con).get("mqtt_host")):
        raise MqttError(M("mqtt.bad_host"))
    set_prefs(vals, con)
    if "user" in body or "password" in body:
        save_cred(con, "mqtt", body.get("user"), body.get("password"))
    _last.update(payload=None, disc=None)
    return config(con)


def _client(con, body: dict | None = None) -> Client:
    from .backup import _cred
    c = config(con)
    b = body or {}
    host = (b.get("host") if b.get("host") is not None else c["host"]) or ""
    if not host:
        raise MqttError(M("mqtt.bad_host"))
    _check({k: b[k] for k in ("host", "port") if k in b})
    cred = _cred(con, "mqtt")
    user = b.get("user") if b.get("user") is not None else cred["user"]
    pw = b.get("password") or cred["password"]
    return Client(host, int(b.get("port") or c["port"]), user, pw, bool(b.get("tls", c["tls"])),
                  client_id="koalasift-" + (c["prefix"].replace("/", "-")))


def test(body: dict | None = None, con=None) -> dict:
    """Connection test (also with values not saved yet)."""
    con = con or get_con()
    cl = _client(con, body)
    cl.connect()
    cl.close()
    return {"ok": True}


# ---------------------------------------------------------------- values
def state(con=None) -> dict:
    from . import backup, inbox, selfbackup, updates
    from .version import VERSION
    con = con or get_con()
    out: dict = {"version": VERSION}
    try:
        out["inbox"] = len(inbox.new_files(con))
    except Exception:
        out["inbox"] = None
    try:
        from . import bins
        out["to_review"] = _to_review(con, bins)
    except Exception:
        out["to_review"] = None
    r = con.execute("SELECT status, finished_at, message FROM jobs WHERE kind='scan' AND status IN ('done','error','cancelled') "
                    "ORDER BY id DESC LIMIT 1").fetchone()
    out["last_scan"] = _iso(r["finished_at"]) if r else None
    out["last_scan_result"] = ("ok" if r["status"] == "done" else r["status"]) if r else None
    out["scan_running"] = "ON" if con.execute("SELECT 1 FROM jobs WHERE kind='scan' AND status IN ('queued','running','paused') LIMIT 1").fetchone() else "OFF"
    try:
        u = updates.status(background=True) if get_prefs(con).get("update_check") == "on" else {}
        out["latest_version"] = u.get("latest") or None
    except Exception:
        out["latest_version"] = None
    try:
        b = backup.status(con)
        out["last_backup"] = _iso(b.get("last")) if b.get("configured") else None
    except Exception:
        out["last_backup"] = None
    out["last_own_backup"] = _iso(selfbackup.status(con).get("last"))
    return out


def _to_review(con, bins) -> int:
    reviewed = {p for (p,) in con.execute("SELECT path FROM st.file_flags WHERE flag='reviewed'")}
    binned = bins.paths(con)
    from .catalog import get_catalog
    return sum(1 for f in get_catalog().files.values() if f["path"] not in reviewed and f["path"] not in binned)


def _iso(ts) -> str | None:
    if not ts:
        return None
    return time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(float(ts)))


def discovery(prefix: str, node: str = "koalasift") -> list[tuple[str, str]]:
    from .version import VERSION
    dev = {"identifiers": [node], "name": "KoalaSift", "manufacturer": "KoalaSift", "sw_version": VERSION}
    out = []
    for key, name, dc, unit, icon in SENSORS:
        cfg = {"name": name, "unique_id": f"{node}_{key}", "state_topic": f"{prefix}/state",
               "value_template": "{{ value_json.%s }}" % key, "availability_topic": f"{prefix}/availability",
               "icon": icon, "device": dev, "expire_after": EXPIRE}
        if dc:
            cfg["device_class"] = dc
        if unit:
            cfg["unit_of_measurement"] = unit
        if key in ("inbox", "to_review"):
            cfg["state_class"] = "measurement"
        out.append((f"homeassistant/sensor/{node}/{key}/config", json.dumps(cfg)))
    out.append((f"homeassistant/binary_sensor/{node}/scan_running/config", json.dumps({
        "name": "Scan running", "unique_id": f"{node}_scan_running", "state_topic": f"{prefix}/state",
        "value_template": "{{ value_json.scan_running }}", "payload_on": "ON", "payload_off": "OFF",
        "device_class": "running", "availability_topic": f"{prefix}/availability", "device": dev,
        "expire_after": EXPIRE})))
    return out


def publish(con=None, force: bool = False, event: dict | None = None) -> bool:
    """Publish the state when it changed (or every 10 minutes, or force) and an optional event.
    Returns True when something was sent. Errors are logged without details of the login."""
    con = con or get_con()
    c = config(con)
    if not c["on"] or not c["host"]:
        return False
    st = state(con)
    payload = json.dumps(st, sort_keys=True)
    if not force and not event and payload == _last["payload"] and time.time() - _last["at"] < 600:
        return False
    try:
        cl = _client(con)
        cl.connect(will=(f"{c['prefix']}/availability", "offline"))
        try:
            if c["discovery"] and (force or _last["disc"] != c["prefix"]):
                for topic, cfg in discovery(c["prefix"]):
                    cl.publish(topic, cfg, retain=True)
                _last["disc"] = c["prefix"]
            cl.publish(f"{c['prefix']}/availability", "online", retain=True)
            cl.publish(f"{c['prefix']}/state", payload, retain=True)
            if event:
                cl.publish(f"{c['prefix']}/event", json.dumps(event, sort_keys=True))
        finally:
            cl.close()
    except (MqttError, OSError) as e:
        set_prefs({"mqtt_last_error": str(e)[:200]}, con)
        log.warning("MQTT publish failed: %s", e)
        return False
    _last.update(payload=payload, at=time.time())
    set_prefs({"mqtt_last_ok": time.time(), "mqtt_last_error": ""}, con)
    return True


def heartbeat(con) -> bool:
    """During a long job (no idle loop): send the last state again with the current job flag, at
    most every 9 minutes, so the sensors do not expire. Cheap: no catalog, no counting."""
    c = config(con)
    if not c["on"] or not c["host"] or time.time() - _last["at"] < 540:
        return False
    if not _last["payload"]:
        _last["at"] = time.time()
        return publish(con, force=True)             # once: the full state
    st = json.loads(_last["payload"])
    from .version import VERSION
    st["version"] = VERSION
    st["scan_running"] = "ON" if con.execute("SELECT 1 FROM jobs WHERE kind='scan' AND status IN ('queued','running','paused') LIMIT 1").fetchone() else "OFF"
    _last["at"] = time.time()                       # also after an error: no retry storm
    try:
        cl = _client(con)
        cl.connect(will=(f"{c['prefix']}/availability", "offline"))
        try:
            cl.publish(f"{c['prefix']}/availability", "online", retain=True)
            cl.publish(f"{c['prefix']}/state", json.dumps(st, sort_keys=True), retain=True)
        finally:
            cl.close()
    except (MqttError, OSError) as e:
        log.warning("MQTT heartbeat failed: %s", e)
        return False
    return True


def scan_event(con, job_row: dict, new: int, moved: int, gone: int) -> bool:
    params = {}
    try:
        params = json.loads(job_row.get("params") or "{}")
    except (TypeError, ValueError):
        pass
    ev = {"kind": "scan_done", "result": "ok", "new": new, "moved": moved, "gone": gone,
          "scheduled": bool(params.get("scheduled")), "at": _iso(time.time())}
    return publish(con, force=True, event=ev)
