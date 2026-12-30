# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Module D: faces and persons.

Two face models ("backends"), chosen in Settings → People, both run on the CPU and are only
downloaded when the user presses the button (data/models, see README for the licences):

* opencv       YuNet detection + SFace recognition from the OpenCV Zoo (MIT / Apache-2.0),
               run with OpenCV's FaceDetectorYN / FaceRecognizerSF. Default for new installations.
* insightface  SCRFD detection (det_10g) + ArcFace recognition (w600k_r50) of the InsightFace
               "buffalo_l" pack via onnxruntime. More accurate, non-commercial licence only.

Embeddings of the two models cannot be compared. The faces table therefore only ever holds
faces of the current backend; switching (switch_backend) moves the old boxes aside, the next
face run detects again and hands person assignments over to the new faces by position
(remap), and the rest is grouped again.

Data:
  index.db  faces      one row per detected face (box in display orientation, embedding, backend)
            face_scan  which file contents (sha256) were processed, by which backend
            face_old   boxes of the previous backend until the file was processed again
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
ASSIGN_SIM = 0.5            # InsightFace/ArcFace: cosine similarity to join an existing person
CLUSTER_SIM = 0.55          # neighbourhood for new persons (DBSCAN eps = 1 - CLUSTER_SIM)
MIN_FACES = 3               # a new person needs at least this many faces
ARCFACE_DST = np.array([[38.2946, 51.6963], [73.5318, 51.5014], [56.0252, 71.7366],
                        [41.5493, 92.3655], [70.7299, 92.2041]], np.float32)


# ---- OpenCV backend (OpenCV Zoo, pinned commits; sha256 checked after the download)
_ZOO = "https://media.githubusercontent.com/media/opencv/opencv_zoo"
CV_DET = ("face_detection_yunet_2023mar.onnx",
          os.environ.get("KS_FACE_CV_DET_URL", f"{_ZOO}/f12e12798e8314f7c074a6656816c048dcc95b7a/models/"
                         "face_detection_yunet/face_detection_yunet_2023mar.onnx"),
          "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4")
CV_REC = ("face_recognition_sface_2021dec.onnx",
          os.environ.get("KS_FACE_CV_REC_URL", f"{_ZOO}/ba91a3b91d00d76e86540d4013f944bd6b514e39/models/"
                         "face_recognition_sface/face_recognition_sface_2021dec.onnx"),
          "0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79")
CV_DET_SIZE = 960           # longest side the YuNet detector sees
CV_DET_THRESH = 0.7

BACKENDS = ("opencv", "insightface")
# cosine similarity to join an existing person / DBSCAN neighbourhood, per backend
# (SFace: OpenCV's same-identity threshold is 0.363 on aligned faces)
SIMS = {"insightface": (ASSIGN_SIM, CLUSTER_SIM), "opencv": (0.40, 0.45)}
MODEL_MB = {"insightface": 280, "opencv": 39}
LEGACY = "insightface"      # rows from before the backend column existed (backend IS NULL)


def model_dir(backend: str = "insightface") -> Path:
    return settings.data_dir / "models" / ("opencv_face" if backend == "opencv" else "buffalo_l")


def models_present(backend: str | None = None) -> bool:
    b = backend or current_backend()
    d = model_dir(b)
    if b == "opencv":
        return (d / CV_DET[0]).is_file() and (d / CV_REC[0]).is_file()
    return (d / DET_FILE).is_file() and (d / REC_FILE).is_file()


def model_urls(backend: str) -> list[str]:
    return [CV_DET[1], CV_REC[1]] if backend == "opencv" else [MODEL_URL]


def current_backend(con=None) -> str:
    """The chosen face model. Without a choice: InsightFace for installations that already use it
    (models downloaded or faces found), OpenCV for new installations."""
    from .db import get_con, get_prefs
    con = con or get_con()
    b = get_prefs(con).get("face_backend") or ""
    if b in BACKENDS:
        return b
    used = con.execute("SELECT 1 FROM face_scan LIMIT 1").fetchone() is not None
    return "insightface" if used or models_present("insightface") else "opencv"


def pin_backend(con) -> str:
    """Store the automatic choice once, so a later download of the other model does not flip it."""
    from .db import get_prefs, set_prefs
    b = current_backend(con)
    if get_prefs(con).get("face_backend") != b:
        set_prefs({"face_backend": b}, con)
    return b


