#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Plain checks (no server) for 0.16: preselection file imported at most once, learning detection (logistic regression, examples, auto
training), automatic tags (word list, choice of tags), best picture of a group, content split
and name suggestion of events, video frame step.

  python3 tests/test_016.py
"""
import datetime as dt
import os
import sys
import tempfile

os.environ.setdefault("KS_SECRET_KEY", "test-secret-" + "x" * 20)
os.environ.setdefault("KS_DATA_DIR", tempfile.mkdtemp(prefix="ks-test-"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))

import numpy as np  # noqa: E402

from koalasift import db, events, learn, quality, search, tags, videoframes  # noqa: E402
from koalasift.tags_terms import TERMS  # noqa: E402

results = []


def check(name, cond, detail=""):
    results.append((name, bool(cond)))
    print(("PASS " if cond else "FAIL ") + name + (f"  ({detail})" if detail and not cond else ""), flush=True)


# ------------------------------------------------------------ learn: model
rng = np.random.default_rng(1)
n, d = 120, 40
X = rng.normal(size=(n, d)).astype(np.float32)
y = (X[:, 0] + 0.5 * X[:, 1] > 0).astype(np.float64)
w = np.ones(n)
m = learn.fit(X, y, w)
acc_train = float(((learn.predict(m, X) >= 0.5) == (y == 1)).mean())
check("learn: fits a separable problem", acc_train > 0.9, acc_train)
cv = learn.cv_accuracy(X, y, w)
check("learn: held-out accuracy well above chance", cv > 0.8, cv)
yr = rng.integers(0, 2, n).astype(np.float64)
cvr = learn.cv_accuracy(X, yr, w)
check("learn: random labels give about chance", 0.25 < cvr < 0.75, cvr)
# imbalanced kinds: balanced weights keep the rare class
yi = np.zeros(n)
yi[:12] = 1
Xi = X.copy()
Xi[:12, 2] += 3.0
mi = learn.fit(Xi, yi, w)
check("learn: rare class still found (class balance)", float((learn.predict(mi, Xi[:12]) >= 0.5).mean()) >= 0.75)
check("learn: probabilities in 0..1", float(learn.predict(m, X).min()) >= 0 and float(learn.predict(m, X).max()) <= 1)
check("learn: alias greeting -> meme", learn.learn_cat("greeting") == "meme" and learn.learn_cat("poor") == "failed")
check("learn: unknown category ignored", learn.learn_cat("photo") is None)
check("learn: mix keeps 0..1", 0 <= learn.mix(1.5, 1.0) <= 1 and learn.mix(0.0, 0.0) == 0)
check("learn: mix weights the model", abs(learn.mix(0.0, 1.0) - learn.MIX) < 1e-9)

# ------------------------------------------------------------ learn: examples in the database
db.init_db()
con = db.get_con()

# ------------------------------------------------------------ preselection imported at most once
from koalasift import scope  # noqa: E402
from koalasift.config import settings  # noqa: E402

pre = settings.state_dir / "preselect.json"
PRE = '{"folders": [{"path": "Fotos/Alt", "mode": "exclude"}, {"path": "Fotos/Kopie", "role": "backup"}]}'
pre.write_text(PRE)
scope.import_preselection()
rows = con.execute("SELECT path FROM st.folders ORDER BY path").fetchall()
check("preselect: fresh installation imports the file", [r[0] for r in rows] == ["Fotos/Alt", "Fotos/Kopie"], rows)
check("preselect: import remembered", db.get_prefs(con)["preselect_imported"] > 0)
check("preselect: file renamed after the import", not pre.exists() and (settings.state_dir / "preselect.json.imported").exists())
con.execute("DELETE FROM st.folders")                 # the user clears the folder selection ...
pre.write_text(PRE)                                   # ... and the file is there again (e.g. read-only copy)
scope.import_preselection()                           # restart
check("preselect: empty folder table on restart does not import again",
      con.execute("SELECT COUNT(*) FROM st.folders").fetchone()[0] == 0)
db.set_prefs({"preselect_imported": 0.0}, con)        # installation from before the fix: no marker yet
con.execute("INSERT INTO st.file_flags(path, sha256, flag, at) VALUES('Fotos/x.jpg', ?, 'keep', 1.0)", ("f" * 64,))
scope.import_preselection()
check("preselect: used installation without marker does not import",
      con.execute("SELECT COUNT(*) FROM st.folders").fetchone()[0] == 0)
check("preselect: used installation gets the marker", db.get_prefs(con)["preselect_imported"] > 0)
con.execute("DELETE FROM st.file_flags")
pre.unlink()
r = learn.add_example(con, "a" * 64, "meme", True)
check("examples: stored under its category", r["category"] == "meme" and r["queued"] is None, r)
learn.add_example(con, "a" * 64, "greeting", False, "skip")
row = [tuple(r) for r in con.execute("SELECT label, source FROM st.learn_examples WHERE sha=?", ("a" * 64,))]
check("examples: second answer replaces the first", row == [(0, "skip")], row)
check("examples: unknown category not stored", learn.add_example(con, "b" * 64, "photo", True)["category"] is None)
q = None
for i in range(learn.AUTO_EVERY):
    q = learn.add_example(con, f"{i:064x}", "screenshot", i % 2 == 0)["queued"] or q
check("examples: training queued after AUTO_EVERY new examples", q is not None)
r2 = learn.add_example(con, "c" * 64, "screenshot", True)
check("examples: never queued twice", r2["queued"] is None)
st = learn.status(con)
check("status: counts per category", st["categories"]["screenshot"]["examples"] == learn.AUTO_EVERY + 1
      and st["categories"]["meme"]["examples"] == 1, st["categories"]["screenshot"])
check("status: inactive without a model", not st["categories"]["screenshot"]["active"])
info = learn.train(con, "screenshot")           # no CLIP vectors in this database: nothing usable
check("train: too few usable examples stays inactive", info["active"] is False and info["usable"] == 0, info)
check("train: no active model -> no probabilities", learn.probabilities(con, ["a" * 64]) == {})
check("reset: one category", learn.reset(con, "screenshot") == learn.AUTO_EVERY + 1
      and learn.status(con)["categories"]["meme"]["examples"] == 1)
check("reset: all", learn.reset(con) == 1)

# ------------------------------------------------------------ tags
ens = [en for _, en in TERMS]
check("tags: about 300 terms", 280 <= len(TERMS) <= 400, len(TERMS))
check("tags: no duplicate English keys", len(ens) == len(set(ens)))
check("tags: German and English present", all(de and en for de, en in TERMS))
check("tags: required words present", all(k in ens for k in ("beach", "mountains", "snow", "dog", "cat", "tractor", "wedding", "concert")))
pe = tags.parse_extra(["Mähdrescher = combine harvester", "# comment", "", "Kuh|cow", "Drohne"])
check("tags: user terms parsed", pe == [("Mähdrescher", "combine harvester"), ("Kuh", "cow"), ("Drohne", "drohne")], pe)
check("tags: user terms limited", len(tags.parse_extra([f"w{i}" for i in range(500)])) == tags.MAX_EXTRA)
S = np.array([[0.30, 0.20, 0.20, 0.20, 0.20, 0.20],
              [0.20, 0.31, 0.30, 0.29, 0.20, 0.20],
              [0.25, 0.25, 0.25, 0.25, 0.25, 0.25]], np.float32)
pk = tags.pick(S)
check("tags: at least 3 tags", all(len(p) >= tags.MIN_TAGS for p in pk), pk)
check("tags: at most 5 tags", all(len(p) <= tags.MAX_TAGS for p in pk))
check("tags: best term first", pk[0][0][0] == 0 and pk[1][0][0] == 1, pk)
pk2 = tags.pick(S[:1], mean=S.mean(0))
check("tags: given mean equals computed mean", [j for j, _ in pk2[0]] == [j for j, _ in pk[0]], (pk2, pk))
check("tags: tag words searchable in German", search.translate("Traktor") == "tractor", search.translate("Traktor"))
check("tags: match key finds German word", tags.match_key(con, "Strand") == "beach" and tags.match_key(con, "BEACH") == "beach")
check("tags: no match for unknown word", tags.match_key(con, "Xylofonzz") is None)
db.set_prefs({"tag_terms_extra": ["Mähdrescher = combine harvester"]}, con)
check("tags: user term becomes a tag", tags.match_key(con, "mähdrescher") == "combine harvester")
check("tags: signature changes with the word list", tags.signature(con) != tags.hashlib.sha1(b"").hexdigest()[:16])

# ------------------------------------------------------------ best picture
R = quality._rank01({1: 1.0, 2: 3.0, 3: 2.0, 4: None})
check("quality: rank 0..1, missing counts 0.5", R == {1: 0.0, 2: 1.0, 3: 0.5, 4: 0.5}, R)
check("quality: ties share the rank", quality._rank01({1: 1.0, 2: 1.0, 3: 2.0}) == {1: 0.25, 2: 0.25, 3: 1.0})
files = [{"id": 1, "sha256": "1" * 64, "path": "a.jpg", "sharpness": 20, "width": 2000, "height": 1500, "media": "image"},
         {"id": 2, "sha256": "2" * 64, "path": "b.jpg", "sharpness": 90, "width": 4000, "height": 3000, "media": "image"},
         {"id": 3, "sha256": "3" * 64, "path": "c.mp4", "sharpness": 99, "width": 8000, "height": 6000, "media": "video"}]
b, why = quality.best_of(con, files)
check("quality: sharper, bigger picture wins; videos skipped", b == 2, b)
check("quality: reasons given", "quality.sharper" in str(why) and "quality.higher_res" in str(why), why)
check("quality: one picture -> no suggestion", quality.best_of(con, files[:1]) == (None, []))
check("quality: weights sum to 1", abs(sum(quality.W.values()) - 1) < 1e-9)

# ------------------------------------------------------------ events
t0 = dt.datetime(2023, 5, 6, 10, 0)
a, bvec = np.zeros(8, np.float32), np.zeros(8, np.float32)
a[0], bvec[1] = 1, 1
g = [{"sha": f"s{i}", "t": t0 + dt.timedelta(minutes=5 * i)} for i in range(6)]
g += [{"sha": f"s{i}", "t": t0 + dt.timedelta(hours=3, minutes=5 * i)} for i in range(6, 12)]
embs = {f"s{i}": (a if i < 6 else bvec) for i in range(12)}
parts = events.split_by_content(g, embs, 3)
check("events: content change after a pause splits", [len(p) for p in parts] == [6, 6], [len(p) for p in parts])
g2 = [{"sha": f"s{i}", "t": t0 + dt.timedelta(minutes=5 * i)} for i in range(12)]
check("events: no pause, no split", len(events.split_by_content(g2, embs, 3)) == 1)
same = {f"s{i}": a for i in range(12)}
check("events: same content, no split", len(events.split_by_content(g, same, 3)) == 1)
check("events: small groups untouched", len(events.split_by_content(g[:4], embs, 3)) == 1)
ns = events.name_suggestion({"place": "Lissabon", "start_at": "2023-05-06T10:00:00"},
                            [("beach", "Strand", "beach"), ("sea", "Meer", "sea"), ("sky", "Himmel", "sky")])
check("events: name from place, tags and month", (ns.startswith("Lissabon – Strand, Meer, Mai ") or ns.startswith("Lissabon – Beach, Sea, May "))
      and ns.endswith("2023"), ns)
check("events: name without place", events.name_suggestion({"start_at": "2023-05-06"}, []).endswith("2023"))

# ------------------------------------------------------------ video frames
check("video: step kept in 2..5 s", videoframes.step_of({"video_frame_step": 1}) == 2.0
      and videoframes.step_of({"video_frame_step": 9}) == 5.0 and videoframes.step_of({"video_frame_step": "x"}) == 3.0)

failed = [r for r in results if not r[1]]
print(f"\n{len(results) - len(failed)}/{len(results)} checks passed")
sys.exit(1 if failed else 0)
