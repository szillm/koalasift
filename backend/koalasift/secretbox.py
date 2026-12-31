# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Stored credentials (WebDAV app passwords, backup service login): encrypted at rest.

Only the standard library is used: a key is derived from the instance secret
(data/state/secret.key or KS_SECRET_KEY) with HMAC-SHA256; the text is encrypted with an
HMAC-SHA256 key stream (counter mode, random 16 byte nonce) and authenticated with a separate
HMAC-SHA256 tag (encrypt-then-MAC). A changed or missing secret makes stored credentials
unreadable (they must be entered again) - they are never shown in the UI or written to a log.

Format: "ks1:" + urlsafe base64(nonce | ciphertext | tag).
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import os

PREFIX = "ks1:"


def _keys() -> tuple[bytes, bytes]:
    from .auth import _secret_key
    root = _secret_key()
    root = root.encode() if isinstance(root, str) else root
    enc = hmac.new(root, b"koalasift-credentials-enc", hashlib.sha256).digest()
    mac = hmac.new(root, b"koalasift-credentials-mac", hashlib.sha256).digest()
    return enc, mac


def _stream(key: bytes, nonce: bytes, n: int) -> bytes:
    out = bytearray()
    ctr = 0
    while len(out) < n:
        out += hmac.new(key, nonce + ctr.to_bytes(8, "big"), hashlib.sha256).digest()
        ctr += 1
    return bytes(out[:n])


def encrypt(text: str) -> str:
    if not text:
        return ""
    enc, mac = _keys()
    nonce = os.urandom(16)
    data = text.encode("utf-8")
    ct = bytes(a ^ b for a, b in zip(data, _stream(enc, nonce, len(data))))
    tag = hmac.new(mac, nonce + ct, hashlib.sha256).digest()
    return PREFIX + base64.urlsafe_b64encode(nonce + ct + tag).decode()


def decrypt(blob: str) -> str:
    """The stored text; "" when empty, not readable (other secret) or tampered with."""
    if not blob or not blob.startswith(PREFIX):
        return ""
    try:
        raw = base64.urlsafe_b64decode(blob[len(PREFIX):].encode())
    except (ValueError, TypeError):
        return ""
    if len(raw) < 48:
        return ""
    nonce, ct, tag = raw[:16], raw[16:-32], raw[-32:]
    enc, mac = _keys()
    if not hmac.compare_digest(tag, hmac.new(mac, nonce + ct, hashlib.sha256).digest()):
        return ""
    return bytes(a ^ b for a, b in zip(ct, _stream(enc, nonce, len(ct)))).decode("utf-8", "replace")


def is_set(blob: str) -> bool:
    return bool(blob) and blob.startswith(PREFIX)
