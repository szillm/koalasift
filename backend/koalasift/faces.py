# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Module D: faces and persons.

Detection (SCRFD, det_10g) and recognition (ArcFace, w600k_r50) of the InsightFace
"buffalo_l" model pack, run directly with onnxruntime on the CPU. The models are only
downloaded when the user presses the button (data/models, see README for the licence).

Data:
  index.db  faces      one row per detected face (box in display orientation, embedding)
            face_scan  which file contents (sha256) were processed
  state.db  persons    named/unnamed persons with their mark (keep | unimportant | neutral)
            face_person assignment of a face (sha:idx) to a person: auto | manual | rejected

Grouping keeps decisions: new faces are first assigned to the nearest existing person,
the rest is clustered (DBSCAN on cosine distance) into new unnamed persons.
"""
from __future__ import annotations

import logging
import os
import shutil
import time
import urllib.request
import zipfile
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from .config import settings
from .i18n import M

log = logging.getLogger("koalasift.faces")

FACE_VER = 1
MODEL_URL = os.environ.get(
    "KS_FACE_MODEL_URL", "https://github.com/deepinsight/insightface/releases/download/v0.7/buffalo_l.zip")
DET_FILE, REC_FILE = "det_10g.onnx", "w600k_r50.onnx"
DECODE_SIZE = 1600          # longest side used for detection/alignment
DET_SIZE = 640
DET_THRESH = 0.6
MIN_FACE_PX = 36            # ignore tiny background faces (in DECODE_SIZE pixels)
ASSIGN_SIM = 0.5            # cosine similarity to join an existing person
CLUSTER_SIM = 0.55          # neighbourhood for new persons (DBSCAN eps = 1 - CLUSTER_SIM)
MIN_FACES = 3               # a new person needs at least this many faces
ARCFACE_DST = np.array([[38.2946, 51.6963], [73.5318, 51.5014], [56.0252, 71.7366],
                        [41.5493, 92.3655], [70.7299, 92.2041]], np.float32)


def model_dir() -> Path:
    return settings.data_dir / "models" / "buffalo_l"


def models_present() -> bool:
    d = model_dir()
    return (d / DET_FILE).is_file() and (d / REC_FILE).is_file()


def face_thumb_rel(sha: str, idx: int) -> str:
    return f"faces/{sha[:2]}/{sha}_{idx}.webp"


# ---------------------------------------------------------------- model download (worker job)
def download_models(job=None) -> None:
    d = model_dir()
    d.mkdir(parents=True, exist_ok=True)
    tmp = d.parent / "buffalo_l.zip.part"
    req = urllib.request.Request(MODEL_URL, headers={"User-Agent": "KoalaSift"})
    with urllib.request.urlopen(req, timeout=60) as r, open(tmp, "wb") as out:
        total = int(r.headers.get("Content-Length") or 0)
        done = 0
        if job:
            job.update(force=True, phase=M("faces.phase_loading"), total=total, done=0,
                       bytes_total=total, bytes_done=0)
        while True:
            chunk = r.read(1 << 20)
            if not chunk:
                break
            out.write(chunk)
            done += len(chunk)
            if job:
                job.update(done=done, bytes_done=done)
                job.checkpoint()
    with zipfile.ZipFile(tmp) as z:
        for name in z.namelist():
            base = name.rsplit("/", 1)[-1]
            if base in (DET_FILE, REC_FILE):
                with z.open(name) as src, open(d / (base + ".part"), "wb") as dst:
                    shutil.copyfileobj(src, dst)
                os.replace(d / (base + ".part"), d / base)
    tmp.unlink(missing_ok=True)
    if not models_present():
        raise RuntimeError(M("faces.archive_incomplete"))
    _Models.get()      # fails early if the files cannot be loaded
    if job:
        job.update(force=True, message=M("faces.loaded"))


# ---------------------------------------------------------------- inference (pool processes)
class _Models:
    _inst = None

    def __init__(self):
        import onnxruntime as ort
        ort.set_default_logger_severity(3)      # no telemetry/info chatter in the worker log
        so = ort.SessionOptions()
        so.intra_op_num_threads = 1
        so.inter_op_num_threads = 1
        so.log_severity_level = 3
        d = model_dir()
        self.det = ort.InferenceSession(str(d / DET_FILE), so, providers=["CPUExecutionProvider"])
        self.rec = ort.InferenceSession(str(d / REC_FILE), so, providers=["CPUExecutionProvider"])
        self.det_in = self.det.get_inputs()[0].name
        self.rec_in = self.rec.get_inputs()[0].name
        self._anchors: dict = {}

    @classmethod
    def get(cls) -> "_Models":
        if cls._inst is None:
            cls._inst = cls()
        return cls._inst

    def anchors(self, h: int, w: int, stride: int) -> np.ndarray:
        key = (h, w, stride)
        if key not in self._anchors:
            ac = np.stack(np.mgrid[:h, :w][::-1], axis=-1).astype(np.float32).reshape(-1, 2) * stride
            self._anchors[key] = np.repeat(ac, 2, axis=0)      # 2 anchors per location
        return self._anchors[key]


def _nms(dets: np.ndarray, thresh: float = 0.4) -> list[int]:
    x1, y1, x2, y2, s = dets.T
    areas = (x2 - x1 + 1) * (y2 - y1 + 1)
    order = s.argsort()[::-1]
    keep = []
    while order.size:
        i = order[0]
        keep.append(int(i))
        xx1 = np.maximum(x1[i], x1[order[1:]])
        yy1 = np.maximum(y1[i], y1[order[1:]])
        xx2 = np.minimum(x2[i], x2[order[1:]])
        yy2 = np.minimum(y2[i], y2[order[1:]])
        inter = np.maximum(0, xx2 - xx1 + 1) * np.maximum(0, yy2 - yy1 + 1)
        order = order[1:][inter / (areas[i] + areas[order[1:]] - inter) <= thresh]
    return keep


def detect(rgb: np.ndarray) -> list[tuple[np.ndarray, float, np.ndarray]]:
    """SCRFD: returns [(box x1,y1,x2,y2, score, kps (5,2))] in pixel coordinates of rgb."""
    m = _Models.get()
    h, w = rgb.shape[:2]
    scale = DET_SIZE / max(h, w)
    nh, nw = int(round(h * scale)), int(round(w * scale))
    canvas = np.zeros((DET_SIZE, DET_SIZE, 3), np.float32)
    canvas[:nh, :nw] = cv2.resize(rgb, (nw, nh))
    blob = ((canvas - 127.5) / 128.0).transpose(2, 0, 1)[None]
    outs = [o[0] if o.ndim == 3 else o for o in m.det.run(None, {m.det_in: blob})]
    boxes, scores, kpss = [], [], []
    for k, stride in enumerate((8, 16, 32)):
        sc = outs[k].reshape(-1)
        bb = outs[k + 3].reshape(-1, 4) * stride
        kp = outs[k + 6].reshape(-1, 10) * stride
        ac = m.anchors(DET_SIZE // stride, DET_SIZE // stride, stride)
        sel = np.flatnonzero(sc >= DET_THRESH)
        if not sel.size:
            continue
        a = ac[sel]
        b = np.stack([a[:, 0] - bb[sel, 0], a[:, 1] - bb[sel, 1], a[:, 0] + bb[sel, 2], a[:, 1] + bb[sel, 3]], 1)
        p = np.stack([a[:, i % 2] + kp[sel, i] for i in range(10)], 1).reshape(-1, 5, 2)
        boxes.append(b), scores.append(sc[sel]), kpss.append(p)
    if not boxes:
        return []
    boxes = np.concatenate(boxes) / scale
    scores = np.concatenate(scores)
    kpss = np.concatenate(kpss) / scale
    keep = _nms(np.hstack([boxes, scores[:, None]]))
    return [(boxes[i], float(scores[i]), kpss[i]) for i in keep]


def embed(rgb: np.ndarray, kps: np.ndarray) -> np.ndarray:
    m = _Models.get()
    M, _ = cv2.estimateAffinePartial2D(kps.astype(np.float32), ARCFACE_DST, method=cv2.LMEDS)
    face = cv2.warpAffine(rgb, M, (112, 112), borderValue=0.0)
    blob = ((face.astype(np.float32) - 127.5) / 127.5).transpose(2, 0, 1)[None]
    v = m.rec.run(None, {m.rec_in: blob})[0][0].astype(np.float32)
    return v / (np.linalg.norm(v) + 1e-9)


def process_file(path: str, orientation: int | None, sha: str, thumbs_dir: str) -> dict:
    """Detect and embed all faces of one image. Boxes are normalised (display orientation)."""
    from . import video
    from .imaging import orient
    if video.is_video(path):            # videos: faces on the poster frame
        img = video.poster(path, DECODE_SIZE)
    else:
        img = Image.open(path)
        if img.format == "JPEG":
            img.draft("RGB", (DECODE_SIZE, DECODE_SIZE))
        img.load()
        if getattr(img, "is_animated", False):
            img.seek(0)
        img = orient(img.convert("RGB"), orientation)
    img.thumbnail((DECODE_SIZE, DECODE_SIZE), Image.Resampling.BILINEAR)
    rgb = np.asarray(img)
    h, w = rgb.shape[:2]
    faces = []
    for box, score, kps in detect(rgb):
        x1, y1, x2, y2 = box
        if min(x2 - x1, y2 - y1) < MIN_FACE_PX * max(h, w) / DECODE_SIZE:
            continue
        faces.append((box, score, kps))
    faces.sort(key=lambda f: (f[0][0], f[0][1]))          # stable order left to right
    out = []
    for idx, (box, score, kps) in enumerate(faces):
        x1, y1, x2, y2 = (float(v) for v in box)
        emb = embed(rgb, kps)
        # square thumbnail with some margin
        cx, cy, side = (x1 + x2) / 2, (y1 + y2) / 2, max(x2 - x1, y2 - y1) * 1.5
        crop = img.crop((int(cx - side / 2), int(cy - side / 2), int(cx + side / 2), int(cy + side / 2)))
        crop = crop.resize((160, 160), Image.Resampling.LANCZOS)
        rel = face_thumb_rel(sha, idx)
        dst = Path(thumbs_dir) / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        crop.save(dst, "WEBP", quality=82)
        out.append({"idx": idx, "x": max(0.0, x1 / w), "y": max(0.0, y1 / h),
                    "w": min(1.0, (x2 - x1) / w), "h": min(1.0, (y2 - y1) / h),
                    "score": round(score, 4), "emb": emb.astype(np.float16).tobytes(), "thumb": rel})
    return {"faces": out}


# ---------------------------------------------------------------- work list
TODO_SQL = """
SELECT f.path, f.orientation, f.sha256, f.size FROM files f
JOIN scope s ON s.folder=f.folder AND s.included=1
WHERE f.status='present' AND f.scanned_at IS NOT NULL AND f.sha256 IS NOT NULL
  AND NOT (IFNULL(f.integrity, 'ok') != 'ok' AND IFNULL(f.intact_fraction, 1) < 0.15)
  AND f.sha256 NOT IN (SELECT sha FROM face_scan WHERE ver=?)
