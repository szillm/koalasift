#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Plain checks (no server) for 0.17: switches per analysis - dependencies, preset, migration of
an existing index (what ran stays on, nothing is computed again), per-source values, progress,
work lists with the per-source filter, deleting results (persons and names stay).

  python3 tests/test_017.py
"""
import os
import sys
import tempfile
import time

os.environ.setdefault("KS_SECRET_KEY", "test-secret-" + "x" * 20)
os.environ.setdefault("KS_DATA_DIR", tempfile.mkdtemp(prefix="ks-test-"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))

from koalasift import analysis, classify, db, sources  # noqa: E402

results = []


def check(name, cond, detail=""):
    results.append((name, bool(cond)))
    print(("PASS " if cond else "FAIL ") + name + (f"  ({detail})" if detail and not cond else ""), flush=True)


# ------------------------------------------------------------ register and dependencies
ids = [p["id"] for p in analysis.PARTS]
check("register: 13 analyses, base first", len(ids) == 13 and ids[0] == "base", ids)
check("register: every part has reference time, memory and jobs",
      all("sec" in p and "mem" in p and p["jobs"] for p in analysis.PARTS))
check("base is always on and not switchable", analysis.BY_ID["base"]["always"] and "base" not in analysis.SWITCHABLE)
check("sensitive needs OCR and CLIP", set(analysis.requirements("sensitive")) == {"ocr", "clip"}, analysis.requirements("sensitive"))
check("junk needs CLIP", analysis.requirements("junk") == ["clip"])
check("CLIP is needed by junk, OCR, sensitive, video", set(analysis.dependents("clip")) == {"junk", "ocr", "sensitive", "video"})
check("preset 'recommended': all but video", analysis.recommended()["video"] is False
      and all(v for k, v in analysis.recommended().items() if k != "video"))
allon = {i: True for i in analysis.IDS}
new, ch = analysis.resolve(allon, "clip", False)
check("switching CLIP off takes its dependents along", not any(new[i] for i in ("clip", "junk", "ocr", "sensitive", "video"))
      and set(ch) == {"junk", "ocr", "sensitive", "video"}, ch)
off = {**allon, "clip": False, "ocr": False, "sensitive": False, "junk": False}
new, ch = analysis.resolve(off, "sensitive", True)
check("switching sensitive on brings OCR and CLIP", new["ocr"] and new["clip"] and set(ch) == {"ocr", "clip"}, ch)
check("junk stays off when sensitive comes on (only requirements)", new["junk"] is False)
check("consistency: a part without its requirement counts as off",
      analysis._consistent({**allon, "ocr": False})["sensitive"] is False)

# ------------------------------------------------------------ new installation
db.init_db()
con = db.get_con()
got = analysis.migrate(con)
check("new installation: preset 'recommended'", got == analysis.recommended(), got)
check("migration runs once", analysis.migrate(con) is None and db.get_prefs(con)["analysis_migrated"] is True)

# ------------------------------------------------------------ existing index (0.16): what ran stays on
db.set_prefs({"analysis_migrated": False, "analysis_on": {}}, con)
now = time.time()
with db.tx(con):
    con.execute("INSERT INTO st.sources(id, prefix, name, kind, path, created_at) VALUES(1, 'A', 'Alpha', 'folder', '/photos/a', ?)", (now,))
    con.execute("INSERT INTO st.sources(id, prefix, name, kind, path, created_at) VALUES(2, 'B', 'Beta', 'folder', '/photos/b', ?)", (now,))
    for folder in ("A/f", "B/f"):
        con.execute("INSERT INTO scope(folder, included) VALUES(?, 1)", (folder,))
    for i in range(6):
        folder = "A/f" if i < 3 else "B/f"
        con.execute("INSERT INTO files(path, folder, name, ext, size, mtime, status, scanned_at, sha256, thumb, phash, media, added_at, q_luma, sharpness, analysis_ver) "
                    "VALUES(?,?,?,?,?,?, 'present', ?, ?, ?, ?, 'image', ?, 0.5, 100, 2)",
                    (f"{folder}/p{i}.jpg", folder, f"p{i}.jpg", ".jpg", 1000, now, now, f"sha{i}", f"t/{i}.jpg", i, now))
    con.execute("INSERT INTO ai_scan(sha, ver, at) VALUES('sha0', ?, ?)", (classify.AI_VER, now))
    con.execute("INSERT INTO face_scan(sha, n, ver, at) VALUES('sha0', 1, 1, ?)", (now,))
sources.invalidate()
got = analysis.migrate(con)
check("0.16 index: CLIP, junk, faces stay on (they ran)", got["clip"] and got["junk"] and got["faces"], got)
check("0.16 index: never-run model analyses stay off (OCR, sensitive, video, places)",
      not got["ocr"] and not got["sensitive"] and not got["video"] and not got["places"], got)
check("0.16 index: the cheap scan parts are on", all(got[i] for i in ("exact", "similar", "broken", "failed", "dates")), got)
check("0.16 index: nothing is recomputed (the CLIP work list keeps the done picture out)",
      "sha0" not in [s for _, s in classify.todo(con)] and len(classify.todo(con)) == 5)

# ------------------------------------------------------------ switches, per source
r = analysis.set_switch("sensitive", True, con=con)
sw = analysis.switches(con)
check("set: sensitive on brings OCR along", sw["sensitive"] and sw["ocr"] and "ocr" in r["changed"], r)
r = analysis.set_switch("clip", False, con=con)
sw = analysis.switches(con)
check("set: CLIP off takes junk/OCR/sensitive along", not sw["clip"] and not sw["junk"] and not sw["ocr"] and not sw["sensitive"], r)
analysis.set_switch("clip", True, con=con)
analysis.set_switch("faces", False, source="2", con=con)
ov = analysis.overrides(con)
check("per source: only the differing value is stored", ov == {"2": {"faces": False}}, ov)
flt = analysis.Filter("faces", con)
check("filter: source A runs faces, source B not", flt("A/f/p0.jpg") and not flt("B/f/p3.jpg"))
check("is_on: on globally", analysis.is_on("faces", con))
desc = analysis.describe(con)
beta = next(s for s in desc["sources"] if s["id"] == 2)
check("describe: source B marked as differing (faces)", beta["differs"] == ["faces"], beta)
analysis.set_switch("faces", False, con=con)
check("global off, no source on: is_on False", not analysis.is_on("faces", con))
analysis.set_switch("faces", True, source="1", con=con)
check("global off, source A on: is_on True and filter only for A",
      analysis.is_on("faces", con) and analysis.Filter("faces", con)("A/f/p0.jpg") and not analysis.Filter("faces", con)("B/f/p4.jpg"))
analysis.set_switch("faces", True, con=con)
ov = analysis.overrides(con)
check("global switch back and forth: the sources keep their own values", ov == {"2": {"faces": False}, "1": {"faces": True}}, ov)
check("source B still off while global is on", not analysis.Filter("faces", con)("B/f/p3.jpg"))
analysis.reset_source("2", con)
analysis.reset_source("1", con)
check("reset source: no overrides left", analysis.overrides(con) == {})

# CLIP work list per source
analysis.set_switch("clip", False, source="2", con=con)
todo = classify.todo(con, analysis.Filter("clip", con))
check("CLIP work list: only source A (B switched off)", sorted(s for _, s in todo) == ["sha1", "sha2"], todo)
analysis.reset_source("2", con)
# the choice of a scan dialog (job params) replaces the global switch for that run
base = analysis._consistent({**analysis.switches(con), "clip": False})
check("scan dialog choice: CLIP off for this run", analysis.Filter("clip", con, base).any is False)

# ------------------------------------------------------------ progress and plan
prog = analysis.progress(con)
check("progress: base 6 of 6", prog["base"] == {"done": 6, "total": 6}, prog["base"])
check("progress: CLIP 1 of 6", prog["clip"]["done"] == 1 and prog["clip"]["total"] == 6, prog["clip"])
check("progress: faces 1 of 6", prog["faces"]["done"] == 1 and prog["faces"]["total"] == 6, prog["faces"])
check("progress: similar 0 of 6 (not compared yet)", prog["similar"] == {"done": 0, "total": 6}, prog["similar"])
pl = analysis.plan(con)
row = {p["id"]: p for p in pl["parts"]}
check("plan: CLIP has 5 pending and a time", row["clip"]["pending"] == 5 and row["clip"]["seconds"] >= 0, row["clip"])
pl2 = analysis.plan(con, {"faces": False, "clip": False})
row2 = {p["id"]: p for p in pl2["parts"]}
check("plan: switched off in the dialog -> no time, dependents off too",
      row2["faces"]["seconds"] == 0 and not row2["faces"]["on"] and not row2["junk"]["on"], row2["junk"])
check("plan: less time without faces and CLIP", pl2["seconds"] <= pl["seconds"], (pl2["seconds"], pl["seconds"]))
check("plan: memory is the highest running step", pl["mem_mb"] == max(p["mem"] for p in analysis.PARTS if row[p["id"]]["on"]))

# ------------------------------------------------------------ last run
analysis.mark_run(con, ["faces"], when=1234.0)
check("last run recorded per analysis", analysis.last_runs(con)["faces"] == 1234.0)

# ------------------------------------------------------------ deleting results
with db.tx(con):
    con.execute("INSERT INTO faces(sha, idx, x, y, w, h, score) VALUES('sha0', 0, .1, .1, .2, .2, .9)")
    con.execute("INSERT INTO st.persons(id, name, created_at, cover) VALUES(1, 'Anna', ?, 'sha0:0')", (now,))
    con.execute("INSERT INTO st.face_person(face, person_id, how, at) VALUES('sha0:0', 1, 'manual', ?)", (now,))
    con.execute("INSERT INTO sim_pairs(a, b, pdist, ddist) VALUES(1, 2, 3, 3)")
try:
    analysis.delete_results("exact", con)
    check("delete: refused for an analysis without own results", False)
except KeyError:
    check("delete: refused for an analysis without own results", True)
res = analysis.delete_results("faces", con)
check("delete faces: faces gone", res["deleted"] == 1 and con.execute("SELECT COUNT(*) FROM faces").fetchone()[0] == 0
      and con.execute("SELECT COUNT(*) FROM face_scan").fetchone()[0] == 0)
check("delete faces: person and name stay, assignment parked for the next run",
      con.execute("SELECT name FROM st.persons WHERE id=1").fetchone()[0] == "Anna"
      and con.execute("SELECT face FROM st.face_person").fetchone()[0] == "~sha0:0"
      and con.execute("SELECT COUNT(*) FROM face_old").fetchone()[0] == 1)
analysis.delete_results("similar", con)
check("delete similar: pairs gone, files compared again later",
      con.execute("SELECT COUNT(*) FROM sim_pairs").fetchone()[0] == 0
      and con.execute("SELECT COUNT(*) FROM files WHERE sim_at IS NOT NULL").fetchone()[0] == 0)
analysis.delete_results("clip", con)
check("delete CLIP: vectors gone, the work list has all pictures again", len(classify.todo(con)) == 6)
check("catch-up kinds: exact is instant, faces a job", analysis.catchup_kind("exact") is None and analysis.catchup_kind("faces") == "analysis")
check("prefs_put cannot overwrite the switches (analysis_ prefix kept by the server)",
      all(k in db.DEFAULT_PREFS for k in ("analysis_on", "analysis_by_source", "analysis_migrated", "analysis_last")))
check("refusal text names the analysis", '"analysis.off"' in analysis.refuse_text("faces")
      and "analysis.name.faces" in analysis.refuse_text("faces"))

# ------------------------------------------------------------ replaced originals on the source (.koalasift/replaced)
import errno as _errno  # noqa: E402
import hashlib as _hl  # noqa: E402
import json as _json  # noqa: E402
import shutil as _sh  # noqa: E402
from pathlib import Path as _P  # noqa: E402

from koalasift import replaced  # noqa: E402
from koalasift.config import settings as _st  # noqa: E402

_base = _P(tempfile.mkdtemp(prefix="ks-roots-"))
os.environ["KS_ALLOWED_ROOTS"] = str(_base)
_src = _base / "drive"
(_src / "f").mkdir(parents=True)


def _sha(p):
    return _hl.sha256(_P(p).read_bytes()).hexdigest()


with db.tx(con):
    cur = con.execute("INSERT INTO st.sources(prefix,name,kind,path,nc_user,role,writable,uid,fsid,created_at,mode,mode_own) "
                      "VALUES(':drive','Drive','folder',?,NULL,'original',1,'','',?,'preserve',1)", (str(_src), time.time()))
    _sid = cur.lastrowid
sources.invalidate()
lib = sources.by_id(_sid)


def _replace_like(name, data=b"broken-bytes"):
    """What actions._replace_kept does with the files (without index): keep, then swap."""
    t = _src / "f" / name
    t.write_bytes(data)
    sha = _sha(t)
    kept = replaced.keep_original(lib, t, f"f/{name}", 7, sha, con)
    tmp = _src / "f" / ".tmp"
    tmp.write_bytes(b"intact-" + data)
    os.replace(tmp, t)
    extra = {"kept": kept, "sha_broken_file": sha, "copy_from": "x/y.jpg", "file_id": 7, "orig": {"size": len(data)}}
    with db.tx(con):
        c = con.execute("INSERT INTO st.actions(ts, kind, src, reason, extra, status) VALUES(?, 'replace', ?, 'test', ?, 'done')",
                        (time.time(), f":drive/f/{name}", _json.dumps(extra)))
    return c.lastrowid, t, kept, sha


aid, tgt, kept, sha0 = _replace_like("p0.jpg")
kp, _ = replaced.kept_path(kept, con)
check("replaced: original lies on the source in .koalasift/replaced/<date>/<id>/<path>",
      kp and str(kp).startswith(str(_src / ".koalasift" / "replaced") + "/") and str(kp).endswith("/f/p0.jpg")
      and _sha(kp) == sha0, kp)
check("replaced: same drive -> hardlink, no copy", kept["how"] == "link")
check("replaced: nothing in the data folder", not (_st.data_dir / "replaced").exists())
check("replaced: action stores source id + key, no absolute path",
      kept["sid"] == _sid and not kept["key"].startswith("/") and str(_src) not in _json.dumps(kept))
g = replaced.list_kept(con)
grp = next((x for x in g["groups"] if x["source_id"] == _sid), None)
check("list: grouped by source, size and online state", grp and grp["online"] and len(grp["items"]) == 1
      and grp["items"][0]["bytes"] == len(b"broken-bytes"), g)
# the drive comes back under another mount path
_src2 = _base / "drive-moved"
os.rename(_src, _src2)
with db.tx(con):
    con.execute("UPDATE st.sources SET path=? WHERE id=?", (str(_src2), _sid))
sources.invalidate()
sources._online.clear()
lib = sources.by_id(_sid)
kp2, _ = replaced.kept_path(kept, con)
check("other mount path: the kept original is found via the current source root", kp2 and kp2.is_file() and str(_src2) in str(kp2))
replaced.restore_original(kept, _src2 / "f" / "p0.jpg", sha0, con)
check("undo: original back at its place, store emptied (only the empty store folder stays)", _sha(_src2 / "f" / "p0.jpg") == sha0
      and not kp2.exists() and not [f for _, _, fs in os.walk(_src2 / ".koalasift") for f in fs])
with db.tx(con):
    con.execute("UPDATE st.actions SET status='undone' WHERE id=?", (aid,))
os.rename(_src2, _src)
with db.tx(con):
    con.execute("UPDATE st.sources SET path=? WHERE id=?", (str(_src), _sid))
sources.invalidate()
sources._online.clear()
lib = sources.by_id(_sid)

# copy fallback (exFAT / NTFS: no hardlinks)
_link = os.link


def _nolink(*a, **k):
    raise OSError(_errno.EPERM, "no hardlinks")


os.link = _nolink
try:
    a1, t1, k1, s1 = _replace_like("p1.jpg", b"second-broken")
finally:
    os.link = _link
kp1, _ = replaced.kept_path(k1, con)
check("no hardlinks: copy + checksum instead", k1["how"] == "copy" and _sha(kp1) == s1)

# offline drive: listed from the action log, actions refused
_off = _base / "drive-off"
os.rename(_src, _off)
sources.invalidate()
sources._online.clear()
g = replaced.list_kept(con)
grp = next((x for x in g["groups"] if x["source_id"] == _sid), None)
check("offline: group marked not connected, still listed", grp and not grp["online"] and len(grp["items"]) == 1)
try:
    replaced.delete_kept([a1], False, con=con)
    check("offline: delete refused", False)
except replaced.ReplacedError:
    check("offline: delete refused", True)
os.rename(_off, _src)
sources.invalidate()
sources._online.clear()

d = replaced.delete_kept([a1], True, con=con)
check("delete for good: dry run plans, deletes nothing", d["dry_run"] and kp1.exists() and ".koalasift/replaced/" in d["plan"][0]["path"])
try:
    replaced.delete_kept([a1, 99999], False, con=con)
    check("delete for good: unknown entry refused", False)
except replaced.ReplacedError:
    check("delete for good: unknown entry refused", kp1.exists())
d = replaced.delete_kept([a1], False, con=con)
check("delete for good: file gone, empty folders removed, not listed",
      d["deleted"] == [a1] and not kp1.exists() and not [f for _, _, fs in os.walk(_src / ".koalasift") for f in fs]
      and not any(i["action_id"] == a1 for gg in replaced.list_kept(con)["groups"] for i in gg["items"]))
jr = "".join(p.read_text() for p in _st.journal_dir.glob("*.jsonl"))
check("delete for good: journaled", '"kind": "purge"' in jr and "backup_of" in jr)

a2, t2, k2, _ = _replace_like("p2.jpg", b"old")
a3, t3, k3, _ = _replace_like("p3.jpg", b"new")
with db.tx(con):
    con.execute("UPDATE st.actions SET ts=? WHERE id=?", (time.time() - 40 * 86400, a2))
kp2, _ = replaced.kept_path(k2, con)
kp3, _ = replaced.kept_path(k3, con)
db.set_prefs({"replaced_keep_days": 0, "dry_run": False}, con)
check("retention: 'forever' (0) deletes nothing", replaced.expire(con) == 0 and kp2.exists())
db.set_prefs({"replaced_keep_days": 30, "dry_run": True}, con)
check("retention: nothing deleted while the dry run is on", replaced.expire(con) == 0 and kp2.exists())
db.set_prefs({"replaced_keep_days": 30, "dry_run": False}, con)
n = replaced.expire(con)
check("retention 30 days: only the old one deleted", n == 1 and not kp2.exists() and kp3.exists(), n)
db.set_prefs({"replaced_keep_days": 0, "dry_run": True}, con)

# read-only source: replacing refused with an explanation
with db.tx(con):
    con.execute("UPDATE st.sources SET writable=0 WHERE id=?", (_sid,))
sources.invalidate()
check("read-only source: replace blocked with a reason", "Drive" in replaced.block_reason(sources.by_id(_sid), con))
with db.tx(con):
    con.execute("UPDATE st.sources SET writable=1 WHERE id=?", (_sid,))
sources.invalidate()
lib = sources.by_id(_sid)

# own folder instead of the source
_own = _base / "central"
_own.mkdir()
for bad, why in ((str(_src / "f"), "inside a source"), (str(_st.data_dir), "data folder"), ("/etc", "outside the allowed areas")):
    try:
        replaced.validate_dir(bad, _sid)
        check(f"own folder refused: {why}", False)
    except sources.SourceError:
        check(f"own folder refused: {why}", True)
check("own folder accepted inside the allowed areas", replaced.validate_dir(str(_own), _sid) == os.path.realpath(_own))
with db.tx(con):
    con.execute("UPDATE st.sources SET replaced_dir=? WHERE id=?", (str(_own), _sid))
a4, t4, k4, s4 = _replace_like("p4.jpg", b"fourth")
kp4, _ = replaced.kept_path(k4, con)
check("own folder: original stored there in a folder per source", str(kp4).startswith(str(_own / "drive") + "/") and _sha(kp4) == s4
      and k4["custom"] == str(_own))
_sh.rmtree(_own)
check("own folder missing: replace refused, never the data folder", "central" in replaced.block_reason(lib, con))
try:
    replaced.keep_original(lib, t4, "f/p4.jpg", 8, _sha(t4), con)
    check("own folder missing: keep refused", False)
except replaced.ReplacedError:
    check("own folder missing: keep refused", not (_st.data_dir / "replaced").exists())
with db.tx(con):
    con.execute("UPDATE st.sources SET replaced_dir=NULL WHERE id=?", (_sid,))

# migration of data/replaced (0.17 previews) into the source
leg = _st.data_dir / "replaced" / "2026-01-01" / "1-9" / "drive" / "f" / "p9.jpg"
leg.parent.mkdir(parents=True)
leg.write_bytes(b"legacy-broken")
(_src / "f" / "p9.jpg").write_bytes(b"intact")
ls = _sha(leg)
with db.tx(con):
    c = con.execute("INSERT INTO st.actions(ts, kind, src, reason, extra, status) VALUES(?, 'replace', ':drive/f/p9.jpg', 'test', ?, 'done')",
                    (time.time(), _json.dumps({"archive": True, "backup": "2026-01-01/1-9/drive/f/p9.jpg", "file_id": 9,
                                               "sha_broken_file": ls})))
    a9 = c.lastrowid
m = replaced.migrate(con)
e9 = _json.loads(con.execute("SELECT extra FROM st.actions WHERE id=?", (a9,)).fetchone()[0])
kp9, _ = replaced.kept_path(e9.get("kept") or {}, con) if e9.get("kept") else (None, None)
check("migration: moved into the source, verified, action updated", m["moved"] == 1 and kp9 and _sha(kp9) == ls
      and "backup" not in e9 and e9["migrated_from"].startswith("replaced/"), m)
check("migration: data/replaced emptied only after everything arrived", m["left"] == 0 and not (_st.data_dir / "replaced").exists())
jr = "".join(p.read_text() for p in _st.journal_dir.glob("*.jsonl"))
check("migration: journaled", '"migrated": "replaced/2026-01-01' in jr)
leg2 = _st.data_dir / "replaced" / "x" / "orphan.jpg"
leg2.parent.mkdir(parents=True)
leg2.write_bytes(b"?")
m = replaced.migrate(con)
check("migration: a file without its action stays (and is counted)", m["left"] == 1 and leg2.exists())
_sh.rmtree(_st.data_dir / "replaced")

# the id file: both places are read
(_src / ".koalasift").mkdir(exist_ok=True)
(_src / ".koalasift" / "id").write_text('{"id": "abc123"}')
check("id file: .koalasift/id is read too", sources._read_id(str(_src)) == "abc123")
(_src / ".koalasift-id").write_text('{"id": "old456"}')
check("id file: .koalasift-id still wins (older versions)", sources._read_id(str(_src)) == "old456")

# ------------------------------------------------------------ cleanup folder location (cleanup_loc.py)
from koalasift import cleanup_loc, paths as _paths  # noqa: E402

_c = _base / "csrc"
(_c / "a").mkdir(parents=True)
with db.tx(con):
    cur = con.execute("INSERT INTO st.sources(prefix,name,kind,path,nc_user,role,writable,uid,fsid,created_at,mode,mode_own) "
                      "VALUES(':csrc','CSrc','folder',?,NULL,'original',1,'','',?,'cleanup',0)", (str(_c), time.time()))
    _cid = cur.lastrowid
sources.invalidate()
clib = sources.by_id(_cid)
rel = ":csrc/_KoalaSift-Cleanup/2027-01-01/a/x.jpg"
check("cleanup on the source by default (unchanged)", str(_paths.abs_path(rel)) == str(_c / "_KoalaSift-Cleanup/2027-01-01/a/x.jpg"))
_trash = _base / "trash"
_trash.mkdir()
for bad, why in ((str(_c / "a"), "inside a source"), (str(_base), "contains a source"), (str(_st.data_dir), "data folder")):
    try:
        cleanup_loc.validate_dir(bad)
        check(f"central cleanup folder refused: {why}", False)
    except sources.SourceError:
        check(f"central cleanup folder refused: {why}", True)
_libdir = _trash / "lib"
_libdir.mkdir()
with db.tx(con):
    con.execute("INSERT INTO st.libraries(name, path, template, created_at) VALUES('L', ?, '', ?)", (str(_libdir), time.time()))
try:
    cleanup_loc.validate_dir(str(_trash))
    check("central cleanup folder refused: contains a library", False)
except sources.SourceError:
    check("central cleanup folder refused: contains a library", True)
with db.tx(con):
    con.execute("DELETE FROM st.libraries")
# a file in the cleanup folder on the source, then the location changes with "move"
f0 = _c / "_KoalaSift-Cleanup/2027-01-01/a/x.jpg"
f0.parent.mkdir(parents=True)
f0.write_bytes(b"sorted-out")
db.set_prefs({"dry_run": True}, con)
pv = cleanup_loc.change(_cid, str(_trash), True, False)
check("location change: dry run moves nothing and keeps the setting", pv["dry_run"] and f0.exists()
      and cleanup_loc.effective_dir(clib) == "", pv)
db.set_prefs({"dry_run": False}, con)
pv = cleanup_loc.change(_cid, str(_trash), True, True)
check("location change: preview lists files and size", pv["plan"][0]["files"] == 1 and pv["plan"][0]["bytes"] == 10, pv)
r = cleanup_loc.change(_cid, str(_trash), True, False)
cleanup_loc.invalidate()
moved_to = _trash / "csrc/2027-01-01/a/x.jpg"
check("location change with move: file now in <folder>/<source>/..., source folder gone", r["changed"] and r["moved"] == 1
      and moved_to.read_bytes() == b"sorted-out" and not (_c / "_KoalaSift-Cleanup").exists(), r)
check("stored paths stay valid: the same path now maps to the central folder", _paths.abs_path(rel) == moved_to)
check("per source: own value marked as differing", cleanup_loc.public(clib)["cleanup_own"] is True)
check("guard_write accepts the central folder for this source", _paths.guard_write(rel) == moved_to)
# across drives: copy, checksum, then remove (rename refused with EXDEV)
_ren = os.rename
_calls = {"n": 0}


def _xdev(a, b):
    _calls["n"] += 1
    if _calls["n"] == 1:
        raise OSError(_errno.EXDEV, "cross-device")
    return _ren(a, b)


src2 = _c / "a" / "y.jpg"
src2.write_bytes(b"y-bytes")
os.rename = _xdev
try:
    how = cleanup_loc.move_file(src2, _trash / "csrc" / "y.jpg")
finally:
    os.rename = _ren
check("other drive: copied, verified, original removed", how == "copy" and not src2.exists()
      and (_trash / "csrc" / "y.jpg").read_bytes() == b"y-bytes")
(_trash / "csrc" / "y.jpg").unlink()
# automatic emptying: only journaled files, never in the dry run
with db.tx(con):
    con.execute("INSERT INTO st.actions(ts, kind, src, dst, reason, extra, status) VALUES(?, 'move', ':csrc/a/x.jpg', ?, 't', '{}', 'done')",
                (time.time() - 10 * 86400, rel))
stray = _trash / "csrc" / "2027-01-01" / "a" / "stray.jpg"
stray.write_bytes(b"not ours")
db.set_prefs({"cleanup_keep_days": 0, "dry_run": False, "first_write_ack": True}, con)
check("auto-empty: off by default", cleanup_loc.expire(con) == 0 and moved_to.exists())
db.set_prefs({"cleanup_keep_days": 7, "dry_run": True}, con)
check("auto-empty: nothing in the dry run", cleanup_loc.expire(con) == 0 and moved_to.exists())
db.set_prefs({"cleanup_keep_days": 7, "dry_run": False}, con)
n = cleanup_loc.expire(con)
check("auto-empty after 7 days: the journaled file deleted, a foreign file stays", n == 1 and not moved_to.exists() and stray.exists(), n)
db.set_prefs({"cleanup_keep_days": 0, "dry_run": False}, con)
# back to the default
r = cleanup_loc.change(_cid, None, True, False)
cleanup_loc.invalidate()
db.set_prefs({"dry_run": True}, con)
check("back to the default: follows the setting again, stray file moved along", r["changed"]
      and (_c / "_KoalaSift-Cleanup/2027-01-01/a/stray.jpg").exists() and cleanup_loc.public(clib)["cleanup_own"] is False, r)

failed = [r for r in results if not r[1]]
print(f"\n{len(results) - len(failed)}/{len(results)} checks passed")
sys.exit(1 if failed else 0)
