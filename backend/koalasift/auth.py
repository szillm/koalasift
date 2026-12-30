# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Single-user authentication: first-run setup, argon2 password hash, signed session cookie.

The account lives in data/state/auth.json (username, argon2id hash, session epoch).
Changing or resetting the password bumps the epoch, which invalidates all existing sessions.

Reset from the host (forgotten password):
    docker compose exec koalasift python -m koalasift.auth reset-password
    docker compose exec koalasift python -m koalasift.auth remove-user   # back to the setup page
"""
from __future__ import annotations

import argparse
import getpass
import hmac
import json
import os
import re
import secrets
import sys
import threading
import time
from collections import defaultdict, deque
from pathlib import Path

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from itsdangerous import BadSignature, SignatureExpired, TimestampSigner

from .config import settings
from .i18n import tr

MIN_PASSWORD = 10
USERNAME_RE = re.compile(r"^[A-Za-z0-9._@-]{3,64}$")

_ph = PasswordHasher()  # argon2id with library defaults
_lock = threading.Lock()
_cache: dict = {"mtime": None, "data": None}


def _state_dir() -> Path:
    return Path(settings.data_dir) / "state"


def _auth_file() -> Path:
    return _state_dir() / "auth.json"


def _write_private(path: Path, text: str) -> None:
    """Atomic write, readable only by the owner (the service user)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as fh:
        fh.write(text)
        fh.flush()
        os.fsync(fh.fileno())
    if os.getuid() == 0:  # CLI run via `docker compose exec` (root): hand the file to the service user
        os.chown(tmp, settings.file_uid, settings.file_gid)
    os.replace(tmp, path)


# ---------------------------------------------------------------- secret key
def _secret_key() -> str:
    if settings.secret_key:
        return settings.secret_key
    p = _state_dir() / "secret.key"
    try:
        return p.read_text().strip()
    except FileNotFoundError:
        key = secrets.token_hex(32)
        _write_private(p, key)
        return key


_signer: TimestampSigner | None = None


def signer() -> TimestampSigner:
    global _signer
    if _signer is None:
        _signer = TimestampSigner(_secret_key(), salt="koalasift-session")
    return _signer


# ---------------------------------------------------------------- account
def load() -> dict | None:
    p = _auth_file()
    try:
        mtime = p.stat().st_mtime_ns
    except FileNotFoundError:
        _cache.update(mtime=None, data=None)
        return None
    if _cache["mtime"] != mtime:
        _cache.update(mtime=mtime, data=json.loads(p.read_text()))
    return _cache["data"]


def _save(data: dict) -> None:
    _write_private(_auth_file(), json.dumps(data, indent=2))
    _cache.update(mtime=None, data=None)


def setup_needed() -> bool:
    return load() is None


def check_new_password(pw: str, pw2: str) -> str | None:
    if pw != pw2:
        return tr("auth.passwords_differ")
    if len(pw) < MIN_PASSWORD:
        return tr("auth.password_too_short", n=MIN_PASSWORD)
    return None


def create_user(username: str, pw: str, pw2: str) -> dict:
    """First-run setup. Raises ValueError on invalid input, FileExistsError if a user exists."""
    username = username.strip()
    if not USERNAME_RE.match(username):
        raise ValueError(tr("auth.username_invalid"))
    err = check_new_password(pw, pw2)
    if err:
        raise ValueError(err)
    with _lock:
        if load() is not None:
            raise FileExistsError("user exists")
        data = {"username": username, "hash": _ph.hash(pw), "epoch": 1,
                "created": time.strftime("%Y-%m-%dT%H:%M:%S"), "changed": None}
        _save(data)
    return data


def verify(username: str, pw: str) -> bool:
    data = load()
    if not data:
        _ph.hash("timing-equaliser")  # same cost as a real check
        return False
    user_ok = hmac.compare_digest(username.strip().encode(), data["username"].encode())
    try:
        pw_ok = _ph.verify(data["hash"], pw)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        pw_ok = False
    if user_ok and pw_ok and _ph.check_needs_rehash(data["hash"]):
        with _lock:
            data = dict(data, hash=_ph.hash(pw))
            _save(data)
    return user_ok and pw_ok


