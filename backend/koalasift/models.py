# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Downloaded models and caches: where they live, how big they are, deleting them.

Everything KoalaSift downloads or caches lives below the data folder:

* data/models/opencv_face face detection + recognition (OpenCV Zoo YuNet + SFace, ONNX)
* data/models/buffalo_l   face detection + recognition (InsightFace buffalo_l, ONNX)
* data/models/clip        image classification (CLIP ViT-B/32, quantized ONNX + tokenizer)
* data/models/geonames    place names for events (GeoNames cities15000, CC BY 4.0)
* data/cache              HOME, XDG/HF/torch/pip caches and TMPDIR of the containers
                          (set in docker/entrypoint.py; KoalaSift itself does not use them)
"""
from __future__ import annotations

import os
import shutil
from pathlib import Path

from . import classify, faces, geo
from .config import settings
from .i18n import tr

# label and licence: i18n keys (a licence without a key, like "MIT", is shown as it is)
MODELS = {
    "faces_cv": {"label": "models.faces_cv_label", "licence": "MIT / Apache-2.0", "jobs": ("faces", "models")},
    "faces": {"label": "models.faces_label", "licence": "models.non_commercial",
              "jobs": ("faces", "models")},
    "clip": {"label": "models.clip_label", "licence": "MIT", "jobs": ("classify", "clipmodels")},
    "geonames": {"label": "models.geonames_label", "licence": "CC BY 4.0", "jobs": ("geonames", "events")},
}


def _paths(key: str) -> list[Path]:
    if key == "faces":
        d = faces.model_dir("insightface")
        return [d, d.parent / "buffalo_l.zip.part"]
    if key == "faces_cv":
        return [faces.model_dir("opencv")]
    if key == "clip":
        return [classify.model_dir()]
    if key == "geonames":
        return [geo.data_dir()]
    if key == "cache":
        c = settings.data_dir / "cache"
        # the per-service temp folders are in use while the containers run
        return [p for p in c.iterdir() if p.name != "tmp"] if c.is_dir() else []
    raise KeyError(key)


def size_of(p: Path) -> int:
    if p.is_file():
        return p.stat().st_size
    total = 0
    for dp, _dn, fn in os.walk(p):
        for n in fn:
            try:
                total += os.lstat(os.path.join(dp, n)).st_size
            except OSError:
                pass
    return total


def listing() -> list[dict]:
    out = []
    for key, m in MODELS.items():
        present = {"faces": lambda: faces.models_present("insightface"), "faces_cv": lambda: faces.models_present("opencv"),
                   "clip": classify.models_present, "geonames": geo.present}[key]()
        out.append({"key": key, "label": tr(m["label"]), "licence": tr(m["licence"]), "present": present,
                    "path": "data/models/" + _paths(key)[0].name,
                    "bytes": sum(size_of(p) for p in _paths(key) if p.exists())})
    out.append({"key": "cache", "label": tr("models.cache_label"), "licence": None, "present": True,
                "path": "data/cache", "bytes": sum(size_of(p) for p in _paths("cache"))})
    return out


def delete(key: str) -> int:
    freed = 0
    for p in _paths(key):
        if not p.exists() and not p.is_symlink():
            continue
        freed += size_of(p)
        if p.is_dir() and not p.is_symlink():
            shutil.rmtree(p)
        else:
            p.unlink()
    if key == "faces":
        faces._Models._inst = None
    if key == "faces_cv":
        faces._CvModels._inst = None
    if key == "geonames":
        geo._Cities._inst = None
    return freed


def open_perms() -> None:
    """Keep everything below data/cache and data/models deletable by the host user (no sudo):
    some libraries create private folders (e.g. onnxruntime's device id folder with mode 700)."""
    for root in (settings.data_dir / "cache", settings.data_dir / "models"):
        if not root.is_dir():
            continue
        for dp, dn, fn in os.walk(root):
            for n in dn:
                p = os.path.join(dp, n)
                try:
                    if not os.path.islink(p) and os.stat(p).st_mode & 0o777 != 0o777:
                        os.chmod(p, 0o777)
                except OSError:
                    pass                 # not ours (e.g. created by root): the entrypoint fixes it
            for n in fn:
                p = os.path.join(dp, n)
                try:
                    if not os.path.islink(p) and os.stat(p).st_mode & 0o666 != 0o666:
                        os.chmod(p, os.stat(p).st_mode | 0o666)
                except OSError:
                    pass