ORDER BY f.path
"""


def todo(con) -> list[tuple[str, int | None, str, int]]:
    """Files in the current selection whose content was not searched for faces yet
    (one per content; unreadable broken files are skipped)."""
    seen, out = set(), []
    for r in con.execute(TODO_SQL, (FACE_VER,)):
        if r["sha256"] not in seen:
            seen.add(r["sha256"])
            out.append((r["path"], r["orientation"], r["sha256"], r["size"]))
    return out


def person_shas(con, pid: int) -> set[str]:
    return {r[0] for r in con.execute(
        "SELECT f.sha FROM faces f JOIN st.face_person p ON p.face = f.sha || ':' || f.idx "
        "WHERE p.person_id=? AND p.how != 'rejected'", (pid,))}


# ---------------------------------------------------------------- grouping
def _emb(blob: bytes) -> np.ndarray:
    v = np.frombuffer(blob, np.float16).astype(np.float32)
    return v / (np.linalg.norm(v) + 1e-9)


def _dbscan(X: np.ndarray, sim: float, min_samples: int) -> np.ndarray:
    """DBSCAN on cosine similarity (rows of X normalised). Returns labels (-1 = noise)."""
    n = len(X)
    neigh: list[np.ndarray] = []
    for s in range(0, n, 2048):
        S = X[s:s + 2048] @ X.T
        for row in S:
            neigh.append(np.flatnonzero(row >= sim))
    core = np.array([len(nb) >= min_samples for nb in neigh], bool)
    labels = np.full(n, -1, np.int64)
    cur = 0
    for i in range(n):
        if labels[i] != -1 or not core[i]:
            continue
        labels[i] = cur
        stack = [i]
        while stack:
            j = stack.pop()
            if not core[j]:
                continue
            for k in neigh[j]:
                if labels[k] == -1:
                    labels[k] = cur
                    stack.append(int(k))
        cur += 1
    return labels


def cluster_faces(con) -> dict:
    """Assign new faces to persons; create unnamed persons for new groups."""
    rows = con.execute("SELECT sha, idx, emb FROM faces").fetchall()
    if not rows:
        return {"assigned": 0, "new_persons": 0}
    keys = [f"{r['sha']}:{r['idx']}" for r in rows]
    X = np.stack([_emb(r["emb"]) for r in rows])
    pos = {k: i for i, k in enumerate(keys)}
    assign = {r["face"]: (r["person_id"], r["how"]) for r in con.execute(
        "SELECT face, person_id, how FROM st.face_person")}
    # centroids of existing persons
    members: dict[int, list[int]] = {}
    for k, (pid, how) in assign.items():
        if how != "rejected" and pid is not None and k in pos:
            members.setdefault(pid, []).append(pos[k])
    pids = sorted(members)
    now = time.time()
    free = [i for i, k in enumerate(keys) if k not in assign]
    assigned = 0
    if pids and free:
        C = np.stack([X[members[p]].mean(0) for p in pids])
        C /= np.linalg.norm(C, axis=1, keepdims=True) + 1e-9
        S = X[free] @ C.T
        best = S.argmax(1)
        rest = []
        for n, i in enumerate(free):
            if S[n, best[n]] >= ASSIGN_SIM:
                con.execute("INSERT OR REPLACE INTO st.face_person(face, person_id, how, at) VALUES(?,?,?,?)",
                            (keys[i], pids[best[n]], "auto", now))
                assigned += 1
            else:
                rest.append(i)
        free = rest
    new_persons = 0
    if len(free) >= MIN_FACES:
        labels = _dbscan(X[free], CLUSTER_SIM, MIN_FACES)
        for lab in sorted(set(labels.tolist()) - {-1}):
            idx = [free[n] for n in np.flatnonzero(labels == lab)]
            if len(idx) < MIN_FACES:
                continue
            cur = con.execute("INSERT INTO st.persons(name, mark, created_at) VALUES(NULL, 'neutral', ?)", (now,))
            pid = cur.lastrowid
            for i in idx:
                con.execute("INSERT OR REPLACE INTO st.face_person(face, person_id, how, at) VALUES(?,?,?,?)",
                            (keys[i], pid, "auto", now))
            new_persons += 1
            assigned += len(idx)
    return {"assigned": assigned, "new_persons": new_persons}