def set_password(pw: str) -> dict:
    with _lock:
        data = load()
        if not data:
            raise FileNotFoundError("no user")
        data = dict(data, hash=_ph.hash(pw), epoch=int(data.get("epoch", 1)) + 1,
                    changed=time.strftime("%Y-%m-%dT%H:%M:%S"))
        _save(data)
    return data


def remove_user() -> bool:
    with _lock:
        try:
            _auth_file().unlink()
        except FileNotFoundError:
            return False
        _cache.update(mtime=None, data=None)
        return True


# ---------------------------------------------------------------- sessions
def make_token(data: dict) -> str:
    return signer().sign(f"{data['username']}:{data['epoch']}").decode()


def session_user(token: str | None) -> str | None:
    if not token:
        return None
    data = load()
    if not data:
        return None
    try:
        raw = signer().unsign(token, max_age=settings.session_hours * 3600).decode()
    except (BadSignature, SignatureExpired):
        return None
    user, _, epoch = raw.rpartition(":")
    if hmac.compare_digest(user, data["username"]) and epoch == str(data["epoch"]):
        return user
    return None


# ---------------------------------------------------------------- brute force brake
class Throttle:
    """Failed attempts per client IP (10 per 5 min) and in total (30 per 5 min)."""
    WINDOW, PER_IP, TOTAL = 300, 10, 30

    def __init__(self) -> None:
        self.ip: dict[str, deque] = defaultdict(deque)
        self.all: deque = deque()
        self.lock = threading.Lock()

    def _trim(self, q: deque, now: float) -> None:
        while q and now - q[0] > self.WINDOW:
            q.popleft()

    def blocked(self, ip: str) -> int:
        """Seconds to wait, 0 if allowed."""
        now = time.time()
        with self.lock:
            q = self.ip[ip]
            self._trim(q, now)
            self._trim(self.all, now)
            if len(q) >= self.PER_IP:
                return int(self.WINDOW - (now - q[0])) + 1
            if len(self.all) >= self.TOTAL:
                return int(self.WINDOW - (now - self.all[0])) + 1
            return 0

    def fail(self, ip: str) -> None:
        now = time.time()
        with self.lock:
            self.ip[ip].append(now)
            self.all.append(now)

    def ok(self, ip: str) -> None:
        with self.lock:
            self.ip.pop(ip, None)


throttle = Throttle()


# ---------------------------------------------------------------- CLI
def _ask_password(stdin: bool) -> str:
    if stdin:
        lines = sys.stdin.read().splitlines()
        pw, pw2 = (lines + ["", ""])[:2]
        pw2 = pw2 or pw
    else:
        pw = getpass.getpass(tr("auth.cli_new_password"))
        pw2 = getpass.getpass(tr("auth.cli_repeat"))
    err = check_new_password(pw, pw2)
    if err:
        sys.exit(err)
    return pw


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="python -m koalasift.auth", description="KoalaSift account maintenance")
    sub = ap.add_subparsers(dest="cmd", required=True)
    rp = sub.add_parser("reset-password", help="set a new password (logs out all sessions)")
    rp.add_argument("--stdin", action="store_true", help="read the password from stdin (one or two lines)")
    sub.add_parser("remove-user", help="delete the account; the setup page appears again")
    sub.add_parser("status", help="show whether an account exists")
    args = ap.parse_args(argv)

    data = load()
    if args.cmd == "status":
        print(tr("auth.cli_user", user=data["username"]) if data else tr("auth.cli_no_user_setup_active"))
    elif args.cmd == "reset-password":
        if not data:
            sys.exit(tr("auth.cli_no_user_use_setup"))
        set_password(_ask_password(args.stdin))
        print(tr("auth.cli_password_changed", user=data["username"]))
    elif args.cmd == "remove-user":
        print(tr("auth.cli_user_removed") if remove_user()
              else tr("auth.cli_no_user_existed"))


if __name__ == "__main__":
    main()
