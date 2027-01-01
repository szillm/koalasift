#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Content search and sensitive pictures on the TEST instance (synthetic data only). Run after
e2e_v34 (CLIP model present, library classified).

Three synthetic pictures are drawn into a new folder: an invoice with a valid sample IBAN, an
identity-card-like card with a machine readable zone, and a login screen with a verification
code. The scan queues the embeddings by itself (no button); the worker then checks the CLIP
candidates with Tesseract. Checked:
  search: German and English words give the same best hit, filters (videos, year, kept),
          fewer than two letters give nothing, missing embeddings are reported;
  sensitive: the invoice is "certain" (checked IBAN); recognised text is neither in the API, the
          database nor the logs (only categories and numbers); the protected folder is needed;
          dry run plans and changes nothing; a real run moves (journal) and marks; the album
          export preview leaves the marked picture out and says so; undo puts it back;
          "ist nicht sensibel" takes a picture out of the suggestions.
Everything is removed again at the end; dry run is switched back on.

  KS_URL=http://<ip>:8766 KS_PASS=<pw> python3 tests/e2e_search_sensitive.py
"""
import json
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(__file__))
import e2e_test as E  # noqa: E402

check, req = E.check, E.req
DIR = PROT = PROTABS = ""        # set by set_folders(): below a folder that is selected for scanning
DX = "ks15export"
SECRET_WORDS = ["MUSTERMANN", "DE89", "3704", "ERIKA", "482913", "Beispielstr"]

DRAW = r'''
import sys
from PIL import Image, ImageDraw, ImageFont
out = sys.argv[1]
def font(n):
    return ImageFont.load_default(size=n)
im = Image.new("RGB", (1240, 1754), "white"); d = ImageDraw.Draw(im)
y = 120
for line, n in [("Musterfirma GmbH - Beispielstr. 1 - 12345 Musterstadt", 30), ("RECHNUNG", 80), ("", 30),
                ("Rechnungsnummer: 2026-4711", 42), ("Kundennummer: 100234", 42), ("Sehr geehrte Frau Mustermann,", 42),
                ("wir berechnen Ihnen folgende Leistungen:", 42), ("Wartung Heizung        129,00 EUR", 42),
                ("MwSt 19 %               24,51 EUR", 42), ("Betrag gesamt          153,51 EUR", 48), ("", 30),
                ("Bitte ueberweisen Sie den Betrag auf:", 42), ("IBAN DE89 3704 0044 0532 0130 00", 48), ("BIC COBADEFFXXX", 42)]:
    d.text((110, y), line, fill="black", font=font(n)); y += int(n * 1.7)
im.save(out + "/Rechnung_2026.jpg", quality=92)
im = Image.new("RGB", (1500, 950), (214, 230, 240)); d = ImageDraw.Draw(im)
d.rectangle((60, 200, 460, 700), fill=(160, 170, 180))
d.text((60, 50), "BUNDESREPUBLIK DEUTSCHLAND  PERSONALAUSWEIS", fill="black", font=font(48))
d.text((60, 120), "IDENTITY CARD", fill="black", font=font(40))
for i, (k, v) in enumerate([("Name", "MUSTERMANN"), ("Vorname", "ERIKA"), ("Geburtsdatum", "12.08.1964"),
                            ("Staatsangehoerigkeit", "DEUTSCH"), ("Gueltig bis", "28.02.2031")]):
    d.text((520, 220 + i * 90), k, fill=(60, 60, 60), font=font(30)); d.text((520, 255 + i * 90), v, fill="black", font=font(44))
d.text((60, 760), "IDD<<T220001293<<<<<<<<<<<<<<<", fill="black", font=font(46))
d.text((60, 830), "6408125<3102282D<<<<<<<<<<<<<4", fill="black", font=font(46))
im.save(out + "/Ausweis_Foto.jpg", quality=92)
im = Image.new("RGB", (1080, 1920), (245, 245, 250)); d = ImageDraw.Draw(im)
d.rectangle((0, 0, 1080, 160), fill=(30, 60, 120)); d.text((60, 50), "Mein Konto - Anmelden", fill="white", font=font(56))
d.text((80, 400), "Ihr Bestaetigungscode:", fill="black", font=font(60))
d.text((80, 520), "482913", fill="black", font=font(140))
d.text((80, 800), "Passwort", fill="black", font=font(56)); d.rectangle((80, 880, 1000, 990), outline="black", width=4)
d.text((100, 905), "************", fill="black", font=font(56))
d.text((80, 1100), "Zwei-Faktor-Authentifizierung (2FA) aktiv", fill="black", font=font(44))
im.save(out + "/Screenshot_20260301-101500.png")
'''


def root(cmd):
    p = subprocess.run(["docker", "exec", "--user", "0", E.APP, "sh", "-c", cmd], capture_output=True, text=True)
    return p.stdout.strip()


def wait_idle(timeout=1800):
    """Wait until neither a job is queued nor running (the scan queues the embeddings itself)."""
    t0, last = time.time(), None
    while time.time() - t0 < timeout:
        j = req("GET", "/api/jobs/current")["job"]
        if j and j["status"] in ("queued", "running", "paused"):
            last = j
        elif j and (last is None or j["id"] != last["id"] or j["status"] != last["status"]):
            last = j
            time.sleep(4)                          # a follow-up job may be queued right now
            j2 = req("GET", "/api/jobs/current")["job"]
            if j2 and j2["id"] == j["id"]:
                return j
        else:
            return j
        time.sleep(2)
    raise AssertionError("timeout waiting for the worker")


def scan():
    req("POST", "/api/scan/start", {})
    j = E.wait_job()
    return j


def set_folders():
    """New folders directly below the source root would not be selected; use one that is."""
    global DIR, PROT, PROTABS
    f = next(f for f in req("GET", "/api/review?unreviewed=0&limit=100000")["items"]
             if f["path"].startswith(E.U + "/Fotos/") and "KS15" not in f["path"])
    base = f["folder"]
    DIR = f"{base}/KS15-Sensibel"
    PROTABS = f"{base}/KS15-Geschuetzt"
    PROT = PROTABS[len(E.U) + 1:]


def cleanup():
    req("PUT", "/api/prefs", {"dry_run": True})
    for a in req("GET", "/api/albums")["items"]:
        if a["name"].startswith("KS15 "):
            req("DELETE", f"/api/albums/{a['id']}")
    root(f"rm -rf '/library/{DIR}' '/library/{PROTABS}' /media/{DX}")


def main():
    code, _, _ = E.raw_post("/api/login", {"username": E.USER, "password": E.PASS}, use_jar=True)
    check("login", code == 200)
    set_folders()
    cleanup()
    old_export = req("GET", "/api/album-export")["config"]
    try:
        run()
    finally:
        cleanup()
        req("PUT", "/api/sensitive/settings", {"folder": "", "export": False})
        req("PUT", "/api/album-export", old_export if old_export.get("path") else {"prefix": bool(old_export.get("prefix"))})
        scan()
        wait_idle()
        left = [f for f in req("GET", "/api/review?unreviewed=0&limit=100000")["items"] if "KS15-" in f["path"]]
        check("test pictures removed again", not left, str([f["path"] for f in left][:3]))
    failed = [r for r in E.results if not r[1]]
    print(f"\n{len(E.results) - len(failed)}/{len(E.results)} checks passed")
    sys.exit(1 if failed else 0)


def run():
    st = req("GET", "/api/search/status")
    check("search status: model present, embeddings there", st["models"] and st["with_embedding"] > 50, str(st))
    r = req("GET", "/api/search?q=x")
    check("search: one letter gives nothing", r["total"] == 0 and r["items"] == [])
    req("GET", "/api/search?q=hund&media=bogus", expect=400)
    check("search: bad media filter refused", True)

    # ---- synthetic sensitive pictures
    root(f"mkdir -p '/library/{DIR}' && chown 33:0 '/library/{DIR}'")
    p = subprocess.run(["docker", "exec", "--user", "33", E.APP, "python", "-c", DRAW, f"/library/{DIR}"], capture_output=True, text=True)
    check("synthetic documents drawn", p.returncode == 0, p.stderr[-300:])
    t0 = time.time()
    j = scan()
    check("scan done", j["status"] == "done", str(j.get("message")))
    j = wait_idle()
    st = req("GET", "/api/search/status")
    check("after the scan the embeddings were computed by themselves", st["missing"] == 0 and j and j["kind"] == "classify"
          and j["status"] == "done", f"{st} {j and (j['kind'], j['status'], j.get('message'))}")
    print(f"  scan + embeddings + text check: {time.time() - t0:.0f} s")
    files = {f["name"]: f for f in req("GET", "/api/review?unreviewed=0&limit=100000")["items"] if f["path"].startswith(DIR + "/")}
    check("three test pictures indexed", len(files) == 3, str(list(files)))
    inv, idc, scr = files.get("Rechnung_2026.jpg"), files.get("Ausweis_Foto.jpg"), files.get("Screenshot_20260301-101500.png")

    # ---- search
    de = req("GET", "/api/search?q=Rechnung")
    en = req("GET", "/api/search?q=invoice")
    check("search: German word translated for the model", de["prompt"] == "a photo of invoice", de["prompt"])
    top_de = [i["name"] for i in de["items"][:3]]
    top_en = [i["name"] for i in en["items"][:3]]
    names = [i["name"] for i in de["items"]]
    rank = names.index("Rechnung_2026.jpg") + 1 if "Rechnung_2026.jpg" in names else None
    print(f"  rank of the invoice for 'Rechnung': {rank} of {de['total']} hits")
    check("search 'Rechnung': the invoice is found (above the similarity threshold)", rank is not None, str(names[:10]))
    check("search: German and English give the same best hit", de["items"][:1] and en["items"][:1]
          and de["items"][0]["id"] == en["items"][0]["id"], f"{top_de} / {top_en}")
    check("search: sorted by similarity", all(a["score"] >= b["score"] for a, b in zip(de["items"], de["items"][1:])))
    check("search: media counts and years", set(de["media_counts"]) >= {"all", "image", "video"} and isinstance(de["years"], list))
    sv = req("GET", "/api/search?q=Landschaft&media=video")
    check("search: video filter only videos", all(i["media"] == "video" for i in sv["items"]), str([i["media"] for i in sv["items"]][:5]))
    sl = req("GET", "/api/search?q=Landschaft")
    if sl["years"]:
        y = sl["years"][-1]
        sy = req(f"GET", f"/api/search?q=Landschaft&year={y}")
        check("search: year filter", sy["items"] and all((i["taken_at"] or "").startswith(y) for i in sy["items"]), y)
    sk = req("GET", "/api/search?q=Rechnung&kept=1")
    check("search: 'nur übernommene' leaves out pictures not taken over", all(i["id"] != inv["id"] for i in sk["items"]) if inv else False)
    q1 = time.time()
    req("GET", "/api/search?q=Rechnung")
    check("search: repeated query is fast (text vector cached)", time.time() - q1 < 3, f"{time.time() - q1:.1f}s")

    # ---- sensitive suggestions
    s = req("GET", "/api/sensitive")
    byid = {i["id"]: i for i in s["items"]}
    check("sensitive: OCR available, nothing pending", s["ocr"] and s["ocr_pending"] == 0, str({k: s[k] for k in ("ocr", "ocr_pending", "models")}))
    check("sensitive: invoice is 'certain', category document", inv and byid.get(inv["id"], {}).get("level") == "certain"
          and byid[inv["id"]]["category"] == "document", str(byid.get(inv and inv["id"])))
    check("sensitive: identity card suggested", idc and idc["id"] in byid, str(byid.get(idc and idc["id"])))
    check("sensitive: login screen with code suggested", scr and scr["id"] in byid, str(byid.get(scr and scr["id"])))
    print("  categories:", {i["name"]: (i["category"], i["level"], i["score"]) for i in s["items"] if i["path"].startswith(DIR)})
    check("sensitive: counts per level and category", s["counts"]["certain"] >= 1 and s["counts"]["document"] >= 1, str(s["counts"]))
    cert = req("GET", "/api/sensitive?level=certain")
    check("sensitive: level filter", all(i["level"] == "certain" for i in cert["items"]))
    req("GET", "/api/sensitive?level=bogus", expect=400)
    blob = json.dumps(s)
    check("sensitive: no recognised text in the answer", not any(w in blob for w in SECRET_WORDS if w not in ("Beispielstr",)),
          str([w for w in SECRET_WORDS if w in blob]))
    dump = subprocess.run(["docker", "exec", E.APP, "python", "-c",
                           "import sqlite3,json;from koalasift.config import settings;c=sqlite3.connect(str(settings.index_dir / 'index.db'));"
                           "print(json.dumps(c.execute('SELECT hits, error FROM sensitive_scan').fetchall()))"], capture_output=True, text=True).stdout
    # only the stored values: the sha column is hex and can contain e.g. "de89" by chance
    check("sensitive: database keeps only numbers per category", dump.strip().startswith("[")
          and not any(w.lower() in dump.lower() for w in SECRET_WORDS), dump[:200])
    logs = subprocess.run(["docker", "logs", E.WORKER], capture_output=True, text=True)
    logtxt = logs.stdout + logs.stderr
    check("sensitive: recognised text never in the logs", not any(w in logtxt for w in SECRET_WORDS), str([w for w in SECRET_WORDS if w in logtxt]))

    # ---- protect: folder needed, dry run, real run, export, undo
    ids = [x["id"] for x in (inv, idc) if x]
    out = req("POST", "/api/sensitive/protect", {"ids": ids}, expect=400)
    check("protect: without a protected folder refused", "Ordner" in str(out) or "folder" in str(out), str(out)[:200])
    req("PUT", "/api/sensitive/settings", {"folder": "../etc"}, expect=400)
    check("protect: folder outside refused", True)
    req("PUT", "/api/sensitive/settings", {"folder": PROT})
    req("PUT", "/api/prefs", {"dry_run": True})
    r = req("POST", "/api/sensitive/protect", {"ids": ids})
    check("protect dry run: plan into the protected folder", r["dry_run"] and len(r["plan"]) == 2
          and all(m["dst"].startswith(f"{PROTABS}/") for m in r["plan"]), str(r)[:300])
    check("protect dry run: nothing moved, nothing marked", root(f"ls '/library/{DIR}' | wc -l") == "3"
          and not req("GET", "/api/sensitive")["marked"])
    req("PUT", "/api/prefs", {"dry_run": False, "first_write_ack": True})
    r = req("POST", "/api/sensitive/protect", {"ids": ids})
    req("PUT", "/api/prefs", {"dry_run": True})
    check("protect: both moved with journal entry", not r["dry_run"] and r["moved"] == 2 and r["batch_id"], str(r)[:300])
    check("protect: files now in the protected folder", root(f"ls '/library/{PROTABS}' | sort | tr '\\n' ' '").strip()
          == "Ausweis_Foto.jpg Rechnung_2026.jpg", root(f"ls '/library/{PROTABS}'"))
    s2 = req("GET", "/api/sensitive")
    check("protect: marked and out of the open suggestions", len(s2["marked"]) == 2 and not any(i["id"] in ids for i in s2["items"]),
          f"{len(s2['marked'])}")

    # album export preview leaves marked pictures out
    root(f"mkdir -p /media/{DX} && chown 33:0 /media/{DX}")
    req("PUT", "/api/album-export", {"path": f"/media/{DX}", "sub": "", "prefix": False})
    allf = {f["name"]: f for f in req("GET", "/api/review?unreviewed=0&limit=100000")["items"] if PROT in f["path"] or DIR in f["path"]}
    other = next(f for f in req("GET", "/api/review?unreviewed=0&limit=300")["items"] if f.get("integrity") == "ok" and "KS15" not in f["path"])
    a = req("POST", "/api/albums", {"name": "KS15 Export", "ids": [allf["Rechnung_2026.jpg"]["id"], other["id"]]})
    p = req("POST", "/api/album-export/preview", {"albums": [a["id"]]})
    check("export preview: marked picture left out and counted", p["counts"].get("sensitive") == 1 and p["counts"]["new"] == 1,
          str(p["counts"]))
    req("PUT", "/api/sensitive/settings", {"export": True})
    p = req("POST", "/api/album-export/preview", {"albums": [a["id"]]})
    check("export preview: with the setting 'exportieren erlauben' it is included", p["counts"]["new"] == 2 and not p["counts"].get("sensitive"),
          str(p["counts"]))
    req("PUT", "/api/sensitive/settings", {"export": False})

    u = req("POST", f"/api/batches/{r['batch_id']}/undo")
    check("undo: pictures back in their folder", root(f"ls '/library/{DIR}' | wc -l") == "3", str(u)[:200])
    req("POST", "/api/sensitive/mark", {"ids": [allf["Rechnung_2026.jpg"]["id"]], "state": None})
    # "is not sensitive"
    if scr:
        req("POST", "/api/sensitive/mark", {"ids": [scr["id"]], "state": "not"})
        s3 = req("GET", "/api/sensitive")
        check("'ist nicht sensibel': out of the suggestions", not any(i["id"] == scr["id"] for i in s3["items"]))
    req("POST", "/api/sensitive/mark", {"ids": [1], "state": "bogus"}, expect=400)
    check("mark: bad state refused", True)
    req("POST", "/api/sensitive/mark", {"ids": ids + ([scr["id"]] if scr else []), "state": None})


if __name__ == "__main__":
    main()
