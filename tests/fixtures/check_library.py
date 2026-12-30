#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Check a library made by generate.py with KoalaSift's own analysis code.

  python check_library.py <out_dir> [--meta DIR] [--models DIR] [--no-faces] [--no-clip] [-j N]

Runs inside the KoalaSift image (the koalasift package in /app). It reads manifest.json
(written by generate.py) and verifies, with the functions the worker uses:

  * integrity: every intended-broken file gets the intended verdict, every other file is ok
  * duplicates: byte copies have the same SHA-256, resized copies and series shots are
    within the pHash/dHash distance of the "similar" view; unrelated look-alikes are listed
  * replacements: the healthy copy of every broken file reaches the similarity threshold
    (image comparison of the intact part, or byte comparison for undecodable files), and
    nothing that must not be chosen does
  * faces: the pasted faces are detected and the faces of one person cluster together
  * CLIP: quote pictures, memes, text posts and screenshots are suggested, whiteboards land
    in documents, the bottle photo and the event photos are not suggested; WhatsApp groups

Models: buffalo_l/ and clip/ below --models (default /models), as KoalaSift keeps them in
data/models. Example:

  docker run --rm --user "$(id -u):$(id -g)" --entrypoint python \\
      -v "$PWD/tests:/tests:ro" -v "$PWD/data/synth:/out" \\
      -v "$PWD/data/models:/models:ro" koalasift:local \\
      /tests/fixtures/check_library.py /out/root --meta /out

Exit code 0 when every check passed.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from collections import Counter, defaultdict
from multiprocessing import Pool

WORK = tempfile.mkdtemp(prefix="ks-check-")
os.environ["KS_DATA_DIR"] = WORK
sys.path.insert(0, "/app")

import numpy as np  # noqa: E402

RESULTS: list[tuple[str, bool, str]] = []
ROOT = ""


def check(name: str, ok: bool, detail: str = "") -> bool:
    RESULTS.append((name, bool(ok), detail))
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail else ""), flush=True)
    return ok


def info(text: str) -> None:
    print("     " + text, flush=True)


# ------------------------------------------------------------------ workers
def _analyze(rel: str):
    from koalasift import imaging
    try:
        r = imaging.analyze(os.path.join(ROOT, rel), os.path.join(WORK, "thumbs"))
    except Exception as e:  # pragma: no cover
        r = {"error": f"{type(e).__name__}: {e}"}
    return rel, r


def _faces(args):
    rel, orientation, sha = args
    from koalasift import faces
    try:
        out = faces.process_file(os.path.join(ROOT, rel), orientation, sha, os.path.join(WORK, "thumbs"))["faces"]
        for f in out:
            f["emb"] = np.frombuffer(f["emb"], np.float16).astype(np.float32)
        return rel, out, None
    except Exception as e:
        return rel, [], f"{type(e).__name__}: {e}"


def _init(root):
    global ROOT
    ROOT = root


# ------------------------------------------------------------------ helpers
def bits(a: int, b: int) -> int:
    return ((a ^ b) & 0xFFFFFFFFFFFFFFFF).bit_count()


