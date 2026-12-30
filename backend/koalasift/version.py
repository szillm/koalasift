# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""The version number has exactly one source: the file VERSION in the repository root.

The Docker image copies it to /app/VERSION; the release workflow checks that the
git tag (v<version>) matches it and uses it as image tag.
"""
from pathlib import Path


def _read() -> str:
    here = Path(__file__).resolve()
    for p in (here.parent.parent / "VERSION", here.parent.parent.parent / "VERSION"):
        try:
            return p.read_text(encoding="utf-8").strip()
        except OSError:
            continue
    return "0.0.0-dev"


VERSION = _read()
