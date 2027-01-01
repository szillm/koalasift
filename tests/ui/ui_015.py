# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Browser test for 0.15 (synthetic data, after e2e_v34: CLIP model present):
first-start tour (skip, again from "So funktioniert's"), "?" with the shortcuts of the page,
the help page with the flow graphic and the list of all outbound connections, the content
search from the top bar (German word, score badges, filters), the map (notice before switching
on, markers, "visible area" -> review with the rectangle chip, switching off; tiles point to a
closed local port - never to the real OpenStreetMap), the diagnose page (database check, report
without names, backup list, restore dialog needs the word; nothing is restored here), the
sensitive tab and the new settings (MQTT, index reset needs the word; nothing is reset).
Everything is reset at the end. No JavaScript errors."""
import json
import sys

from playwright.sync_api import sync_playwright
from settle import settle  # noqa: E402

import ui_test as U

check = U.check
H = {"Content-Type": "application/json", "X-KoalaSift": "1"}


def api(page, method, path, body=None):
    r = page.request.fetch(U.URL + path, method=method, headers=H, data=json.dumps(body) if body is not None else None)
    return r.json() if r.ok else None


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1440, "height": 1000}, locale="de-DE")
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)[:200]))
        page.goto(U.URL + "/")
        page.fill("input[autocomplete=username]", U.USER)
        page.fill("input[type=password]", U.PASS)
        page.click("button.btn.primary")
        page.wait_for_selector('[data-testid="nav"]')
        try:
            run(page)
            check("no uncaught JavaScript errors", not errors, str(errors[:3]))
        finally:
            api(page, "PUT", "/api/prefs", {"tour_done": True})
            api(page, "PUT", "/api/map", {"on": False, "provider": "osm", "tile_url": ""})
        browser.close()
    failed = U.results.count(False)
    print(f"\n{len(U.results) - failed}/{len(U.results)} passed")
    sys.exit(1 if failed else 0)


def run(page):
    # ---- tour
    api(page, "PUT", "/api/prefs", {"tour_done": False})
    page.goto(U.URL + "/#/overview")
    page.reload()
    page.wait_for_selector('[data-testid="tour"]', timeout=8000)
    check("tour starts on the first start", page.locator('[data-testid="tour-tip"]').is_visible())
    t1 = page.locator('[data-testid="tour-tip"]').inner_text()
    page.click('[data-testid="tour-next"]')
    page.wait_for_timeout(300)
    t2 = page.locator('[data-testid="tour-tip"]').inner_text()
    check("tour: next step shows the inbox", t1 != t2 and "Eingang" in t2, t2[:120])
    page.click('[data-testid="tour-back"]')
    page.wait_for_timeout(200)
    check("tour: back works", page.locator('[data-testid="tour-tip"]').inner_text() == t1)
    page.click('[data-testid="tour-skip"]')
    page.wait_for_timeout(500)
    check("tour: skippable, remembered", page.locator('[data-testid="tour"]').count() == 0 and api(page, "GET", "/api/prefs")["tour_done"] is True)
    page.reload()
    page.wait_for_selector('[data-testid="nav"]')
    page.wait_for_timeout(800)
    check("tour: not again after a reload", page.locator('[data-testid="tour"]').count() == 0)

    # ---- help page
    page.click('[data-testid="nav-help"]')
    page.wait_for_selector('[data-testid="help-page"]')
    for sec in ("what", "flow", "data", "modes", "undo", "models", "privacy"):
        check(f"help: section {sec}", page.locator(f'[data-testid="help-{sec}"]').count() == 1)
    flow = page.locator('[data-testid="help-flow"]').inner_text()
    check("help: flow Einlesen -> Sichten -> Sammelkorb -> Ausführen", all(w in flow for w in ("Einlesen", "Sichten", "Sammelkorb", "Ausführen"))
          and page.locator('[data-testid="help-flow"] svg').count() >= 1, flow[:200])
    rows = page.locator('[data-testid="privacy-table"] tbody tr')
    keys = [rows.nth(i).get_attribute("data-testid") for i in range(rows.count())]
    check("help: every outbound connection listed", set(keys) >= {f"privacy-{k}" for k in ("update_check", "map", "webdav_sources", "webdav_export",
                                                                                               "mqtt", "backup_api", "models")}, str(keys))
    check("help: map connection shown as off", "aus" in page.locator('[data-testid="privacy-map"]').inner_text().lower(),
          page.locator('[data-testid="privacy-map"]').inner_text())
    page.click('[data-testid="help-tour"]')
    page.wait_for_selector('[data-testid="tour"]')
    check("help: tour can be started again", True)
    page.keyboard.press("Escape")
    page.wait_for_timeout(300)
    if page.locator('[data-testid="tour"]').count():
        page.click('[data-testid="tour-skip"]')

    # ---- "?" shortcuts
    page.goto(U.URL + "/#/review")
    settle(page, 1200)
    page.keyboard.press("?")
    page.wait_for_selector('[data-testid="shortcuts"]')
    sc = page.locator('[data-testid="shortcuts-page"]').inner_text()
    check("?: shortcuts of the review page", "behalten" in sc and "aussortieren" in sc and "Album" in sc, sc[:200])
    page.keyboard.press("Escape")
    page.wait_for_timeout(200)
    check("?: Esc closes", page.locator('[data-testid="shortcuts"]').count() == 0)
    page.goto(U.URL + "/#/dupes")
    settle(page, 800)
    page.keyboard.press("?")
    page.wait_for_selector('[data-testid="shortcuts"]')
    check("?: other page, other shortcuts", "Gruppe" in page.locator('[data-testid="shortcuts-page"]').inner_text())
    page.keyboard.press("Escape")

    # ---- search from the top bar
    page.goto(U.URL + "/#/overview")
    page.wait_for_selector('[data-testid="top-search"]')
    page.fill('[data-testid="top-search"]', "Landschaft")
    page.keyboard.press("Enter")
    page.wait_for_selector('[data-testid="search-page"]')
    page.wait_for_function("() => document.querySelector('[data-testid=search-score]') || document.querySelector('[data-testid=search-empty]')",
                           timeout=30000)
    check("search: page opened with the word", "search" in page.url and page.locator('[data-testid="search-input"]').input_value() == "Landschaft")
    check("search: translated prompt shown", "landscape" in page.locator('[data-testid="search-prompt"]').inner_text(),
          page.locator('[data-testid="search-prompt"]').inner_text())
    n = page.locator('[data-testid="search-score"]').count()
    check("search: results with similarity badges", n > 0, str(n))
    check("search: filters (year, source, taken over) and album bar", all(page.locator(f'[data-testid="search-{k}"]').count() >= 1
                                                                          for k in ("year", "kept", "albums")))
    page.click('[data-testid="search-kept"]')
    settle(page, 1500)
    check("search: filter 'nur übernommene' narrows", page.locator('[data-testid="search-score"]').count() <= n)
    check("search: link to the file name search", page.locator('[data-testid="search-by-name"]').count() == 1)

    # ---- map (tiles to a closed local port)
    api(page, "PUT", "/api/map", {"provider": "custom", "tile_url": "http://127.0.0.1:9/{z}/{x}/{y}.png"})
    page.goto(U.URL + "/#/map")
    page.wait_for_selector('[data-testid="map-off"]')
    check("map: off by default with an explanation", page.locator('[data-testid="map"]').count() == 0)
    page.click('[data-testid="map-enable"]')
    page.wait_for_selector(".modal")
    txt = page.locator(".modal").inner_text()
    check("map: notice before switching on (IP address, map area, photos stay)",
          "IP-Adresse" in txt and "Kartenausschnitt" in txt and "verlassen den Server nicht" in txt, txt[:300])
    page.locator(".modal button.btn:not(.primary)").first.click()
    page.wait_for_timeout(400)
    check("map: cancelled notice keeps it off", api(page, "GET", "/api/map")["on"] is False)
    page.click('[data-testid="map-enable"]')
    page.wait_for_selector(".modal")
    page.locator(".modal button.btn.primary").first.click()
    page.wait_for_selector('[data-testid="map"]', timeout=15000)
    page.wait_for_selector(".leaflet-container", timeout=15000)
    settle(page, 2500)
    marks = page.locator(".marker-cluster, path.leaflet-interactive").count()
    check("map: markers / clusters for the GPS pictures", marks > 0, str(marks))
    check("map: indicator for internet data present", page.locator('[data-testid="map-net"]').count() == 1)
    page.click('[data-testid="map-visible"]')
    page.wait_for_selector('[data-testid="map-selection"]')
    sel = page.locator('[data-testid="map-selection"]').inner_text()
    check("map: visible area selected", any(ch.isdigit() for ch in sel), sel)
    page.click('[data-testid="map-review"]')
    page.wait_for_selector('[data-testid="review-bbox"]', timeout=10000)
    check("map: review mode with the rectangle", "bbox" in page.url)
    page.goto(U.URL + "/#/map")
    page.wait_for_selector('[data-testid="map-disable"]')
    page.click('[data-testid="map-disable"]')
    page.wait_for_selector('[data-testid="map-off"]')
    check("map: switched off again", api(page, "GET", "/api/map")["on"] is False)

    # ---- diagnose
    page.goto(U.URL + "/#/diagnose")
    page.wait_for_selector('[data-testid="diagnose-page"]')
    page.wait_for_selector('[data-testid="diag-source-row"]')
    check("diagnose: sources, targets, status, connections", all(page.locator(f'[data-testid="{k}"]').count() >= 1
                                                                 for k in ("diag-source-row", "diag-target-row", "diag-worker", "diag-connections", "diag-last-scan")))
    page.click('[data-testid="diag-integrity"]')
    page.wait_for_selector('[data-testid="diag-integrity-done"]', timeout=60000)
    check("diagnose: database check ok", "ok" in page.locator('[data-testid="diag-db-index"]').inner_text().lower())
    page.click('[data-testid="diag-report"]')
    page.wait_for_selector('[data-testid="diag-report-text"]')
    rep = page.locator('[data-testid="diag-report-text"]').input_value() if page.locator('textarea[data-testid="diag-report-text"]').count() \
        else page.locator('[data-testid="diag-report-text"]').inner_text()
    check("diagnose: report without user name or paths", "KoalaSift" in rep and U.USER not in rep and "/library" not in rep, rep[:200])
    if page.locator('[data-testid="sb-item"]').count() == 0:
        page.click('[data-testid="sb-now"]')
        page.wait_for_selector('[data-testid="sb-item"]', timeout=30000)
    check("diagnose: backups listed", page.locator('[data-testid="sb-item"]').count() >= 1)
    page.locator('[data-testid="sb-preview"]').first.click()
    page.wait_for_selector('[data-testid="sb-preview-dlg"]')
    check("restore: preview with counts", any(ch.isdigit() for ch in page.locator('[data-testid="sb-preview-dlg"]').inner_text()))
    check("restore: button locked without the word", page.locator('[data-testid="sb-restore"]').is_disabled())
    page.fill('[data-testid="sb-confirm"]', "falsch")
    check("restore: wrong word keeps it locked", page.locator('[data-testid="sb-restore"]').is_disabled())
    page.keyboard.press("Escape")

    # ---- sensitive tab
    page.goto(U.URL + "/#/suggestions?cat=sensitive")
    page.wait_for_selector('[data-testid="sensitive-panel"]')
    page.wait_for_selector('[data-testid="sensitive-settings"]', state="attached", timeout=30000)
    check("suggestions: tab 'Sensible Bilder'", page.locator('[data-testid="sugg-tab-sensitive"]').count() == 1)
    check("sensitive: settings for the protected folder and export", page.locator('[data-testid="sensitive-folder"]').count() == 1
          and page.locator('[data-testid="sensitive-export"]').count() == 1)

    # ---- settings: MQTT and index reset
    page.goto(U.URL + "/#/settings")
    page.wait_for_selector('[data-testid="settings-mqtt"]')
    check("settings: MQTT off, password field empty", not page.locator('[data-testid="mqtt-on"]').is_checked()
          and page.locator('[data-testid="mqtt-password"]').input_value() == "")
    page.locator('[data-testid="reset-open"]').scroll_into_view_if_needed()
    page.click('[data-testid="reset-open"]')
    page.wait_for_selector('[data-testid="reset-word"]')
    check("index reset: says what is lost", len(page.locator('[data-testid="reset-lost"]').inner_text()) > 10)
    check("index reset: locked without the word", page.locator('[data-testid="reset-go"]').is_disabled())


if __name__ == "__main__":
    main()
