# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Browser test for the language switch (EN/DE).

Switches to English on the login page, visits the main pages and checks that no
untranslated key (like "nav.overview") and no German text is visible. Folder and file
names of the library are data, not interface text: they are taken from the API and removed
from the page text before the check. Then switches to German in the settings and back.
At the end the user's saved language is reset to automatic (other tests expect German).
"""
import os
import re
import sys

from playwright.sync_api import sync_playwright
from settle import settle  # noqa: E402

import ui_test as U

check = U.check
PAGES = ["overview", "folders", "broken", "dupes", "people", "suggestions", "review", "basket",
         "cleanup", "kept", "reviewed", "log", "settings", "events", "albums", "structure", "library", "inbox", "stats", "dates", "swipe",
         "search?q=strand", "suggestions?cat=sensitive", "map", "diagnose", "help"]
# words that only occur in German interface text (checked as whole words, case-sensitive)
GERMAN = ["Übersicht", "Ordner", "Bilder", "Einstellungen", "Dubletten", "Sammelkorb", "Behalten",
          "Gesichtet", "Durchklicken", "Aufräumen", "Probelauf", "Quelle", "Quellen", "Rückgängig",
          "Zurück", "Weiter", "Abbrechen", "Schließen", "nicht", "keine", "wird", "werden", "und",
          "oder", "mit", "für", "alle", "noch", "Vorschläge", "Personen", "Protokoll", "Demnächst",
          "Kaputte", "gesichtet", "aussortiert", "Einlesen", "Prüfen", "löschen"]


def api(page, path):
    return page.evaluate("""async (p) => { const r = await fetch(p, {headers: {'X-KoalaSift': '1'}});
                            return r.ok ? r.json() : null }""", path)


def data_tokens(page):
    """Names that come from the library (folders, files, sources, people) - not interface text."""
    names = set()
    me = api(page, "/api/me") or {}
    for lib in me.get("libraries", []):
        names.add(lib["name"])
    names.add(me.get("cleanup_dirname") or "")
    stack, seen = [""], 0
    while stack and seen < 400:
        p = stack.pop()
        r = api(page, "/api/tree" + (f"?path={p}" if p else "")) or {}
        for it in r.get("items", []):
            seen += 1
            names.update(x for x in (it.get("name"), it.get("source")) if x)
            for part in (it.get("path") or "").split("/"):
                names.add(part)
            if it.get("n_subdirs") and it["path"].count("/") < 5:
                stack.append(it["path"])
    for f in (api(page, "/api/files?folder=&recursive=true&limit=5000") or {}).get("items", []):
        names.update(x for x in (f.get("name"), f.get("folder")) if x)
        names.update((f.get("path") or "").split("/"))
    return sorted((n for n in names if n), key=len, reverse=True)


def visible_text(page):
    return page.evaluate("document.querySelector('[data-testid=\"content\"]')?.innerText || document.body.innerText")


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(viewport={"width": 1440, "height": 900}, locale="de-DE")
        page = ctx.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)[:200]))
        page.goto(U.URL + "/")
        page.evaluate("localStorage.clear()")
        page.reload()
        page.wait_for_selector('[data-testid="lang-switch"]')
        check("login page: language switch visible", page.locator('[data-testid="lang-en"]').is_visible())
        page.locator('[data-testid="lang-en"]').click()
        page.wait_for_load_state("load")
        page.wait_for_selector("input[autocomplete=username]")
        login_text = page.locator("form").inner_text()
        check("login page in English after switching", "Sign in" in login_text or "Log in" in login_text
              or "Password" in login_text, login_text[:200])
        check("login page: no German left", not re.search(r"Anmelden|Passwort|Benutzer", login_text), login_text[:200])
        check("html lang attribute follows the language", page.evaluate("document.documentElement.lang") == "en")
        # AGPL section 13: every page links to the source code of the running version
        health = page.evaluate("async () => (await fetch('/api/health')).json()")
        src = health.get("source_url", "")
        check("health: license is AGPL-3.0-or-later", health.get("license") == "AGPL-3.0-or-later", str(health.get("license")))
        check("health: source_url points to the release source", src.startswith("https://") and
              (src.endswith("/tree/v" + health.get("version", "?")) or "KS_SOURCE_URL" in os.environ), src)
        link = page.locator('[data-testid="source-link"]').first
        check("EN login page: 'Source code' link", link.is_visible() and link.inner_text().strip() == "Source code"
              and link.get_attribute("href") == src, f"{link.inner_text()!r} {link.get_attribute('href')}")
        page.fill("input[autocomplete=username]", U.USER)
        page.fill("input[type=password]", U.PASS)
        page.click("button.btn.primary")
        page.wait_for_selector('[data-testid="nav"]')
        settle(page, 800)
        me = api(page, "/api/me")
        check("choice from the login page is saved for the user", me and me.get("language") == "en", str(me and me.get("language")))
        side = page.locator('aside [data-testid="source-link"]').first
        check("EN sidebar: 'Source code' link", side.count() > 0 and side.inner_text().strip() == "Source code"
              and side.get_attribute("href") == src and side.get_attribute("target") == "_blank",
              side.inner_text() if side.count() else "missing")
        page.goto(U.URL + "/#/settings")
        page.wait_for_selector('[data-testid="about"]')
        about = page.locator('[data-testid="about"]')
        atext = about.inner_text()
        check("EN settings: 'About KoalaSift' with source link and license", "Source code" in atext and "AGPL" in atext
              and about.locator('[data-testid="source-link"]').get_attribute("href") == src, atext[:300])
        nl = about.locator('[data-testid="notices-link"]').get_attribute("href") or ""
        check("EN settings: third-party notices link", nl.endswith("/THIRD_PARTY_NOTICES.md"), nl)

        # keys of the interface dictionary: a visible "prefix.name" with a known prefix = untranslated
        prefixes = {"nav", "preserve", "common", "dash", "flow", "folders", "broken", "dupes", "bins", "kept", "reviewed",
                     "review", "cleanup", "settings", "sources", "access", "wizard", "term", "lang", "log",
                     "people", "suggest", "scan", "reset", "thumbs", "models", "account", "why", "time", "film",
                     "soon", "roles", "info", "grid", "keys", "dry", "occ", "done", "setup", "login", "api",
                     "main", "actions", "worker", "paths", "integrity", "imaging", "access", "cleanup_view",
                     "review_state", "suggest", "auth", "faces", "classify", "catalog", "bins", "occ", "sources", "videos", "video",
                     "events", "albums", "structure", "organize", "geo",
                     "library", "workmode", "export", "media", "naming", "sidebar", "organize",
                     "inbox", "stats", "updates", "autoscan", "backup", "dates", "sugg", "exportopts", "swipe", "webdav",
                     "search", "sensitive", "mqtt", "map", "diag", "privacy", "tour", "help", "selfbackup", "reconcile", "orphans"}
        key_rx = re.compile(r"\b(" + "|".join(sorted(prefixes)) + r")\.[a-z][a-z0-9_]*(\.[a-z0-9_]+)*\b")
        tokens = data_tokens(page)
        german_rx = re.compile(r"(?<![\wÄÖÜäöüß])(" + "|".join(map(re.escape, GERMAN)) + r")(?![\wÄÖÜäöüß])")
        # an album page too (sorting, grouping, suggestions); an album is created for the visit if none exists
        albums = (api(page, "/api/albums") or {}).get("items", [])
        tmp_album = None
        if not albums:
            tmp_album = page.evaluate("""async () => (await (await fetch('/api/albums', {method: 'POST',
                headers: {'X-KoalaSift': '1', 'Content-Type': 'application/json'}, body: JSON.stringify({name: 'lang test'})})).json()).id""")
            tokens.append("lang test")
        extra = [f"albums?id={albums[0]['id'] if albums else tmp_album}", "suggestions?cat=unsure"]
        some = (api(page, "/api/review?unreviewed=0&limit=5") or {}).get("items", [])
        if some:
            extra.append(f"similar?ids={some[0]['id']}")
        for a in albums:
            tokens.append(a["name"])
        # host names and file names shown as data (privacy list, backup hint), not interface keys
        tokens += ["compose.split.backup.yaml", "compose.backup.yaml", "api.github.com", "tile.openstreetmap.org",
                   "huggingface.co", "github.com", "download.geonames.org"]
        tokens.sort(key=len, reverse=True)
        for name in PAGES + extra:
            page.goto(U.URL + f"/#/{name}")
            settle(page, 1500)
            text = visible_text(page)
            for tok in tokens:
                if len(tok) >= 2:
                    text = text.replace(tok, " ")
            keys = sorted({m.group(0) for m in key_rx.finditer(text)})
            german = sorted({m.group(0) for m in german_rx.finditer(text)})
            umlauts = re.findall(r"\S*[äöüßÄÖÜ]\S*", text)
            check(f"EN {name}: no untranslated keys", not keys, str(keys[:8]))
            check(f"EN {name}: no German text", not german and not umlauts, str((german[:8], umlauts[:5])))
            if name in ("overview", "folders", "settings"):
                U.shot(page, f"30-en-{name}")
            if name in ("dupes", "review", "basket", "broken", "suggestions", "cleanup", "library"):
                mf = page.locator('[data-testid="media-filter"]')
                check(f"EN {name}: media filter 'All / Photos / Videos' in the header", mf.count() == 1
                      and all(w in mf.inner_text() for w in ("All", "Photos", "Videos")), mf.inner_text() if mf.count() else "missing")

        # the scan dialog (0.17): analyses of the run, time and memory
        page.goto(U.URL + "/#/folders")
        page.wait_for_selector('[data-testid="scan-start"]')
        settle(page, 800)
        if page.is_enabled('[data-testid="scan-start"]'):
            page.click('[data-testid="scan-start"]')
            page.wait_for_selector('[data-testid="scan-dialog-sum"]')
            settle(page, 600)
            text = page.inner_text('[data-testid="scan-dialog"]')
            for tok in tokens:
                if len(tok) >= 2:
                    text = text.replace(tok, " ")
            keys = sorted({m.group(0) for m in key_rx.finditer(text)})
            german = sorted({m.group(0) for m in german_rx.finditer(text)})
            umlauts = re.findall(r"\S*[äöüßÄÖÜ]\S*", text)
            check("EN scan dialog: no untranslated keys", not keys, str(keys[:8]))
            check("EN scan dialog: no German text", not german and not umlauts, str((german[:8], umlauts[:5])))
            page.locator('[data-testid="scan-dialog"] button.btn:not(.primary)').first.click()
        if tmp_album:
            page.evaluate("async (i) => fetch('/api/albums/' + i, {method: 'DELETE', headers: {'X-KoalaSift': '1'}})", tmp_album)
        page.goto(U.URL + "/#/settings")
        page.wait_for_selector('[data-testid="settings-language"]')
        page.locator('[data-testid="settings-language"] [data-testid="lang-de"]').click()
        page.wait_for_load_state("load")
        page.wait_for_selector('[data-testid="nav"]')
        settle(page, 800)
        nav = page.locator('[data-testid="nav"]').inner_text()
        check("settings: switch to German", "Übersicht" in nav and "Einstellungen" in nav, nav[:200])
        me = api(page, "/api/me")
        check("German saved for the user", me and me.get("language") == "de")
        side = page.locator('aside [data-testid="source-link"]').first
        check("DE sidebar: 'Quellcode' link", side.count() > 0 and side.inner_text().strip() == "Quellcode"
              and side.get_attribute("href") == src, side.inner_text() if side.count() else "missing")
        page.goto(U.URL + "/#/settings")
        page.wait_for_selector('[data-testid="about"]')
        atext = page.locator('[data-testid="about"]').inner_text()
        check("DE settings: 'Über KoalaSift' with Quellcode link", "Quellcode" in atext and "AGPL" in atext, atext[:300])
        r = page.evaluate("""async () => (await fetch('/api/broken?kind=with', {headers: {'X-KoalaSift': '1', 'Accept-Language': 'de'}})).status""")
        check("server answers in the user's language", r == 200)
        check("no uncaught JavaScript errors", not errors, str(errors[:3]))
        # back to automatic for the other tests
        page.evaluate("""async () => fetch('/api/prefs', {method: 'PUT', headers: {'X-KoalaSift': '1',
                         'Content-Type': 'application/json'}, body: JSON.stringify({language: ''})})""")
        browser.close()
    failed = U.results.count(False)
    print(f"\n{len(U.results) - failed}/{len(U.results)} passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
