#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Container entrypoint.

Modes (KS_MODE, used when the container is started without its own command):
- all (default): web app and scan worker in one container - a single `docker run` is enough.
- app / worker: one process per container (compose.split.yaml runs two containers this way).

Runs briefly as root only to make the bind-mounted data folder writable for the service user,
then drops to that user and starts the process(es). The user is PUID/PGID (like linuxserver.io
images), else KS_FILE_UID/KS_FILE_GID, else "auto": the owner of the picture folder
(KS_LIBRARY_ROOT, or /photos), so new files belong to the same user as the existing ones.
umask 0 keeps everything below /data deletable by the host user without sudo.
All caches and temp files of the processes are redirected to /data/cache.
"""
import os
import shutil
import sys

import signal
import subprocess
import time

data = os.environ.get("KS_DATA_DIR", "/data")
library = os.environ.get("KS_LIBRARY_ROOT", "/library")
SUPERVISE = "--ks-supervise"
CMDS = {"app": ["python", "-m", "koalasift.serve"], "worker": ["python", "-m", "koalasift.worker"]}
CAPS = {"app": "+chown,+fowner,+dac_override", "worker": "+dac_override"}


def _owner(names: tuple[str, ...], idx: int) -> int:
    for name in names:
        v = os.environ.get(name, "").strip().lower()
        if v.lstrip("-").isdigit():
            return int(v)
    for root in (library, "/photos"):
        try:
            st = os.stat(root)
            return (st.st_uid, st.st_gid)[idx]
        except OSError:
            continue
    return 1000                       # nothing mounted yet: an ordinary user, never root


# ---- the supervisor of the all-in-one mode (already running as the service user) ----------
def supervise() -> None:
    """Start web app and worker, pass signals on, stop both when one of them ends."""
    procs: list[subprocess.Popen] = []
    setpriv = shutil.which("setpriv")
    for svc in ("app", "worker"):
        env = dict(os.environ, KS_READ_ONLY="true" if svc == "worker" else "false",
                   TMPDIR=os.path.join(data, "cache", "tmp", svc))
        os.makedirs(env["TMPDIR"], exist_ok=True)
        cmd = CMDS[svc]
        if svc == "worker" and setpriv and os.getuid() != 0:
            # the worker only reads: give up the rights to change owners
            cmd = [setpriv, "--inh-caps=-chown,-fowner", "--ambient-caps=-chown,-fowner", "--", *cmd]
        procs.append(subprocess.Popen(cmd, env=env))

    def stop(signum=None, frame=None):
        for p in procs:
            if p.poll() is None:
                p.send_signal(signal.SIGTERM)
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    code = 0
    while True:
        done = [p for p in procs if p.poll() is not None]
        if done:
            code = done[0].returncode or 0
            break
        time.sleep(0.5)
    stop()
    deadline = time.time() + 30
    for p in procs:
        try:
            p.wait(max(0.1, deadline - time.time()))
        except subprocess.TimeoutExpired:
            p.kill()
    sys.exit(code)


if sys.argv[1:2] == [SUPERVISE]:
    supervise()

# ---- which process(es) to start -------------------------------------------------------------
args = sys.argv[1:]
if not args or args == ["auto"]:
    mode = (os.environ.get("KS_MODE") or "all").strip().lower()
    if mode not in ("all", "app", "worker"):
        mode = "all"
    args = [sys.executable, os.path.abspath(__file__), SUPERVISE] if mode == "all" else CMDS[mode]
    service = mode
else:
    service = "worker" if "koalasift.worker" in args else "app"
if service == "worker":
    os.environ.setdefault("KS_READ_ONLY", "true")

uid = _owner(("PUID", "KS_FILE_UID"), 0)
gid = _owner(("PGID", "KS_FILE_GID"), 1)
# the application reads the resolved numbers (e.g. for files written by CLI calls)
os.environ["KS_FILE_UID"] = str(uid)
os.environ["KS_FILE_GID"] = str(gid)

# Everything a library might cache or download goes below data/cache, nothing into the
# container's own file system or anonymous volumes (so "rm -rf ~/koalasift" removes all).
# KoalaSift itself downloads its models to data/models (see koalasift/models.py).
cache = os.path.join(data, "cache")
tmp = os.path.join(cache, "tmp", service)
ENV = {
    "HOME": os.path.join(cache, "home"),
    "XDG_CACHE_HOME": cache,
    "XDG_CONFIG_HOME": os.path.join(cache, "config"),
    "XDG_DATA_HOME": os.path.join(cache, "share"),
    "HF_HOME": os.path.join(cache, "huggingface"),
    "INSIGHTFACE_HOME": os.path.join(data, "models", "insightface"),
    "TORCH_HOME": os.path.join(cache, "torch"),
    "PIP_CACHE_DIR": os.path.join(cache, "pip"),
    "MPLCONFIGDIR": os.path.join(cache, "matplotlib"),
    "NUMBA_CACHE_DIR": os.path.join(cache, "numba"),
    "TMPDIR": tmp,
}
os.environ.update(ENV)


def _chmod(path, mode):
    """Bind mounts from Docker Desktop (Windows/macOS) or NTFS/exFAT may refuse chmod: fine."""
    try:
        os.chmod(path, mode)
    except OSError:
        pass


if os.getuid() == 0:
    # data/ and its standard sub folders may have been created on the host:
    # make them writable for the service user (contents stay deletable by the host user)
    for sub in ("", "state", "state/journal", "index", "thumbs", "previews", "logs", "models", "cache"):
        p = os.path.join(data, sub)
        os.makedirs(p, exist_ok=True)
        _chmod(p, 0o777)
        # Docker creates a missing bind-mount folder (e.g. ./koalasift-data) as root: hand it and
        # the folders created here to the service user, so the host user owns their data folder
        try:
            if os.stat(p).st_uid == 0 and uid != 0:
                os.chown(p, uid, gid)
        except OSError:
            pass
    for svc in (("app", "worker") if service == "all" else ()) + (service,):
        shutil.rmtree(os.path.join(cache, "tmp", svc), ignore_errors=True)   # left over from the last run
    # onnxruntime keeps a device id in $XDG_CACHE_HOME/Microsoft/DeveloperTools/.onnxruntime and
    # creates that folder with mode 700: pre-create it open so the host user can delete it
    p = cache
    for part in ("Microsoft", "DeveloperTools", ".onnxruntime"):
        p = os.path.join(p, part)
        os.makedirs(p, exist_ok=True)
        _chmod(p, 0o777)
    # anything a library created privately in an earlier run: make it deletable again
    for root in (cache, os.path.join(data, "models")):
        for dp, dn, fn in os.walk(root):
            for n in dn + fn:
                q = os.path.join(dp, n)
                if not os.path.islink(q):
                    _chmod(q, 0o777 if os.path.isdir(q) else os.stat(q).st_mode | 0o666)
os.umask(0)
for d in (ENV["HOME"], tmp):
    os.makedirs(d, exist_ok=True)
if os.getuid() == 0 and (uid != 0 or gid != 0):
    # Drop to the library owner, but keep exactly the file capabilities needed with several
    # sources of different owners (Nextcloud 33:0, a USB drive of the host user, ...):
    # chown/fowner to give new folders and replacement copies the owner of their source,
    # dac_override to write into a drive that belongs to another user. The process itself is
    # not root; the write guard in the code decides what may be changed.
    caps = CAPS["worker"] if service == "worker" else CAPS["app"]
    setpriv = shutil.which("setpriv")
    if setpriv:
        os.execv(setpriv, [setpriv, f"--reuid={uid}", f"--regid={gid}", "--clear-groups",
                           f"--inh-caps={caps}", f"--ambient-caps={caps}", "--", *args])
    os.setgroups([])
    os.setgid(gid)
    os.setuid(uid)
os.execvp(args[0], args)
