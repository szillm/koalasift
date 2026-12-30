# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Builds 'occ files:scan' commands for folders touched by actions."""
from __future__ import annotations

import os
import posixpath
import subprocess

from .config import settings
from .db import get_con, tx
from .i18n import tr
from .paths import abs_path


def _shell_dq(s: str) -> str:
    """Escape for use inside double quotes in a POSIX shell."""
    return s.replace("\\", "\\\\").replace('"', '\\"').replace("$", "\\$").replace("`", "\\`")


def minimal_paths(paths: list[str]) -> list[str]:
    out: list[str] = []
    for p in sorted(set(paths), key=lambda x: (x.count("/"), x)):
        if not any(p == q or p.startswith(q + "/") for q in out):
            out.append(p)
    return sorted(out)


def _existing(rel: str) -> str:
    """files:scan fails on a path that no longer exists (e.g. a purged cleanup folder):
    use the nearest existing parent, but not above <user>/files."""
    p = rel
    while p.count("/") >= 2 and not os.path.isdir(abs_path(p)):
        p = posixpath.dirname(p)
    return p


def _occ_path(rel: str) -> str | None:
    """Path as occ expects it: <user>/files/<rest>; None outside Nextcloud sources."""
    from .paths import library_of, rel_in_library
    lib = library_of(rel)
    if lib is None or lib.kind != "nextcloud":
        return None
    rest = rel_in_library(rel, lib)
    return f"{lib.nc_user}/files/{rest}" if rest else f"{lib.nc_user}/files"


def pending() -> dict:
    con = get_con()
    paths = [p for p in (_occ_path(_existing(r[0])) for r in con.execute("SELECT path FROM st.occ_pending")) if p]
    mp = minimal_paths(paths)
    if len(mp) > 15:  # collapse to the common folders one level below <user>/files
        collapsed = set()
        for p in mp:
            parts = p.split("/")
            collapsed.add("/".join(parts[:3]) if len(parts) >= 3 else p)
        mp = minimal_paths(list(collapsed))
    cmds = [settings.occ_template.replace("{path}", _shell_dq(p)) for p in mp]
    return {"paths": mp, "commands": cmds, "ssh_enabled": settings.occ_ssh_enabled}


def clear() -> None:
    con = get_con()
    with tx(con):
        con.execute("DELETE FROM st.occ_pending")


def run_via_ssh() -> list[dict]:
    if not settings.occ_ssh_enabled or not settings.occ_ssh_target:
        raise RuntimeError(tr("occ.ssh_disabled"))
    results = []
    for cmd in pending()["commands"]:
        p = subprocess.run(
            ["ssh", "-i", settings.occ_ssh_key, "-o", "BatchMode=yes", "-o",
             "StrictHostKeyChecking=accept-new", "-o", f"UserKnownHostsFile={settings.state_dir}/ssh/known_hosts",
             settings.occ_ssh_target, cmd],
            capture_output=True, text=True, timeout=3600)
        results.append({"command": cmd, "rc": p.returncode, "out": (p.stdout + p.stderr)[-4000:]})
    if all(r["rc"] == 0 for r in results):
        clear()
    return results
