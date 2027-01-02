# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""0.17 in the browser: what is analysed.
  settings "Analyse": 13 rows, base cannot be switched off, privacy note at OCR and sensitive,
    switching off asks keep/delete (keep is the default), switching on offers the catch-up,
    dependencies switch along;
  greyed out: sidebar entry (hint with "In den Einstellungen aktivieren"), direct address shows
    the panel, tabs of the suggestions and duplicates pages;
  scan dialog: every analysis with progress, time and memory, choices switch dependencies along;
  overview / statistics: one card per analysis; help: "Was wird analysiert?";
  phone (390x844): settings and scan dialog without sideways scrolling;
  no uncaught JavaScript errors. Every switch is restored at the end.
Run after e2e_017."""
import json
import sys
import urllib.request

from playwright.sync_api import sync_playwright
from settle import settle  # noqa: E402

import ui_test as U

check = U.check
HSCROLL = """() => { const c = document.querySelector('.content');
  return {doc: document.documentElement.scrollWidth - window.innerWidth, content: c ? c.scrollWidth - c.clientWidth : 0} }"""


def call(method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    rq = urllib.request.Request(U.URL + path, data=data, method=method,
                                headers={"X-KoalaSift": "1", "Content-Type": "application/json"})
    return json.loads(OP.open(rq, timeout=60).read())


def login_api():
    global OP
    import http.cookiejar
    OP = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    call("POST", "/api/login", {"username": U.USER, "password": U.PASS})


def parts():
    return {p["id"]: p for p in call("GET", "/api/analysis")["parts"]}


def login(page):
    page.goto(U.URL + "/")
    page.fill("input[autocomplete=username]", U.USER)
    page.fill("input[type=password]", U.PASS)
    page.click("button.btn.primary")
    page.wait_for_selector('[data-testid="content"]')
    settle(page, 1200)


def go(page, where, sel):
    page.goto(f"{U.URL}/#/{where}")
    page.wait_for_selector(sel)
    settle(page, 600)


def main():
    login_api()
    before = {k: v["on"] for k, v in parts().items()}
    errors = []
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch()
            ctx = browser.new_context(viewport={"width": 1366, "height": 900}, locale="de-DE")
            page = ctx.new_page()
            page.on("pageerror", lambda e: errors.append(f"desktop: {str(e)[:200]}"))
            login(page)
            desktop(page)
            ctx.close()
            ctx = browser.new_context(viewport={"width": 390, "height": 844}, locale="de-DE", is_mobile=True, has_touch=True,
                                      device_scale_factor=2)
            page = ctx.new_page()
            page.on("pageerror", lambda e: errors.append(f"phone: {str(e)[:200]}"))
            login(page)
            phone(page)
            ctx.close()
            browser.close()
    finally:
        for pid, on in before.items():
            if pid != "base" and parts()[pid]["on"] != on:
                call("PUT", "/api/analysis", {"id": pid, "on": on})
    check("no uncaught JavaScript errors", not errors, str(errors[:3]))
    failed = U.results.count(False)
    print(f"\n{len(U.results) - failed}/{len(U.results)} passed")
    sys.exit(1 if failed else 0)


def desktop(page):
    # ---- settings section
    go(page, "settings", '[data-testid="settings-analysis"]')
    page.wait_for_selector('[data-testid="analysis-row-video"]')
    check("settings: 13 analyses listed", page.locator('[data-testid^="analysis-row-"]').count() == 13)
    check("settings: base cannot be switched off", page.is_disabled('[data-testid="analysis-on-base"]')
          and page.is_checked('[data-testid="analysis-on-base"]'))
    check("settings: privacy note at OCR and sensitive content",
          page.locator('[data-testid="analysis-privacy-ocr"]').count() == 1 and page.locator('[data-testid="analysis-privacy-sensitive"]').count() == 1)
    check("settings: progress and last run shown", "von" in page.inner_text('[data-testid="analysis-progress-clip"]')
          and "Zuletzt" in page.inner_text('[data-testid="analysis-progress-clip"]'))
    page.locator('[data-testid="settings-analysis"]').scroll_into_view_if_needed()
    U.shot(page, "g17-settings-analysis")

    # switching faces off (asks keep/delete only when there are results: the quick chain has none)
    had = parts()["faces"]["progress"]["done"]
    page.click('[data-testid="analysis-on-faces"]')
    if had:
        page.wait_for_selector('[data-testid="analysis-off-keep"]')
        page.click('[data-testid="analysis-off-ok"]')
    settle(page, 800)
    p = parts()
    check("switch off: faces off, results kept", not p["faces"]["on"] and p["faces"]["progress"]["done"] == had, p["faces"]["progress"])

    # greyed out: sidebar entry with hint, direct address with panel
    nav = page.locator('[data-testid="nav-people"]')
    check("sidebar: people greyed out", nav.get_attribute("data-off") == "1" and nav.get_attribute("aria-disabled") == "true")
    nav.click(force=True)       # aria-disabled: no navigation, only the hint
    page.wait_for_selector('[data-testid="analysis-off-pop"]')
    check("sidebar: hint names the analysis", "Gesichter und Personen" in page.inner_text('[data-testid="analysis-off-pop"]')
          and "ausgeschaltet" in page.inner_text('[data-testid="analysis-off-pop"]'))
    check("sidebar: no navigation on click", "#/settings" in page.url)
    U.shot(page, "g17-nav-off")
    go(page, "people", '[data-testid="analysis-off"]')
    check("direct address: panel instead of the page", page.locator('[data-testid="analysis-off"]').count() == 1)
    U.shot(page, "g17-page-off")
    page.click('[data-testid="analysis-off-enable"]')
    page.wait_for_selector('[data-testid="analysis-row-faces"]')
    settle(page, 600)
    check("'In den Einstellungen aktivieren' opens the settings at the analysis",
          "analysis=faces" in page.url and "focus" in (page.get_attribute('[data-testid="analysis-row-faces"]', "class") or ""))
    # switching on offers the catch-up (answered "later": nothing starts)
    page.click('[data-testid="analysis-on-faces"]')
    pr = parts()["faces"]["progress"]
    if pr["done"] < pr["total"]:
        page.wait_for_selector(".modal")
        settle(page, 300)
        txt = page.inner_text(".modal")
        check("switch on: offers the catch-up for existing pictures", "nachholen" in txt.lower(), txt[:120])
        U.shot(page, "g17-catchup")
        page.locator(".modal button.btn:not(.primary)").first.click()
    else:
        check("switch on: nothing to catch up, no question", page.locator(".modal").count() == 0)
    settle(page, 600)
    check("switch on: faces on again", parts()["faces"]["on"] is True)

    # dependencies in the interface
    page.click('[data-testid="analysis-on-clip"]')
    page.wait_for_selector('[data-testid="analysis-off-keep"]')
    check("switch off: asks keep/delete, keep preselected", page.is_checked('[data-testid="analysis-off-keep"]')
          and not page.is_checked('[data-testid="analysis-off-delete"]'))
    U.shot(page, "g17-switch-off")
    page.click('[data-testid="analysis-off-ok"]')
    settle(page, 800)
    check("switch off (keep): CLIP vectors kept", parts()["clip"]["progress"]["done"] > 0)
    check("dependencies: junk and sensitive switched off along",
          not page.is_checked('[data-testid="analysis-on-junk"]') and not page.is_checked('[data-testid="analysis-on-sensitive"]'))
    page.click('[data-testid="analysis-on-sensitive"]')
    settle(page, 800)
    if page.locator(".modal").count():
        page.locator(".modal button.btn:not(.primary)").first.click()
        settle(page, 400)
    check("dependencies: sensitive brings OCR and CLIP", page.is_checked('[data-testid="analysis-on-ocr"]')
          and page.is_checked('[data-testid="analysis-on-clip"]'))

    # suggestion tabs: junk off -> its tabs greyed, sensitive tab still usable
    check("junk still off", parts()["junk"]["on"] is False)
    go(page, "suggestions", '[data-testid="sugg-tabs"]')
    meme = page.locator('[data-testid="sugg-tab-meme"]')
    check("suggestions: junk tabs greyed out", meme.get_attribute("data-off") == "1"
          and page.locator('[data-testid="sugg-tab-screenshot"]').get_attribute("data-off") == "1")
    check("suggestions: other tabs usable", page.locator('[data-testid="sugg-tab-failed"]').get_attribute("data-off") is None
          and page.locator('[data-testid="sugg-tab-sensitive"]').get_attribute("data-off") is None)
    meme.click(force=True)
    page.wait_for_selector('[data-testid="analysis-off-pop"]')
    check("suggestions: greyed tab shows the hint with the button",
          page.locator('[data-testid="analysis-off-pop"] [data-testid="analysis-off-enable"]').count() == 1)
    U.shot(page, "g17-sugg-off")
    call("PUT", "/api/analysis", {"id": "junk", "on": True})
    # duplicates: similar off -> tab greyed, exact still works
    call("PUT", "/api/analysis", {"id": "similar", "on": False})
    go(page, "dupes", '[data-testid="dupes-tab-similar"]')
    page.reload()                      # switched through the API: the page reads the switches at load
    page.wait_for_selector('[data-testid="dupes-tab-similar"]')
    settle(page, 600)
    check("duplicates: similar tab greyed, exact usable", page.get_attribute('[data-testid="dupes-tab-similar"]', "data-off") == "1"
          and page.get_attribute('[data-testid="dupes-tab-exact"]', "data-off") is None)
    U.shot(page, "g17-dupes-off")
    call("PUT", "/api/analysis", {"id": "similar", "on": True})

    # ---- scan dialog
    go(page, "folders", '[data-testid="scan-start"]')
    page.click('[data-testid="scan-start"]')
    page.wait_for_selector('[data-testid="scan-dialog-sum"]')
    settle(page, 600)
    check("scan dialog: every analysis with progress", page.locator('[data-testid^="scan-part-on-"]').count() == 13)
    txt = page.inner_text('[data-testid="scan-dialog-sum"]')
    check("scan dialog: estimated time and memory", "Geschätzt" in txt and "MB" in txt, txt)
    page.click('[data-testid="scan-part-on-clip"]')
    settle(page, 600)
    check("scan dialog: CLIP off takes junk along", not page.is_checked('[data-testid="scan-part-on-junk"]')
          and not page.is_checked('[data-testid="scan-part-on-clip"]'))
    U.shot(page, "g17-scan-dialog")
    page.locator('[data-testid="scan-dialog"] button.btn:not(.primary)').first.click()
    settle(page, 400)
    check("scan dialog: cancel starts nothing, settings unchanged", page.locator('[data-testid="scan-dialog"]').count() == 0
          and parts()["clip"]["on"] is True)

    # ---- overview, statistics, help
    go(page, "overview", '[data-testid="dash-analysis"]')
    check("overview: one card per analysis", page.locator('[data-testid="dash-analysis"] [data-testid^="astat-"][data-testid$="-state"]').count() == 13)
    U.shot(page, "g17-overview")
    go(page, "stats", '[data-testid="stats-analysis"]')
    check("statistics: on/off, progress, last run", page.locator('[data-testid="stats-analysis"] [data-testid^="astat-"][data-testid$="-state"]').count() == 13
          and "Zuletzt" in page.inner_text('[data-testid="stats-analysis"]'))
    go(page, "help", '[data-testid="help-analysis"]')
    check("help: 'Was wird analysiert?'", "Was wird analysiert" in page.inner_text('[data-testid="help-analysis"]')
          and page.locator('[data-testid="help-analysis"] li').count() >= 13)
    storage(page)


def storage(page):
    """Storage places (settings), remove-source dialog, replaced originals in Cleanup."""
    go(page, "settings", '[data-testid="settings-storage"]')
    sec = page.locator('[data-testid="settings-storage"]')
    check("settings: 'Speicherorte' with the cleanup default, one row per source, auto-empty off",
          "Speicherorte" in sec.inner_text() and page.locator('[data-testid="storage-row"]').count() >= 1
          and page.input_value('[data-testid="storage-keep"]') == "0"
          and page.locator('[data-testid="storage-source"]').is_checked())
    page.locator('[data-testid="storage-central"]').check()
    check("settings: central folder asks for a path first", page.locator('[data-testid="storage-apply"]').is_disabled())
    page.locator('[data-testid="storage-source"]').check()
    U.shot(page, "g17-storage")
    go(page, "cleanup", '[data-testid="archive-backups"]')
    check("cleanup: section 'Ersetzte Originale' present", "Ersetzte Originale" in page.inner_text('[data-testid="archive-backups"]'))
    tmp = call("POST", "/api/sources", {"name": "UI Entfernen", "kind": "folder", "path": "/media/ro-disk", "role": "backup",
                                        "writable": False, "mode": "preserve"})
    try:
        go(page, "folders", '[data-testid="source-remove"]')
        page.locator('[data-testid="source-remove"]').last.click()
        page.wait_for_selector('[data-testid="source-remove-dialog"]')
        check("remove source: 'Nur ausblenden' preselected", page.locator('[data-testid="source-remove-hide"]').is_checked())
        page.locator('[data-testid="source-remove-purge"]').check()
        page.wait_for_selector('[data-testid="source-purge-plan"]')
        txt = page.inner_text('[data-testid="source-remove-dialog"]')
        check("remove source with data deletion: summary and backup hint before the confirmation",
              "Index-Einträge" in txt and "Sicherungen" in txt, txt[:300])
        U.shot(page, "g17-remove-source")
        page.locator('[data-testid="source-remove-dialog"] .btn:not(.danger)').first.click()
    finally:
        if isinstance(tmp, dict) and tmp.get("id"):
            call("DELETE", f"/api/sources/{tmp['id']}")


def phone(page):
    go(page, "settings?analysis=clip", '[data-testid="analysis-row-clip"]')
    hs = page.evaluate(HSCROLL)
    check("phone: settings 'Analyse' without sideways scrolling", hs["doc"] <= 1 and hs["content"] <= 1, hs)
    U.shot(page, "g17-phone-settings")
    go(page, "folders", '[data-testid="scan-start"]')
    page.click('[data-testid="scan-start"]')
    page.wait_for_selector('[data-testid="scan-dialog-sum"]')
    settle(page, 600)
    w = page.evaluate("() => { const m = document.querySelector('.modal'); return m.scrollWidth - m.clientWidth }")
    check("phone: scan dialog without sideways scrolling", w <= 1, w)
    U.shot(page, "g17-phone-scan-dialog")
    page.locator('[data-testid="scan-dialog"] button.btn:not(.primary)').first.click()


if __name__ == "__main__":
    main()
