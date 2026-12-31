# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""File names of exported copies (album export and curated library).

Only the copies get the new names, never the originals. A naming is a small dict:

  preset     original | nr_original | datetime_original | datetime | album_nr | nr_date | custom
  template   own template for "custom", placeholders in English or German:
             {nr} {original} {date} {time} {year} {month} {day} {album} {event} {place} {person} {camera}
             {Nr} {Original} {Datum} {Uhrzeit} {Jahr} {Monat} {Tag} {Album} {Ereignis} {Ort} {Person} {Kamera}
  numbering  order (album order) | date (capture date)
  start      first number (default 1)
  digits     2..4 (01 / 001 / 0001)
  date_fmt   ymd (2023-05-12) | dmy (12-05-2023) | compact (20230512)
  sep        "_" | "-" | " "  (between the parts of the ready-made patterns)
  lower_ext  lower case file extension
  no_date    mtime (modification date, marked with "mod-") | original (original name)

Names are cleaned for NTFS, exFAT and FAT32 (no reserved characters, no device names, no
trailing dots or spaces) and limited in length. Conflicts are solved by the caller with " (2)".
"""
from __future__ import annotations

import datetime as _dt
import os
import re

from .i18n import M

PRESETS = {
    "original": "{original}",
    "nr_original": "{nr}{sep}{original}",
    "datetime_original": "{date}{sep}{time}{sep}{original}",
    "datetime": "{date}{sep}{time}",
    "album_nr": "{album}{sep}{nr}",
    "nr_date": "{nr}{sep}{date}",
}
TOKENS = ("nr", "original", "date", "time", "year", "month", "day", "album", "event", "place", "person", "camera")
GERMAN = {"Nr": "nr", "Original": "original", "Datum": "date", "Uhrzeit": "time", "Jahr": "year", "Monat": "month",
          "Tag": "day", "Album": "album", "Ereignis": "event", "Ort": "place", "Person": "person", "Kamera": "camera"}
SEPS = ("_", "-", " ")
DATE_FMTS = ("ymd", "dmy", "compact")
DEFAULT = {"preset": "original", "template": "", "numbering": "order", "start": 1, "digits": 3,
           "date_fmt": "ymd", "sep": "_", "lower_ext": False, "no_date": "mtime"}
MAX_LEN = 120                  # characters of a file name (paths on Windows stay well below 260)
NO_DATE_MARK = "mod-"          # a date taken from the modification time is marked like this

_BAD = re.compile(r'[\\/:*?"<>|\x00-\x1f\x7f]')
_RESERVED = re.compile(r"^(con|prn|aux|nul|com[1-9]|lpt[1-9])(\..*)?$", re.I)


class NamingError(ValueError):
    """Messages are i18n markers (M())."""


def _canon(template: str) -> str:
    """German placeholders -> English ones."""
    return re.sub(r"{([^{}]*)}", lambda m: "{" + GERMAN.get(m.group(1), m.group(1).lower()) + "}", template or "")


def normalize(cfg: dict | None) -> dict:
    """A checked naming (unknown keys dropped, bad values refused)."""
    c = dict(DEFAULT)
    for k, v in (cfg or {}).items():
        if k in DEFAULT and v is not None:
            c[k] = v
    if c["preset"] not in PRESETS and c["preset"] != "custom":
        raise NamingError(M("naming.bad_preset"))
    if c["numbering"] not in ("order", "date"):
        raise NamingError(M("naming.bad_value", key="numbering"))
    try:
        c["start"] = max(0, min(999999, int(c["start"])))
        c["digits"] = max(1, min(6, int(c["digits"])))
    except (TypeError, ValueError):
        raise NamingError(M("naming.bad_value", key="start/digits")) from None
    if c["date_fmt"] not in DATE_FMTS:
        raise NamingError(M("naming.bad_value", key="date_fmt"))
    if c["sep"] not in SEPS:
        raise NamingError(M("naming.bad_value", key="sep"))
    if c["no_date"] not in ("mtime", "original"):
        raise NamingError(M("naming.bad_value", key="no_date"))
    c["lower_ext"] = bool(c["lower_ext"])
    c["template"] = str(c["template"] or "")[:200]
    if c["preset"] == "custom":
        t = _canon(c["template"])
        names = re.findall(r"{([^{}]*)}", t)
        bad = [n for n in names if n not in TOKENS]
        if bad:
            raise NamingError(M("naming.bad_token", token=bad[0]))
        if not names:
            raise NamingError(M("naming.no_token"))
        if "/" in t or "\\" in t:
            raise NamingError(M("naming.no_folders"))
    return c


def template_of(c: dict) -> str:
    return _canon(c["template"]) if c["preset"] == "custom" else PRESETS[c["preset"]]


def is_original(c: dict | None) -> bool:
    return not c or (c.get("preset") or "original") == "original" and not c.get("lower_ext")


def clean(s: str, limit: int = MAX_LEN) -> str:
    """One file name for NTFS, exFAT and FAT32: reserved characters become "-", no " · ",
    no trailing dots or spaces, no device names, at most `limit` characters (extension kept)."""
    s = s.replace(" · ", " - ").replace("·", "-")
    s = _BAD.sub("-", s)
    s = re.sub(r"\s+", " ", s).strip(" .")
    if _RESERVED.match(s):
        s = "_" + s
    if len(s) > limit:
        stem, ext = os.path.splitext(s)
        s = stem[: max(1, limit - len(ext))].rstrip(" .") + ext
    return s or "_"


def _when(f: dict) -> tuple[_dt.datetime | None, bool]:
    """Capture time, else the modification time (second value True = taken from mtime)."""
    t = (f.get("taken_at") or "").replace("T", " ").strip()
    for n, fmt in ((19, "%Y-%m-%d %H:%M:%S"), (16, "%Y-%m-%d %H:%M"), (10, "%Y-%m-%d")):
        try:
            return _dt.datetime.strptime(t[:n], fmt), False
        except ValueError:
            continue
    if f.get("mtime"):
        try:
            return _dt.datetime.fromtimestamp(float(f["mtime"])), True
        except (OverflowError, OSError, ValueError):
            pass
    return None, True


def _date(d: _dt.datetime, fmt: str) -> str:
    return d.strftime({"ymd": "%Y-%m-%d", "dmy": "%d-%m-%Y", "compact": "%Y%m%d"}[fmt])


def numbers(files: list[dict], c: dict) -> dict:
    """file id -> number: album order or capture date (files without date at the end)."""
    order = list(files)
    if c["numbering"] == "date":
        order.sort(key=lambda f: (_when(f)[0] is None, _when(f)[0] or _dt.datetime.max))
    return {f["id"]: c["start"] + i for i, f in enumerate(order)}


def name(f: dict, c: dict, nr: int, ctx: dict | None = None) -> str:
    """The new file name (stem + extension) of one picture or video. ctx: album, event,
    place, person (already plain texts)."""
    ctx = ctx or {}
    orig_stem, ext = os.path.splitext(f["name"])
    if c["lower_ext"]:
        ext = ext.lower()
    t = template_of(c)
    when, from_mtime = _when(f)
    needs_date = any("{" + k + "}" in t for k in ("date", "time", "year", "month", "day"))
    if needs_date and (when is None or from_mtime) and c["no_date"] == "original":
        return clean(orig_stem + ext)
    mark = NO_DATE_MARK if from_mtime and when is not None else ""
    vals = {
        "nr": f"{nr:0{c['digits']}d}",
        "original": orig_stem,
        "date": mark + _date(when, c["date_fmt"]) if when else "",
        "time": when.strftime("%H-%M-%S") if when else "",
        "year": when.strftime("%Y") if when else "",
        "month": when.strftime("%m") if when else "",
        "day": when.strftime("%d") if when else "",
        "album": re.sub(r"\s+", "-", (ctx.get("album") or "").strip()),
        "event": ctx.get("event") or "",
        "place": ctx.get("place") or "",
        "person": ctx.get("person") or "",
        "camera": " ".join(x for x in (f.get("make"), f.get("model")) if x).strip(),
    }
    stem = t.replace("{sep}", c["sep"])
    for k in TOKENS:
        stem = stem.replace("{" + k + "}", vals[k])
    # parts that stayed empty must not leave double or dangling separators
    sep = re.escape(c["sep"]) if c["preset"] != "custom" else r"[_\- ]"
    stem = re.sub(rf"({sep}){{2,}}", lambda m: m.group(0)[0], stem).strip("_- ")
    if not stem:
        stem = orig_stem
    return clean(stem + ext, MAX_LEN)


def companion_rel(main_src_name: str, comp_src: str, new_rel: str) -> str:
    """IMG_1.xmp -> <new stem>.xmp, IMG_1.jpg.xmp -> <new name>.xmp, IMG_1.MOV -> <new stem>.MOV"""
    cext = os.path.splitext(comp_src)[1]
    full = comp_src.lower().endswith(main_src_name.lower() + cext.lower())
    return (new_rel if full else os.path.splitext(new_rel)[0]) + cext


def unique(rel: str, taken: set, exists=None) -> str:
    """rel, or "stem (2).ext", "stem (3).ext", ... when the name is taken (case-insensitive)."""
    stem, ext = os.path.splitext(rel)
    k, out = 2, rel
    while out.lower() in taken or (exists and exists(out)):
        out = f"{stem} ({k}){ext}"
        k += 1
    return out