def folder_of(rel: str) -> str:
    return rel.rsplit("/", 1)[0]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--meta", default=None)
    ap.add_argument("--models", default="/models")
    ap.add_argument("--no-faces", action="store_true")
    ap.add_argument("--no-clip", action="store_true")
    ap.add_argument("-j", type=int, default=max(1, min(6, os.cpu_count() or 1)))
    a = ap.parse_args()
    out = os.path.abspath(a.out)
    meta = a.meta or out
    os.makedirs(os.path.join(WORK, "thumbs"), exist_ok=True)
    os.symlink(os.path.abspath(a.models), os.path.join(WORK, "models"))
    man = json.load(open(os.path.join(meta, "manifest.json")))
    reg = json.load(open(os.path.join(meta, "regression.json")))
    files = man["files"]
    images = sorted(k for k, v in files.items() if v.get("expect") != "companion")
    _init(out)

    # ---- every file on disk is described, and the other way round
    on_disk = set()
    for dp, _dn, fns in os.walk(out):
        for fn in fns:
            on_disk.add(os.path.relpath(os.path.join(dp, fn), out))
    on_disk -= {"manifest.json", "regression.json"}
    check("manifest covers exactly the files on disk", on_disk == set(files),
          f"missing={sorted(on_disk - set(files))[:3]} extra={sorted(set(files) - on_disk)[:3]}")
    dirs = man.get("dirs", {})

    def D(path: str) -> str:
        """German folder path of the default layout -> folder path in this library (--names)."""
        return "/".join(dirs.get(p, p) for p in path.split("/"))
    reg_dir = (man["prefix"] + "/" if man["prefix"] else "") + D("Regression") + "/"
    reg_files = {k for k in files if k.startswith(reg_dir)}
    check("regression.json lists every file of the Regression folder", reg_files == {c["path"] for c in reg},
          f"{len(reg_files)} files, {len(reg)} entries")
    for k, v in files.items():
        if v.get("expect") == "companion":
            check(f"live photo partner {k.rsplit('/', 1)[-1]} next to its picture", v["of"] in files)

    # ---- analysis (the scan worker's function)
    with Pool(a.j, initializer=_init, initargs=(out,)) as pool:
        res = dict(pool.map(_analyze, images, chunksize=4))
    errors = {k: r["error"] for k, r in res.items() if r.get("error")}
    check("analysis ran without errors (thumbnails written)", not errors, str(list(errors.items())[:3]))

    # ---- integrity
    bad = []
    for rel in images:
        exp, r = files[rel], res[rel]
        if exp["expect"] == "ok":
            if r.get("integrity") != "ok" or r.get("severity"):
                bad.append((rel, "expected ok", r.get("integrity"), r.get("severity"), r.get("integrity_detail")))
        elif exp["expect"] == "certain":
            if r.get("severity") != "certain" or r.get("integrity") not in exp["kinds"]:
                bad.append((rel, f"expected certain {exp['kinds']}", r.get("integrity"), r.get("severity"),
                            r.get("integrity_detail")))
    n_broken = sum(1 for k in images if files[k]["expect"] == "certain")
    check(f"integrity verdicts as intended ({len(images) - n_broken} ok, {n_broken} broken)", not bad,
          "; ".join(map(str, bad[:6])))
    kinds = Counter(res[k].get("integrity") for k in images if files[k]["expect"] == "certain")
    info(f"broken kinds: {dict(kinds)}")
    kap = [k for k in images if "/" + D("Fotos/Kaputt") + "/" in "/" + k]
    kk = {res[k]["integrity"] for k in kap}
    check("Fotos/Kaputt: 6 certain, kinds cover truncated/gray_area/zero_padded",
          len(kap) == 6 and {"truncated", "gray_area", "zero_padded"} <= kk
          <= {"truncated", "gray_area", "zero_padded", "corrupt_data"}, str(sorted(kk)))

    # ---- videos: metadata as generated
    vbad = []
    for k in images:
        v = files[k]
        if v.get("media") != "video":
            continue
        r = res[k]
        if r.get("media") != "video":
            vbad.append((k, "media", r.get("media")))
        if v.get("duration") and abs((r.get("duration") or 0) - v["duration"]) > 0.3:
            vbad.append((k, "duration", r.get("duration")))
        if v.get("width") and (r.get("width"), r.get("height")) != (v["width"], v["height"]):
            vbad.append((k, "size", r.get("width"), r.get("height")))
        if v.get("taken_at") and not (r.get("taken_at") or "").startswith(v["taken_at"][:10]):
            vbad.append((k, "taken_at", r.get("taken_at")))
    n_vid = sum(1 for k in images if files[k].get("media") == "video")
    check(f"videos: media, duration, size (rotation applied) and date as generated ({n_vid} videos)", not vbad, str(vbad[:4]))

    # ---- duplicates
    sha = {k: res[k].get("sha256") for k in images}
    dup_bad = [k for k in images if files[k].get("dupe_of") and sha[k] != sha[files[k]["dupe_of"]]]
    check("byte copies have the same SHA-256", not dup_bad, str(dup_bad[:3]))
    groups = defaultdict(set)
    for k in images:
        groups[sha[k]].add(k)
    exact = [g for g in groups.values() if len(g) > 1]
    hk = [g for g in exact if any("/" + D("Handy Kopie") + "/" in x for x in g)]
    check("exact duplicate groups Fotos/Handy vs Handy Kopie >= 30", len(hk) >= 30, f"{len(hk)} (all exact groups {len(exact)})")
    sim_bad = []
    for k in images:
        s = files[k].get("similar_to")
        if s and files[k].get("media") == "video":
            from koalasift.video import VIDEO_MAX_DIST, durations_match, frame_distance
            vd = frame_distance(res[k].get("vhash"), res[s].get("vhash"))
            if vd is None or vd > VIDEO_MAX_DIST or not durations_match(res[k].get("duration"), res[s].get("duration")):
                sim_bad.append((k.rsplit("/", 1)[-1], "video", vd))
            continue
        if s and files[k]["expect"] == "ok" and files[s]["expect"] == "ok" and res[k].get("phash") is not None and res[s].get("phash") is not None:
            pd, dd = bits(res[k]["phash"], res[s]["phash"]), bits(res[k]["dhash"], res[s]["dhash"])
            if pd > 6 or dd > 12:
                sim_bad.append((k.rsplit("/", 1)[-1], pd, dd))
    n_sim = sum(1 for k in images if files[k].get("similar_to"))
    check(f"resized copies / series shots are 'similar' (pHash <= 6, dHash <= 12; {n_sim} pairs)", not sim_bad, str(sim_bad[:6]))
    # unrelated look-alikes (just reported: they only make extra groups in the similar view)
    rel_of = {}

    def root_of(x):
        while rel_of.get(x, x) != x:
            x = rel_of[x]
        return x
    for k in images:
        for key in ("dupe_of", "similar_to", "healthy_copy_of", "replacement", "not_replacement"):
            for t in (files[k].get(key) if isinstance(files[k].get(key), list) else [files[k].get(key)]):
                if t and root_of(k) != root_of(t):
                    rel_of[root_of(k)] = root_of(t)
    ph = [(k, res[k]["phash"], res[k]["dhash"]) for k in images if res[k].get("phash") is not None]
    unrelated = []
    for i in range(len(ph)):
        for j in range(i + 1, len(ph)):
            if sha[ph[i][0]] == sha[ph[j][0]] or root_of(ph[i][0]) == root_of(ph[j][0]):
                continue
            if bits(ph[i][1], ph[j][1]) <= 6 and bits(ph[i][2], ph[j][2]) <= 12:
                unrelated.append((ph[i][0].rsplit("/", 1)[-1], ph[j][0].rsplit("/", 1)[-1]))
    info(f"unrelated pairs within pHash <= 6 / dHash <= 12 (extra groups in the similar view): {len(unrelated)} {unrelated[:8]}")

    # ---- replacements (broken.py measures)
    from koalasift import broken
    broken.abs_path = lambda p: os.path.join(out, p)
    cat = {}
    for k in images:
        r = res[k]
        if r.get("sha256"):
            cat[k] = {**r, "path": k, "id": k}

    def sim_detail(b, c):
        box = broken._intact_box(b)
        vis = broken._image_similarity(b, c, broken._trim(box)) if box is not None else None
        s, how = vis, ("image" if vis is not None else None)
        if vis is None or vis < 0.97:
            byt = broken._byte_similarity(b, c)
            if byt is not None and (s is None or byt > s) and byt >= 0.5:
                s, how = byt, "bytes"
        return s, how

    def ar(f):
        w, h = f.get("width"), f.get("height")
        return (w / h) if w and h else None

    rep_bad, rep_info = [], []
    for k in images:
        exp = files[k]
        if exp["expect"] != "certain":
            continue
        b = cat[k]
        fam = broken.FAMILY.get(b.get("format") or "")
        arb = ar(b)
        sims = {}
        for c in cat.values():
            if c["path"] == k or c["sha256"] == b["sha256"] or c.get("integrity") != "ok":
                continue
            if fam and broken.FAMILY.get(c.get("format") or "") != fam:
                continue
            arc = ar(c)
            if arb and arc and abs(arb - arc) > 0.02 * arb:
                continue
            s, how = sim_detail(b, c)
            if s is not None:
                sims[c["path"]] = (s, how)
        passing = {p: v for p, v in sims.items() if v[0] >= 0.9}
        want = exp.get("replacement")
        name = k.rsplit("/", 1)[-1]
        if want:
            got = sims.get(want)
            if not got or got[0] < 0.9:
                rep_bad.append(f"{name}: replacement {want.rsplit('/', 1)[-1]} only {got}")
            if exp.get("method") and got and got[1] != exp["method"]:
                rep_bad.append(f"{name}: matched by {got[1]}, expected {exp['method']}")
            strict = k.startswith(reg_dir) or D("Unsicher Test") in k
            if strict:
                others = [p for p in passing if sha[p] != sha[want]]
                if others:
                    rep_bad.append(f"{name}: other pictures pass the threshold: {[(p.rsplit('/', 1)[-1], passing[p]) for p in others]}")
        elif exp.get("replacement_in"):
            if not any(p.startswith(exp["replacement_in"] + "/") for p in passing):
                rep_bad.append(f"{name}: no copy >= 0.9 in {exp['replacement_in']}")
        else:
            if passing:
                rep_bad.append(f"{name}: has no real copy but passes: {[(p.rsplit('/', 1)[-1], v) for p, v in passing.items()]}")
        for p in exp.get("not_replacement", []):
            v = sims.get(p)
            if v and v[0] >= 0.9:
                rep_bad.append(f"{name}: {p.rsplit('/', 1)[-1]} must not pass but has {v}")
            rep_info.append(f"{name}: look-alike {p.rsplit('/', 1)[-1]} -> {v}")
        best = max(sims.items(), key=lambda kv: kv[1][0], default=None)
        rep_info.append(f"{name} ({res[k]['integrity']}, intact {res[k].get('intact_fraction')}): best "
                        f"{best and (best[0].rsplit('/', 2)[-2] + '/' + best[0].rsplit('/', 1)[-1], best[1])}, {len(passing)} >= 0.9")
    check("replacements: healthy copies found, look-alikes below the threshold", not rep_bad, " | ".join(rep_bad[:6]))
    for line in rep_info:
        info(line)

    # ---- faces
    face_rows = {}
    file_persons = defaultdict(set)
    if not a.no_faces:
        from koalasift import faces as F
        todo, seen = [], set()
        for k in images:
            r = res[k]
            if not r.get("sha256") or r["sha256"] in seen:
                continue
            if r.get("integrity") != "ok" and (r.get("intact_fraction") or 0) < 0.15:
                continue
            seen.add(r["sha256"])
            todo.append((k, r.get("orientation"), r["sha256"]))
        with Pool(max(1, min(a.j, 4)), initializer=_init, initargs=(out,)) as pool:
            for rel, fl, err in pool.imap_unordered(_faces, todo, chunksize=2):
                face_rows[rel] = fl
                if err:
                    info(f"faces error {rel}: {err}")
        expected = matched = false_pos = 0
        labels, embs = [], []
        missed = []
        for rel, fl in face_rows.items():
            exp = [f for f in (files[rel].get("faces") or [])]
            if files[rel]["expect"] != "ok":
                continue
            used = set()
            for f in fl:
                cx, cy = f["x"] + f["w"] / 2, f["y"] + f["h"] / 2
                hit = None
                for n, e in enumerate(exp):
                    x1, y1, x2, y2 = e["box"]
                    mx, my = (x2 - x1) * 0.35, (y2 - y1) * 0.35
                    if n not in used and x1 - mx <= cx <= x2 + mx and y1 - my <= cy <= y2 + my:
                        hit = n
                        break
                if hit is None:
                    false_pos += 1
                    labels.append(None)
                else:
                    used.add(hit)
                    file_persons[rel].add(exp[hit]["person"])
                    matched += 1
                    labels.append(exp[hit]["person"])
                embs.append(f["emb"] / (np.linalg.norm(f["emb"]) + 1e-9))
            expected += len(exp)
            if len(used) < len(exp):
                missed.append((rel.rsplit("/", 1)[-1], len(exp) - len(used)))
        check(f"faces detected: {matched}/{expected} pasted faces found", expected and matched >= 0.9 * expected,
              f"missed in {missed[:6]}")
        check("hardly any faces where none was pasted", false_pos <= max(3, expected // 50), f"{false_pos} extra faces")
        X = np.stack(embs)
        cl = F._dbscan(X, F.CLUSTER_SIM, F.MIN_FACES)
        by_person = defaultdict(Counter)
        by_cluster = defaultdict(Counter)
        for lab, c in zip(labels, cl.tolist()):
            if lab:
                by_person[lab][c] += 1
            by_cluster[c][lab] += 1
        ok_persons = []
        for p, cnt in sorted(by_person.items()):
            c, n = cnt.most_common(1)[0]
            tot = sum(cnt.values())
            purity = by_cluster[c][p] / sum(by_cluster[c].values()) if c != -1 else 0
            info(f"person {p}: {tot} faces, {n} in cluster {c} (purity {purity:.2f}), spread {dict(cnt)}")
            ok_persons.append(c != -1 and n >= 0.9 * tot and purity >= 0.95)
        clusters = sorted(set(cl.tolist()) - {-1})
        check(f"faces of one person cluster together ({len(by_person)} persons -> {len(clusters)} clusters)",
              all(ok_persons) and len(clusters) == len(by_person), "")
        # pairwise similarity summary
        P = sorted(by_person)
        L = np.array([lab or "" for lab in labels])
        for p in P:
            Xp = X[L == p]
            s_in = (Xp @ Xp.T)[np.triu_indices(len(Xp), 1)]
            s_out = (Xp @ X[(L != p) & (L != "")].T).ravel()
            info(f"{p}: within min {s_in.min():.2f} median {np.median(s_in):.2f}; to others max {s_out.max():.2f}")

    # ---- CLIP suggestions (suggest.py logic, persons = detected faces)
    if not a.no_clip:
        from koalasift import classify, suggest
        from koalasift.catalog import has_camera
        from pathlib import Path
        clip = classify._Clip.get()
        cats_, prompts = [], []
        for c, ps in classify.PROMPTS.items():
            for p in ps:
                cats_.append(c)
                prompts.append(p)
        txt = clip.text(prompts)
        keys = [k for k in images if res[k].get("thumb")]
        embs, stats = [], {}
        for i in range(0, len(keys), 16):
            arrs = []
            for k in keys[i:i + 16]:
                arr, st = classify.preprocess(Path(WORK) / "thumbs" / res[k]["thumb"])
                arrs.append(arr)
                stats[k] = st
            embs.append(clip.image(np.stack(arrs).astype(np.float32)))
        E = np.concatenate(embs).astype(np.float16).astype(np.float32)
        E /= np.linalg.norm(E, axis=1, keepdims=True) + 1e-9
        P = classify.category_probs(E, cats_, txt)
        probs = {k: {c: float(P[c][n]) for c in P} for n, k in enumerate(keys)}
        sugg, wa_sub = {}, {}
        for k in keys:
            f = {**res[k], "path": k, "name": k.rsplit("/", 1)[-1], "folder": folder_of(k)}
            if f.get("severity") == "certain":
                continue
            p = probs[k]
            marks = [""] * len(face_rows.get(k, []))
            CATS = suggest.CATS
            s = {c: 0.0 for c in CATS}
            junk = 1.0 - p["photo"]
            top = max(("meme", "screenshot", "greeting", "document"), key=lambda c: p[c])
            for c in ("meme", "screenshot", "greeting", "document"):
                s[c] = junk if c == top else p[c]
            name, cam = f["name"], has_camera(f)
            if suggest._SHOT.search(name):
                s["screenshot"] = max(s["screenshot"], s["document"], s["meme"], 0.9) + 0.01
            elif not cam and f.get("format") == "PNG" and f.get("width") and f.get("height") \
                    and max(f["width"], f["height"]) / max(1, min(f["width"], f["height"])) >= 1.7:
                s["screenshot"] = max(s["screenshot"], 0.45 + s["screenshot"])
            if name.upper().startswith("FB_IMG"):
                for c in ("meme", "greeting"):
                    s[c] += 0.15
            if suggest._WA.match(name) and not marks:
                for c in ("meme", "greeting", "screenshot"):
                    s[c] += 0.05
            for c in ("meme", "greeting", "screenshot"):
                s[c] += 0.05 if not cam else -0.15
            if marks:
                for c in ("meme", "greeting", "screenshot"):
                    s[c] -= 0.3
                s["document"] -= 0.15
            if cam:
                q = []
                sh = f.get("sharpness")
                if sh is not None and sh < 15:
                    q.append(0.75)
                elif sh is not None and sh < 30:
                    q.append(0.55)
                if stats[k]["dark"] > 0.6:
                    q.append(0.65)
                if stats[k]["bright"] > 0.5:
                    q.append(0.6)
                if f.get("width") and f.get("height") and f["width"] * f["height"] < 300_000:
                    q.append(0.5)
                if f.get("jpeg_quality") and f["jpeg_quality"] < 35:
                    q.append(0.45)
                if q:
                    q.sort(reverse=True)
                    s["poor"] = min(0.98, q[0] + 0.1 * (len(q) - 1)) - (0.1 if marks else 0)
            best = max(CATS, key=lambda c: s[c])
            score = round(min(1.0, max(0.0, s[best])), 3)
            sugg[k] = (best, score, round(junk, 3))
            if suggest.whatsapp_evidence(f):
                w_, h_ = f.get("width") or 1, f.get("height") or 1
                aspect = max(w_, h_) / max(1, min(w_, h_))
                if suggest._SHOT.search(name) or (junk >= 0.5 and aspect >= 1.5 and top == "screenshot"):
                    wa_sub[k] = "screenshot"
                elif junk >= 0.5:
                    wa_sub[k] = "meme"
                elif marks:
                    wa_sub[k] = "photo_people"
                else:
                    wa_sub[k] = "photo_nofaces"
        regp = {c["path"]: c for c in reg}
        sug = {k: v for k, v in sugg.items() if v[1] >= 0.6}

        def show(ks):
            return str({k.rsplit("/", 1)[-1]: sugg.get(k) for k in ks})
        junk_reg = [p for p, c in regp.items() if c["note"] in ("Spruchbild", "Meme", "Textpost")]
        hit = [p for p in junk_reg if p in sug and sug[p][0] in ("meme", "screenshot", "greeting")]
        check(f"CLIP: quote pictures, meme, text posts suggested ({len(hit)}/{len(junk_reg)})",
              len(hit) >= len(junk_reg) - 1, show(junk_reg))
        docs = [p for p, c in regp.items() if c["kind"] == "document"]
        check("CLIP: whiteboards/notes/documents land in 'document' (if suggested at all)",
              all(sug[p][0] == "document" for p in docs if p in sug), show(docs))
        bottle = [p for p, c in regp.items() if c["note"] == "Flasche"]
        check("CLIP: the bottle photo is not a meme/screenshot/greeting",
              all(not (p in sug and sug[p][0] in ("meme", "screenshot", "greeting")) for p in bottle), show(bottle))
        ev = [k for k in keys if "/" + D("Fotos/Event") + "/" in "/" + k]
        ev_s = [k for k in ev if k in sug and sug[k][0] != "poor"]
        check(f"CLIP: event photos with people rarely suggested ({len(ev_s)}/{len(ev)})", len(ev_s) <= max(1, len(ev) // 10),
              show(ev_s[:4]))
        shots = [k for k in keys if "/" + D("Bilder/Screenshots") + "/" in "/" + k]
        check("screenshots suggested as 'screenshot'", all(k in sug and sug[k][0] == "screenshot" for k in shots),
              show([k for k in shots if not (k in sug and sug[k][0] == "screenshot")][:4]))
        other_memes = [k for k in keys if files[k].get("category") == "meme" and not k.startswith(reg_dir)]
        hit2 = [k for k in other_memes if k in sug and sug[k][0] in ("meme", "screenshot", "greeting")]
        check(f"CLIP: other quote pictures / memes / FB images suggested ({len(hit2)}/{len(other_memes)})",
              len(hit2) >= 0.85 * len(other_memes), show([k for k in other_memes if k not in hit2][:5]))
        wat = [k for k in keys if "/" + D("WhatsApp Test") + "/" in "/" + k]
        check("WhatsApp test folder: groups as intended",
              all(wa_sub.get(k) == files[k].get("wa_sub") for k in wat), str({k.rsplit('/', 1)[-1]: wa_sub.get(k) for k in wat}))
        n_wa = len(wa_sub)
        subs = Counter(wa_sub.values())
        check(f"WhatsApp cluster > 50 pictures ({n_wa}), all four groups present", n_wa > 50 and all(subs[s] for s in suggest.WA_SUBS),
              str(dict(subs)))
        # the e2e tests mark one person "keep" and merge a second one into it: their pictures
        # leave the cluster. Worst case: the two persons with the most pictures.
        if file_persons:
            imgs = Counter(p for k in file_persons for p in file_persons[k])
            top2 = {p for p, _ in imgs.most_common(2)}
            same = defaultdict(set)
            for k in images:
                same[sha[k]].add(k)
            left = [k for k in wa_sub if not any(file_persons.get(x, set()) & top2 for x in same[sha[k]])]
            check(f"WhatsApp cluster still > 50 when two persons are marked 'keep' ({len(left)})", len(left) > 50)
        wa_exp = [k for k in wa_sub if files[k].get("wa_sub")]
        agree = [k for k in wa_exp if wa_sub[k] == files[k]["wa_sub"]]
        check(f"WhatsApp groups match the intended content ({len(agree)}/{len(wa_exp)})", len(agree) >= 0.9 * len(wa_exp),
              show([k for k in wa_exp if k not in agree][:5]))
        # plain photos taken for graphics (just reported)
        plain = [k for k in keys if files[k].get("kind") in ("photo", "burst", "reduced-copy", "full-copy", "dark", "webp", "heic")
                 and not face_rows.get(k)]
        plain_s = Counter(sug[k][0] for k in plain if k in sug)
        info(f"suggestions for {len(plain)} plain photos without faces: {dict(plain_s)}")
        info(f"all suggestions: {dict(Counter(v[0] for v in sug.values()))}")
        for k in sorted(regp):
            info(f"  {regp[k]['note'] or regp[k]['kind']:45s} {k.rsplit('/', 1)[-1]:32s} {sugg.get(k)}")

    failed = [r for r in RESULTS if not r[1]]
    print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} checks passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
