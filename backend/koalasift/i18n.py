# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Server-side texts in English and German.

- ``tr(key, **params)`` returns the text in the language of the current request (set by the
  HTTP middleware from the user's choice, KS_DEFAULT_LANGUAGE or the browser).
- ``M(key, **params)`` is for texts that are stored and shown later (job messages written by
  the worker, reasons in the database): it returns a marker string; ``render()`` turns it into
  the text of the language of whoever reads it. Plain strings pass ``render()`` unchanged.
- Integers in params are formatted with the thousands separator of the language.

Dictionaries: backend/koalasift/locales/en.json and de.json (same keys, tested).
"""
from __future__ import annotations

import contextvars
import json
import os
import re
from pathlib import Path

LANGS = ("en", "de")
_DIR = Path(__file__).with_name("locales")
_cache: dict[str, dict[str, str]] = {}
MARK = "\x1ei18n:"

LANG: contextvars.ContextVar[str] = contextvars.ContextVar("ks_lang", default="")


def default_language() -> str:
    v = (os.environ.get("KS_DEFAULT_LANGUAGE") or "").strip().lower()[:2]
    return v if v in LANGS else ""


def pick(accept: str | None, choice: str | None = None) -> str:
    """Language for a request: saved choice > KS_DEFAULT_LANGUAGE > browser > English."""
    if choice in LANGS:
        return choice
    d = default_language()
    if d:
        return d
    for part in (accept or "").split(","):
        code = part.split(";")[0].strip().lower()[:2]
        if code in LANGS:
            return code
    return "en"


def current() -> str:
    return LANG.get() or default_language() or "en"


def _dict(lang: str) -> dict[str, str]:
    if lang not in _cache:
        try:
            _cache[lang] = json.loads((_DIR / f"{lang}.json").read_text(encoding="utf-8"))
        except OSError:
            _cache[lang] = {}
    return _cache[lang]


def num(n: int | float, lang: str | None = None) -> str:
    lang = lang or current()
    if isinstance(n, float) and not n.is_integer():
        s = f"{n:,.1f}"
    else:
        s = f"{int(n):,}"
    return s.replace(",", ".") if lang == "de" else s


def _fmt(text: str, params: dict, lang: str) -> str:
    def rep(m):
        k = m.group(1)
        if k not in params:
            return m.group(0)
        v = params[k]
        if isinstance(v, bool):
            return str(v)
        if isinstance(v, (int, float)):
            return num(v, lang)
        return render(v, lang) if isinstance(v, str) else str(v)
    return re.sub(r"\{(\w+)\}", rep, text)


def text(key: str, lang: str | None, params: dict) -> str:
    lang = lang or current()
    t = _dict(lang).get(key) or _dict("en").get(key) or key
    return _fmt(t, params, lang)


def tr(key: str, /, **params) -> str:
    """Text in the language of the current request (any param names, also 'key' or 'lang')."""
    return text(key, None, params)


def M(key: str, /, **params) -> str:
    """Marker for a text that is translated when it is shown."""
    return MARK + json.dumps({"k": key, "p": params}, ensure_ascii=False, separators=(",", ":"))


def render(s, lang: str | None = None):
    """Translate stored markers (also several, joined with other text); others unchanged."""
    if not isinstance(s, str) or MARK not in s:
        return s
    out, rest = [], s
    while MARK in rest:
        pre, _, rest = rest.partition(MARK)
        out.append(pre)
        try:
            obj, end = json.JSONDecoder().raw_decode(rest)
            out.append(text(obj["k"], lang, obj.get("p", {})))
            rest = rest[end:]
        except (ValueError, KeyError, TypeError):
            out.append(rest)
            rest = ""
    out.append(rest)
    return "".join(out)