def switch_backend(con, new: str) -> dict:
    """Use another face model. Faces of the old model are removed (their boxes are kept in
    face_old), assignments are parked under '~sha:idx' and handed to the new faces by position
    when the files are processed again. Names and marks of persons stay. Call inside tx()."""
    if new not in BACKENDS:
        raise ValueError(new)
    old = current_backend(con)
    if old == new:
        return {"backend": new, "faces": 0}
    n = con.execute("SELECT COUNT(*) FROM faces").fetchone()[0]
    con.execute("DELETE FROM face_old")
    con.execute("INSERT OR REPLACE INTO face_old(sha, idx, x, y, w, h) SELECT sha, idx, x, y, w, h FROM faces")
    con.execute("UPDATE st.face_person SET face='~' || face WHERE face NOT LIKE '~%'")
    con.execute("UPDATE st.persons SET cover='~' || cover WHERE cover IS NOT NULL AND cover NOT LIKE '~%'")
    con.execute("DELETE FROM faces")
    con.execute("DELETE FROM face_scan")
    shutil.rmtree(settings.thumbs_dir / "faces", ignore_errors=True)
    con.execute("INSERT INTO st.prefs(key, value) VALUES('face_backend', ?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (f'"{new}"',))   # inside the caller's tx
    return {"backend": new, "faces": n}


def _iou(a, b) -> float:
    ax2, ay2, bx2, by2 = a[0] + a[2], a[1] + a[3], b[0] + b[2], b[1] + b[3]
    iw = max(0.0, min(ax2, bx2) - max(a[0], b[0]))
    ih = max(0.0, min(ay2, by2) - max(a[1], b[1]))
    inter = iw * ih
    union = a[2] * a[3] + b[2] * b[3] - inter
    return inter / union if union > 0 else 0.0


def remap(con, sha: str) -> int:
    """After a file was processed with the new model: hand assignments (and person covers) of
    the old faces to the new faces with the best overlapping box. Returns the number moved."""
    old = con.execute("SELECT idx, x, y, w, h FROM face_old WHERE sha=?", (sha,)).fetchall()
    if not old:
        return 0
    new = con.execute("SELECT idx, x, y, w, h FROM faces WHERE sha=?", (sha,)).fetchall()
    pairs = sorted(((_iou(tuple(o)[1:], tuple(n)[1:]), o["idx"], n["idx"]) for o in old for n in new), reverse=True)
    used_o, used_n, moved = set(), set(), 0
    for iou, oi, ni in pairs:
        if iou < 0.3:
            break
        if oi in used_o or ni in used_n:
            continue
        used_o.add(oi), used_n.add(ni)
        ok, nk = f"~{sha}:{oi}", f"{sha}:{ni}"
        moved += con.execute("UPDATE OR IGNORE st.face_person SET face=? WHERE face=?", (nk, ok)).rowcount
        con.execute("UPDATE st.persons SET cover=? WHERE cover=?", (nk, ok))
    con.execute("DELETE FROM st.face_person WHERE face LIKE ?", (f"~{sha}:%",))   # no counterpart
    con.execute("UPDATE st.persons SET cover=NULL WHERE cover LIKE ?", (f"~{sha}:%",))
    con.execute("DELETE FROM face_old WHERE sha=?", (sha,))
    return moved


def face_thumb_rel(sha: str, idx: int) -> str:
    return f"faces/{sha[:2]}/{sha}_{idx}.webp"


# ---------------------------------------------------------------- model download (worker job)
def _fetch(url: str, dst: Path, job=None, base: int = 0, total: int = 0) -> int:
    """Download url to dst (via .part); returns the number of bytes."""
    tmp = dst.with_name(dst.name + ".part")
    req = urllib.request.Request(url, headers={"User-Agent": "KoalaSift"})
    done = 0
    with urllib.request.urlopen(req, timeout=60) as r, open(tmp, "wb") as out:
        while True:
            chunk = r.read(1 << 20)
            if not chunk:
                break
            out.write(chunk)
            done += len(chunk)
            if job:
                job.update(done=base + done, bytes_done=base + done)
                job.checkpoint()
    os.replace(tmp, dst)
    return done


def _sha256(p: Path) -> str:
    import hashlib
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def download_models(job=None, backend: str | None = None) -> None:
    b = backend or current_backend()
    if b == "opencv":
        return _download_cv(job)
    d = model_dir("insightface")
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


def _download_cv(job=None) -> None:
    d = model_dir("opencv")
    d.mkdir(parents=True, exist_ok=True)
    total = 39_000_000                             # about; the exact sizes come with the downloads
    if job:
        job.update(force=True, phase=M("faces.phase_loading"), total=total, done=0, bytes_total=total, bytes_done=0)
    done = 0
    for name, url, digest in (CV_DET, CV_REC):
        if (d / name).is_file() and _sha256(d / name) == digest:
            continue
        done += _fetch(url, d / name, job, base=done, total=total)
        if _sha256(d / name) != digest:
            (d / name).unlink(missing_ok=True)
            raise RuntimeError(M("faces.checksum", name=name))
    if not models_present("opencv"):
        raise RuntimeError(M("faces.archive_incomplete"))
    _CvModels._inst = None
    _CvModels.get()    # fails early if OpenCV cannot load the files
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
        d = model_dir("insightface")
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


class _CvModels:
    _inst = None

    def __init__(self):
        cv2.setNumThreads(1)
        d = model_dir("opencv")
        self.det = cv2.FaceDetectorYN.create(str(d / CV_DET[0]), "", (320, 320), CV_DET_THRESH, 0.3, 5000)
        self.rec = cv2.FaceRecognizerSF.create(str(d / CV_REC[0]), "")

    @classmethod
    def get(cls) -> "_CvModels":
        if cls._inst is None:
            cls._inst = cls()
        return cls._inst


def detect_cv(rgb: np.ndarray) -> list[tuple[np.ndarray, float, np.ndarray]]:
    """YuNet: returns [(box x1,y1,x2,y2, score, row)] in pixel coordinates of rgb; row = the
    15-value YuNet result scaled to rgb (box + 5 landmarks + score), needed for alignCrop."""
    m = _CvModels.get()
    h, w = rgb.shape[:2]
    scale = min(1.0, CV_DET_SIZE / max(h, w))
    small = cv2.resize(rgb, (max(1, int(w * scale)), max(1, int(h * scale)))) if scale < 1 else rgb
    bgr = cv2.cvtColor(small, cv2.COLOR_RGB2BGR)
    m.det.setInputSize((bgr.shape[1], bgr.shape[0]))
    _, found = m.det.detect(bgr)
    out = []
    for row in (found if found is not None else []):
        r = row.astype(np.float32).copy()
        r[:14] /= scale
        x, y, bw, bh = r[:4]
        out.append((np.array([x, y, x + bw, y + bh], np.float32), float(r[14]), r))
    return out


def embed_cv(rgb: np.ndarray, row: np.ndarray) -> np.ndarray:
    m = _CvModels.get()
    bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
    face = m.rec.alignCrop(bgr, row)
    v = m.rec.feature(face).reshape(-1).astype(np.float32)
    return v / (np.linalg.norm(v) + 1e-9)


VIDEO_FRAMES = (0.35, 0.7)  # videos: further frames tried when the poster frame shows no face


def _faces_in(rgb: np.ndarray, backend: str) -> list:
    h, w = rgb.shape[:2]
    found = detect_cv(rgb) if backend == "opencv" else detect(rgb)
    return [f for f in found
            if min(f[0][2] - f[0][0], f[0][3] - f[0][1]) >= MIN_FACE_PX * max(h, w) / DECODE_SIZE]


def process_file(path: str, orientation: int | None, sha: str, thumbs_dir: str, backend: str = "insightface") -> dict:
    """Detect and embed all faces of one image. Boxes are normalised (display orientation).
    Videos: the poster frame, or the first of VIDEO_FRAMES that shows a face."""
    from . import video
    from .imaging import orient
    if video.is_video(path):
        img = video.poster(path, DECODE_SIZE)
        img.thumbnail((DECODE_SIZE, DECODE_SIZE), Image.Resampling.BILINEAR)
        if not _faces_in(np.asarray(img.convert("RGB")), backend):
            try:
                d = video.metadata(path, video.probe(path))["duration"] or 0
            except Exception:
                d = 0
            for frac in VIDEO_FRAMES if d else ():
                try:
                    alt = video.frame(path, d * frac, DECODE_SIZE)
                except Exception:
                    continue
                alt.thumbnail((DECODE_SIZE, DECODE_SIZE), Image.Resampling.BILINEAR)
                if _faces_in(np.asarray(alt.convert("RGB")), backend):
                    img = alt
                    break
        img = img.convert("RGB")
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
    faces = _faces_in(rgb, backend)
    faces.sort(key=lambda f: (f[0][0], f[0][1]))          # stable order left to right
    out = []
    for idx, (box, score, kps) in enumerate(faces):
        x1, y1, x2, y2 = (float(v) for v in box)
        emb = embed_cv(rgb, kps) if backend == "opencv" else embed(rgb, kps)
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
    return {"faces": out, "backend": backend}


# ---------------------------------------------------------------- work list
TODO_SQL = """
SELECT f.path, f.orientation, f.sha256, f.size FROM files f
JOIN scope s ON s.folder=f.folder AND s.included=1
WHERE f.status='present' AND f.scanned_at IS NOT NULL AND f.sha256 IS NOT NULL
  AND NOT (IFNULL(f.integrity, 'ok') != 'ok' AND IFNULL(f.intact_fraction, 1) < 0.15)
  AND f.sha256 NOT IN (SELECT sha FROM face_scan WHERE ver=? AND IFNULL(backend, 'insightface')=?)
ORDER BY f.path
"""


def todo(con, backend: str | None = None) -> list[tuple[str, int | None, str, int]]:
    """Files in the current selection whose content was not searched for faces yet with the
    current model (one per content; unreadable broken files are skipped)."""
    seen, out = set(), []
    for r in con.execute(TODO_SQL, (FACE_VER, backend or current_backend(con))):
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
    backend = current_backend(con)
    assign_sim, cluster_sim = SIMS[backend]
    rows = con.execute("SELECT sha, idx, emb FROM faces WHERE IFNULL(backend, ?)=?", (LEGACY, backend)).fetchall()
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
            if S[n, best[n]] >= assign_sim:
                con.execute("INSERT OR REPLACE INTO st.face_person(face, person_id, how, at) VALUES(?,?,?,?)",
                            (keys[i], pids[best[n]], "auto", now))
                assigned += 1
            else:
                rest.append(i)
        free = rest
    new_persons = 0
    if len(free) >= MIN_FACES:
        labels = _dbscan(X[free], cluster_sim, MIN_FACES)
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
