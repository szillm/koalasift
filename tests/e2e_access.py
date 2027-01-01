# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Folders and files with missing rights: shown as a warning with reason and chown command
instead of being left out silently. Against the TEST instance (Nextcloud layout), never real data.

  KS_URL=http://<ip>:8766 KS_PASS=<pw> python3 tests/e2e_access.py [--keep | --cleanup]
  --keep: leave the test folders with wrong owners in place (for tests/ui/ui_access.py),
  --cleanup: only remove them.
"""
import json
import os
import subprocess
import sys
import time
import urllib.parse

sys.path.insert(0, os.path.dirname(__file__))
import e2e_test as E  # noqa: E402

check, req = E.check, E.req
WORKER = os.environ.get("KS_WORKER", E.APP.replace("-app-", "-worker-"))
DIR = f"{E.U}/Rechte Test"            # folder root:root 700 with two images
FILES = f"{E.U}/Rechte Dateien"       # normal folder, two images root:root 600


def root(cmd):
    p = subprocess.run(["docker", "exec", "--user", "0", E.APP, "sh", "-c", cmd], capture_output=True, text=True)
    return p.stdout.strip() + p.stderr.strip()


def q(s):
    return urllib.parse.quote(s, safe="")


def run_job(kind, path):
    req("POST", path)
    t0 = time.time()
    time.sleep(1)
    while time.time() - t0 < 1800:
        j = req("GET", f"/api/jobs/current?kind={kind}")["job"]
        if j and j["kind"] == kind and j["status"] in ("done", "cancelled", "error", "interrupted"):
            return j
        time.sleep(1)
    raise AssertionError("timeout " + kind)


def issues(src=None):
    return req("GET", "/api/access" + (f"?src={q(src)}" if src else ""))


def by_path(r):
    return {i["path"]: i for i in r["items"]}


def cleanup():
    root(f'rm -rf "/library/{DIR}" "/library/{FILES}"')
    req("POST", "/api/folders/rule", {"path": DIR, "mode": None})
    req("POST", "/api/folders/rule", {"path": FILES, "mode": None})


def main():
    code, _, _ = E.raw_post("/api/login", {"username": E.USER, "password": E.PASS}, use_jar=True)
    check("login", code == 200)
    if "--cleanup" in sys.argv:
        cleanup()
        run_job("list", "/api/jobs/list")
        check("cleanup: test folders gone, no new warnings",
              not any(p in by_path(issues()) for p in (DIR, FILES)))
        finish()
        return
    cleanup()
    run_job("list", "/api/jobs/list")
    base = by_path(issues())
    check("before: test folders not reported", DIR not in base and FILES not in base, str(list(base))[:200])

    # ---- prepare: a folder restored as root, and root-owned images in a normal folder
    imgs = [f["path"] for f in E.files_in(f"{E.U}/Fotos/Handy")][:4]
    cmds = [f'mkdir -p "/library/{DIR}" "/library/{FILES}"']
    cmds += [f'cp "/library/{p}" "/library/{DIR}/"' for p in imgs[:2]]
    cmds += [f'cp "/library/{p}" "/library/{FILES}/"' for p in imgs[2:4]]
    cmds += [f'chown -R 0:0 "/library/{DIR}"', f'chmod 700 "/library/{DIR}"',
             f'chown 33:0 "/library/{FILES}"', f'chmod 755 "/library/{FILES}"',
             f'chown 0:0 "/library/{FILES}"/*', f'chmod 600 "/library/{FILES}"/*']
    root(" && ".join(cmds))
    check("prepared: folder owned by root, mode 700", E.stat(DIR) == "0:0:700", E.stat(DIR))

    # ---- listing: both reported, with reason and chown suggestion
    j = run_job("list", "/api/jobs/list")
    check("listing: message points to the warning", "fehlenden Rechten" in (j.get("message") or ""), j.get("message"))
    r = issues()
    items = by_path(r)
    d, f = items.get(DIR), items.get(FILES)
    check("listing: root folder reported", d is not None, str(list(items))[:300])
    check("listing: root folder reported as wrong owner (KoalaSift reads it, Nextcloud cannot)",
          d and not d["skipped"] and d["kind"] == "dir", str(d))
    check("listing: reason names owner, mode and Nextcloud",
          d and "gehört root (0:0)" in d["reason"] and "Rechte 700" in d["reason"] and "Nextcloud" in d["reason"],
          d and d["reason"])
    check("listing: number of images in the folder", d and d["n"] == 2, d and d["n"])
    host = subprocess.run(["docker", "exec", E.APP, "printenv", "KS_LIBRARY_HOST_PATH"],
                          capture_output=True, text=True).stdout.strip().rstrip("/")
    want = f'sudo chown -R 33:0 "{host}/{DIR}"'
    check("listing: chown command with the host path and the Nextcloud owner", d and d["command"] == want,
          d and d["command"])
    check("listing: occ command to let Nextcloud read the folder again",
          d and d["occ"] and f'--path="{DIR}"' in d["occ"], d and d["occ"])
    check("listing: root-owned images in a normal folder reported per folder",
          f and f["kind"] == "files" and f["n"] == 2 and "Bilder gehören root" in f["reason"], str(f))
    check("listing: nothing reported below a reported folder",
          not any(p.startswith(DIR + "/") for p in items))
    check("listing: all commands in one script", want in r["script"] and r["script"].count("chown") >= 2)
    check("listing: the folder is still in the tree (KoalaSift can read it)",
          any(t["path"] == DIR for t in req("GET", f"/api/tree?path={q(E.U)}")["items"]))
    check("source filter: warning belongs to the source", DIR in by_path(issues(E.U)))
    check("source filter: other source shows nothing", issues(":nichts")["total"] == 0)
    ov = req("GET", "/api/access")
    check("overview count available", ov["total"] >= 2)

    # ---- without the extra rights KoalaSift cannot enter the folder: reported as skipped
    code = (
        "import json,os,collections\n"
        "from koalasift import access, worker, sources, i18n\n"
        "caps=[l for l in open('/proc/self/status') if l.startswith('CapEff')][0].split()[1]\n"
        "lib=[l for l in sources.libraries() if l.prefix==%r][0]\n"
        "c=access.Collector('list'); st={}; ch=collections.defaultdict(list)\n"
        "worker._list_lib(lib,c,st,ch)\n"
        "rows={k:{**v,'reason':i18n.render(v.get('reason') or '','de')} for k,v in c.rows.items()}\n"
        "print(json.dumps({'caps':caps,'rows':rows,'listed':%r in st}))\n" % (E.U, DIR))
    p = subprocess.run(["docker", "exec", "--user", "33", WORKER, "python", "-c", code],
                       capture_output=True, text=True)
    try:
        out = json.loads(p.stdout.strip().splitlines()[-1])
    except Exception:
        out = {"caps": "?", "rows": {}, "listed": None, "err": (p.stderr or p.stdout)[-500:]}
    row = out["rows"].get(DIR) or {}
    check("without extra rights: walker runs without capabilities", out.get("caps") == "0000000000000000", str(out)[:300])
    check("without extra rights: unreadable folder reported as skipped, not left out silently",
          row.get("skipped") == 1 and "nicht lesbar" in row.get("reason", "") and "keine Berechtigung" in row.get("reason", ""),
          str(row))
    check("without extra rights: reason still names owner and mode", "gehört root (0:0), Rechte 700" in row.get("reason", ""))

    # ---- scan of the folders: warning from the scan, too
    req("POST", "/api/folders/rule", {"path": DIR, "mode": "include"})
    req("POST", "/api/folders/rule", {"path": FILES, "mode": "include"})
    j = run_job("scan", "/api/scan/start")
    check("scan: message points to the warning", "fehlenden Rechten" in (j.get("message") or ""), j.get("message"))
    origins = {(i["path"], i["origin"]) for i in issues()["items"]}
    check("scan: still one entry per folder", sum(1 for p, _ in origins if p == DIR) == 1, str(origins))

    if "--keep" in sys.argv:
        finish()
        return

    # ---- after the suggested chown the warning disappears
    root(f'chown -R 33:0 "/library/{DIR}" "/library/{FILES}"')
    run_job("list", "/api/jobs/list")
    run_job("scan", "/api/scan/start")
    items = by_path(issues())
    check("after chown: warning gone", DIR not in items and FILES not in items, str(list(items))[:200])
    cleanup()
    run_job("list", "/api/jobs/list")
    finish()


def finish():
    failed = [r for r in E.results if not r[1]]
    print(f"\n{len(E.results) - len(failed)}/{len(E.results)} checks passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
