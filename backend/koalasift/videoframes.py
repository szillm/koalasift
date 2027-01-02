# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Video search: CLIP vectors of single frames every few seconds (pref video_frame_step, 2-5 s).

The content search then also finds the position inside a video; a click opens the video there.
Runs in the worker as the job "videoframes": low priority (nice), pausable, resumable (a video
is stored as a whole, finished videos are skipped next time). At most MAX_FRAMES per video.
"""
from __future__ import annotations

import subprocess
import time

import numpy as np

from .i18n import M

VER = 1
MAX_FRAMES = 240
SIZE = 224


def step_of(prefs: dict) -> float:
    try:
        return min(5.0, max(2.0, float(prefs.get("video_frame_step", 3.0))))
    except (TypeError, ValueError):
        return 3.0


def todo(con) -> list[tuple[str, str, float]]:
    """(sha, path, duration) of present videos in the selection without frame vectors."""
    from .catalog import get_catalog
    done = {r[0] for r in con.execute("SELECT sha FROM video_scan WHERE ver=?", (VER,))}
    seen, out = set(), []
    for f in get_catalog().files.values():
        if f.get("media") != "video" or f["sha256"] in done or f["sha256"] in seen or not f.get("duration"):
            continue
        seen.add(f["sha256"])
        out.append((f["sha256"], f["path"], float(f["duration"])))
    out.sort(key=lambda x: x[1])
    return out


def frames(path: str, duration: float, step: float) -> tuple[list[float], np.ndarray]:
    """Frames every `step` seconds as uint8 (N, 224, 224, 3), via one ffmpeg run."""
    n = max(1, min(MAX_FRAMES, int(duration // step) + 1))
    step = max(step, duration / MAX_FRAMES) if duration / step > MAX_FRAMES else step
    vf = f"fps=1/{step:.3f},scale={SIZE}:{SIZE}:force_original_aspect_ratio=increase,crop={SIZE}:{SIZE}"
    cmd = ["nice", "-n", "15", "ffmpeg", "-v", "error", "-nostdin", "-i", path, "-an", "-vf", vf,
           "-frames:v", str(n), "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    p = subprocess.run(cmd, capture_output=True, timeout=max(120, duration * 2))
    raw = p.stdout
    k = len(raw) // (SIZE * SIZE * 3)
    if not k:
        raise RuntimeError((p.stderr or b"").decode("utf-8", "replace")[-200:] or "no frames")
    a = np.frombuffer(raw[: k * SIZE * SIZE * 3], np.uint8).reshape(k, SIZE, SIZE, 3)
    times = [round(i * step, 2) for i in range(k)]
    return times, a                             # uint8; normalised per batch in prepare()


def prepare(a: np.ndarray) -> np.ndarray:
    """uint8 frames (N, H, W, 3) -> CLIP input (N, 3, H, W) float32; small batches keep memory low."""
    from .classify import MEAN, STD
    x = (a.astype(np.float32) / 255.0 - MEAN) / STD
    return np.ascontiguousarray(x.transpose(0, 3, 1, 2), np.float32)


def run(con, job, flt=None) -> int:
    from . import classify
    from .db import get_prefs, tx
    from .paths import abs_path
    if not classify.models_present():
        raise RuntimeError(M("worker.clip_models_missing"))
    prefs = get_prefs(con)
    step = step_of(prefs)
    items = [it for it in todo(con) if flt is None or flt(it[1])]
    job.update(force=True, phase=M("videoframes.phase"), total=len(items), done=0, errors=0,
               message=M("videoframes.todo", n=len(items)))
    clip = classify._Clip.get()
    done = errors = 0
    t0 = time.time()
    for sha, path, dur in items:
        job.checkpoint()
        err, rows = None, []
        try:
            times, batch = frames(str(abs_path(path)), dur, step)
            embs = []
            for i in range(0, len(batch), 16):
                embs.append(clip.image(prepare(batch[i:i + 16])))
            E = np.concatenate(embs).astype(np.float16)
            rows = [(sha, t, E[i].tobytes()) for i, t in enumerate(times)]
        except Exception as e:                   # broken or unreadable video: remembered, not retried
            err = type(e).__name__
            errors += 1
        with tx(con):
            con.execute("DELETE FROM video_frames WHERE sha=?", (sha,))
            con.executemany("INSERT OR REPLACE INTO video_frames(sha, t, emb) VALUES(?,?,?)", rows)
            con.execute("INSERT OR REPLACE INTO video_scan(sha, ver, at, frames, error) VALUES(?,?,?,?,?)",
                        (sha, VER, time.time(), len(rows), err))
        done += 1
        job.update(done=done, errors=errors, rate=round(done / max(0.001, time.time() - t0), 3))
    job.update(force=True, phase=M("worker.phase_done"), total=len(items), done=done, errors=errors,
               message=M("videoframes.done", n=done))
    return done


def status(con) -> dict:
    from . import classify
    n = con.execute("SELECT COUNT(*), COALESCE(SUM(frames),0) FROM video_scan WHERE ver=? AND error IS NULL", (VER,)).fetchone()
    from .db import get_prefs
    return {"models": classify.models_present(), "videos_done": n[0], "frames": n[1], "step": step_of(get_prefs(con)),
            "todo": len(todo(con)) if classify.models_present() else None}
