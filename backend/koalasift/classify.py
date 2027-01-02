# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Module C, part 1: image classification with CLIP (zero-shot), run on the CPU.

The quantised CLIP ViT-B/32 ONNX export (vision + text model and tokenizer) is downloaded
only when the user presses the button (data/models/clip). Images are classified from the
grid thumbnails (data/thumbs), so the library is not read again.

For each file content the image embedding and a few brightness values are stored
(index.db ai_scan); category scores are computed on demand from the embeddings and the
prompt embeddings, so prompts can change without classifying the images again.
"""
from __future__ import annotations

import os
import shutil
import time
import urllib.request
from pathlib import Path

import numpy as np
from PIL import Image

from .config import settings
from .i18n import M

AI_VER = 1
BASE_URL = os.environ.get("KS_CLIP_MODEL_URL", "https://huggingface.co/Xenova/clip-vit-base-patch32/resolve/main")
FILES = {"vision.onnx": "onnx/vision_model_quantized.onnx",
         "text.onnx": "onnx/text_model_quantized.onnx",
         "tokenizer.json": "tokenizer.json"}
MEAN = np.array([0.48145466, 0.4578275, 0.40821073], np.float32)
STD = np.array([0.26862954, 0.26130258, 0.27577711], np.float32)

# prompts per category; "photo" are the counter examples (worth keeping by default)
PROMPTS: dict[str, list[str]] = {
    "meme": ["a meme with a funny caption", "an image macro with text", "a quote written on a plain background",
             "a motivational quote image", "a sayings picture shared on facebook", "a joke picture with text"],
    "screenshot": ["a screenshot of a smartphone app", "a screenshot of a social media post",
                   "a screenshot of a chat conversation", "a screenshot of a website", "a screenshot of a phone screen"],
    "greeting": ["a greeting card image with flowers and text", "a good morning greeting picture",
                 "a cartoon sticker", "a birthday greeting image", "a clipart illustration"],
    "document": ["a photo of a whiteboard", "a photo of a document", "a photo of a receipt",
                 "a photo of a printed page with text", "a photo of handwritten notes"],
    "photo": ["a photo of people", "a photo of a person", "a selfie", "a group photo", "a landscape photo",
              "a photo of a family celebration", "a photo of an animal", "a photo of food", "a photo of a building",
              "a photo of a city street", "a photo of nature", "a photo of a child", "a photo of a wedding",
              "a holiday photo at the beach", "a photo of a car", "a photo of a room",
              "a close-up selfie", "a portrait photo of an elderly person", "people at a dinner party",
              "a candid photo of friends", "a person hiding their face", "a photo taken at night",
              "a photo of a tractor in a field", "a photo of a farm", "a photo of a sports event",
              "a photo of a concert", "a photo of a garden", "a blurry snapshot"],
}


def model_dir() -> Path:
    return settings.data_dir / "models" / "clip"


def models_present() -> bool:
    return all((model_dir() / n).is_file() for n in FILES)


def download_models(job=None) -> None:
    d = model_dir()
    d.mkdir(parents=True, exist_ok=True)
    total_done = 0
    for i, (name, rel) in enumerate(FILES.items(), 1):
        if (d / name).is_file():
            continue
        req = urllib.request.Request(f"{BASE_URL}/{rel}", headers={"User-Agent": "KoalaSift"})
        tmp = d / (name + ".part")
        with urllib.request.urlopen(req, timeout=60) as r, open(tmp, "wb") as out:
            total = int(r.headers.get("Content-Length") or 0)
            if job:
                job.update(force=True, phase=M("classify.phase_loading", i=i, n=len(FILES), name=name),
                           total=total, done=0, bytes_total=total, bytes_done=0)
            done = 0
            while True:
                chunk = r.read(1 << 20)
                if not chunk:
                    break
                out.write(chunk)
                done += len(chunk)
                if job:
                    job.update(done=done, bytes_done=done)
                    job.checkpoint()
        os.replace(tmp, d / name)
        total_done += 1
    _Clip.get()                     # fails early if the files cannot be loaded
    if job:
        job.update(force=True, message=M("classify.loaded"))


class _Clip:
    _inst = None

    def __init__(self, threads: int = 1):
        import onnxruntime as ort
        from tokenizers import Tokenizer
        ort.set_default_logger_severity(3)
        so = ort.SessionOptions()
        so.intra_op_num_threads = threads
        so.inter_op_num_threads = 1
        so.log_severity_level = 3
        d = model_dir()
        self.vis = ort.InferenceSession(str(d / "vision.onnx"), so, providers=["CPUExecutionProvider"])
        self.txt = ort.InferenceSession(str(d / "text.onnx"), so, providers=["CPUExecutionProvider"])
        self.tok = Tokenizer.from_file(str(d / "tokenizer.json"))
        self.vis_in = self.vis.get_inputs()[0].name
        self.vis_out = _pick_output(self.vis, "image_embeds")
        self.txt_inputs = [i.name for i in self.txt.get_inputs()]
        self.txt_out = _pick_output(self.txt, "text_embeds")

    @classmethod
    def get(cls) -> "_Clip":
        if cls._inst is None:
            cls._inst = cls()
        return cls._inst

    def image(self, batch: np.ndarray) -> np.ndarray:
        v = self.vis.run([self.vis_out], {self.vis_in: batch})[0]
        return v / (np.linalg.norm(v, axis=1, keepdims=True) + 1e-9)

    def text(self, prompts: list[str]) -> np.ndarray:
        out = []
        for p in prompts:                       # one at a time: no padding needed
            ids = np.array([self.tok.encode(p).ids], np.int64)
            feed = {}
            for name in self.txt_inputs:
                feed[name] = ids if "ids" in name else np.ones_like(ids)
            v = self.txt.run([self.txt_out], feed)[0][0]
            out.append(v / (np.linalg.norm(v) + 1e-9))
        return np.stack(out).astype(np.float32)


def _pick_output(sess, want: str) -> str:
    names = [o.name for o in sess.get_outputs()]
    return want if want in names else names[0]


def preprocess(path: Path) -> tuple[np.ndarray, dict]:
    """224x224 CLIP input from a thumbnail plus brightness statistics."""
    im = Image.open(path).convert("RGB")
    g = np.asarray(im.convert("L"), np.float32)
    stats = {"luma": float(g.mean()), "dark": float((g < 25).mean()), "bright": float((g > 245).mean())}
    w, h = im.size
    s = 224 / min(w, h)
    im = im.resize((max(224, round(w * s)), max(224, round(h * s))), Image.Resampling.BICUBIC)
    w, h = im.size
    l, t = (w - 224) // 2, (h - 224) // 2
    a = (np.asarray(im.crop((l, t, l + 224, t + 224)), np.float32) / 255.0 - MEAN) / STD
    return a.transpose(2, 0, 1), stats


def text_embeddings(con) -> tuple[list[str], list[str], np.ndarray]:
    """(categories per prompt, prompts, embeddings), cached in index.db ai_text."""
    cats, prompts = [], []
    for c, ps in PROMPTS.items():
        for p in ps:
            cats.append(c)
            prompts.append(p)
    have = {r["prompt"]: np.frombuffer(r["emb"], np.float32) for r in con.execute("SELECT prompt, emb FROM ai_text")}
    missing = [p for p in prompts if p not in have]
    if missing:
        embs = _Clip.get().text(missing)
        for p, e in zip(missing, embs):
            con.execute("INSERT OR REPLACE INTO ai_text(prompt, emb) VALUES(?, ?)", (p, e.tobytes()))
            have[p] = e
    return cats, prompts, np.stack([have[p] for p in prompts])


def classify_batch(paths: list[str]) -> list[tuple[bytes | None, dict | None, str | None]]:
    """Runs in a pool process: embeddings for thumbnails (relative to thumbs_dir)."""
    clip = _Clip.get()
    arrs, metas, out = [], [], []
    for p in paths:
        try:
            a, st = preprocess(Path(settings.thumbs_dir) / p)
            arrs.append(a)
            metas.append((len(out), st))
            out.append([None, st, None])
        except Exception as e:
            out.append([None, None, f"{type(e).__name__}: {e}"[:200]])
    if arrs:
        embs = clip.image(np.stack(arrs).astype(np.float32))
        for (k, _st), e in zip(metas, embs):
            out[k][0] = e.astype(np.float16).tobytes()
    return [tuple(x) for x in out]


def category_probs(img_embs: np.ndarray, cats: list[str], txt: np.ndarray) -> dict[str, np.ndarray]:
    """Softmax over all prompts (CLIP logit scale 100), summed per category."""
    logits = 100.0 * img_embs @ txt.T
    logits -= logits.max(axis=1, keepdims=True)
    p = np.exp(logits)
    p /= p.sum(axis=1, keepdims=True)
    out = {}
    for c in PROMPTS:
        idx = [i for i, x in enumerate(cats) if x == c]
        out[c] = p[:, idx].sum(axis=1)
    return out


TODO_SQL = """
SELECT f.thumb, f.sha256, f.path FROM files f JOIN scope s ON s.folder=f.folder AND s.included=1
WHERE f.status='present' AND f.scanned_at IS NOT NULL AND f.sha256 IS NOT NULL AND f.thumb IS NOT NULL
  AND f.sha256 NOT IN (SELECT sha FROM ai_scan WHERE ver=?)
ORDER BY f.path
"""


def todo(con, flt=None) -> list[tuple[str, str]]:
    """(thumb, sha) without a current vector; flt(path): only sources with the analysis on."""
    seen, out = set(), []
    for r in con.execute(TODO_SQL, (AI_VER,)):
        if flt is not None and not flt(r["path"]):
            continue
        if r["sha256"] not in seen:
            seen.add(r["sha256"])
            out.append((r["thumb"], r["sha256"]))
    return out


def store(con, sha: str, emb: bytes | None, stats: dict | None, err: str | None) -> None:
    st = stats or {}
    con.execute("INSERT OR REPLACE INTO ai_scan(sha, ver, at, emb, luma, dark, bright, error) VALUES(?,?,?,?,?,?,?,?)",
                (sha, AI_VER, time.time(), emb, st.get("luma"), st.get("dark"), st.get("bright"), err))


def remove_models() -> None:
    shutil.rmtree(model_dir(), ignore_errors=True)
