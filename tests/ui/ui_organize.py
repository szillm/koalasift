# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Browser test for Organize (events, albums, folder structure), run after
tests/e2e_organize.py (events built on the synthetic library). Changes only an event title
and an album, both removed again; the folder structure is only previewed."""
import json
import sys
from urllib.parse import quote

from playwright.sync_api import sync_playwright
from settle import settle  # noqa: E402

import ui_test as U

check = U.check
H = {"Content-Type": "application/json", "X-KoalaSift": "1"}


def login(page):
    page.goto(U.URL + "/")
    page.fill("input[autocomplete=username]", U.USER)
    page.fill("input[type=password]", U.PASS)
    page.click("button.btn.primary")
    page.wait_for_selector('[data-testid="nav"]')


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(viewport={"width": 1440, "height": 900}, locale="de-DE")
        page = ctx.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)[:200]))
        login(page)
        albums0 = {a["id"] for a in page.request.get(U.URL + "/api/albums").json()["items"]}
        try:
            # ---- navigation: real pages, nothing "coming soon"
            for pid in ("events", "albums", "structure"):
                link = page.locator(f'[data-testid="nav-{pid}"]')
                check(f"nav '{pid}': not greyed out, no 'Demnächst' tag", float(link.evaluate("e => getComputedStyle(e).opacity")) > 0.9
                      and "Demnächst" not in link.inner_text(), link.inner_text())
            page.goto(U.URL + "/#/overview")
            page.wait_for_selector('[data-testid="flow-organize-n"]')
            fl = page.request.get(U.URL + "/api/flow").json()
            check("overview: step 'Einsortieren' with counts", page.locator('[data-testid="flow-organize-n"]').inner_text()
                  == f"{fl['events']} Ereignisse, {fl['albums']} Alben", page.locator('[data-testid="flow-organize-n"]').inner_text())

            # ---- events list
            page.locator('[data-testid="nav-events"]').click()
            page.wait_for_selector('[data-testid="event-card"]')
            api = page.request.get(U.URL + "/api/events").json()["items"]
            cards = page.locator('[data-testid="event-card"]')
            check("events: one card per event", cards.count() == len(api) > 0, f"{cards.count()} vs {len(api)}")
            check("events: cards show title, date and number of pictures", "Bilder" in cards.first.inner_text()
                  and api[0]["title"] in cards.first.inner_text(), cards.first.inner_text()[:120])
            check("events: covers are shown", page.locator('[data-testid="event-card"] img').count() >= 1)
            try:    # the status box loads independently of the list
                page.wait_for_function("n => document.querySelector('[data-testid=events-count]')?.innerText === n",
                                       arg=str(len(api)), timeout=5000)
            except Exception:
                pass
            ev_n = page.locator('[data-testid="events-count"]').inner_text()
            check("events: build button and status", page.locator('[data-testid="events-build"]').is_visible()
                  and ev_n == str(len(api)), f"count {ev_n!r}, list {len(api)}")
            U.shot(page, "40-events")

            # ---- event detail: grid, rename, album
            big = max(api, key=lambda e: e["n"])
            page.goto(U.URL + f"/#/events?id={big['id']}")
            page.wait_for_selector('[data-testid="organize-filter"]')
            check("event detail: default filter 'nur übernommene'", page.get_attribute('[data-testid="organize-kept"]', "class").find("on") >= 0)
            page.click('[data-testid="organize-all"]')
            page.wait_for_selector('[data-testid="event-tile"]')
            check("event detail: album sidebar on the right", page.locator('[data-testid="organize-albums"] [data-testid="album-panel"]').count() == 1)
            check("event detail: title and meta", page.locator('[data-testid="event-title"]').inner_text().strip() == big["title"]
                  and "Bilder" in page.locator('[data-testid="event-meta"]').inner_text())
            check("event detail: grid with the pictures", page.locator('[data-testid="event-tile"]').count() >= min(big["n"], 10))
            page.locator('[data-testid="event-tile"]').first.click()
            page.wait_for_timeout(600)
            check("event detail: big view opens", page.locator('[data-testid="lightbox"]').count() == 1)
            page.keyboard.press("Escape")
            page.locator('[data-testid="event-rename"]').click()
            page.fill('[data-testid="event-title-input"]', "UI Testfeier")
            page.locator('[data-testid="event-title-save"]').click()
            page.wait_for_function("() => document.querySelector('[data-testid=\"event-title\"]')?.innerText.includes('UI Testfeier')")
            check("event detail: rename", page.request.get(U.URL + f"/api/events/{big['id']}").json()["user_title"] == "UI Testfeier")
            U.shot(page, "41-event-detail")
            page.locator('[data-testid="event-album"]').click()
            page.wait_for_selector('[data-testid="event-album-name"]')
            check("'Als Album anlegen': name prefilled from the event", page.input_value('[data-testid="event-album-name"]') == "UI Testfeier")
            page.click('[data-testid="event-album-create"]')
            settle(page, 800)
            new = [a for a in page.request.get(U.URL + "/api/albums").json()["items"] if a["id"] not in albums0]
            check("event detail: 'Album erstellen' creates an album with all pictures", len(new) == 1 and new[0]["name"] == "UI Testfeier"
                  and new[0]["n"] == big["n"], str(new))

            # ---- albums
            page.locator('[data-testid="nav-albums"]').click()
            page.wait_for_selector('[data-testid="album-card"]')
            check("albums: the new album is listed with its cover", page.locator('[data-testid="album-card"]', has_text="UI Testfeier").count() == 1
                  and page.locator('[data-testid="album-card"] img').count() >= 1)
            check("albums: export as folders offered", page.locator('[data-testid="albums-export"]').is_visible())
            page.locator('[data-testid="album-card"]', has_text="UI Testfeier").click()
            page.wait_for_selector('[data-testid="album-tile"]')
            check("album: pictures shown", page.locator('[data-testid="album-n"]').inner_text().startswith(str(big["n"])))
            U.shot(page, "42-album")

            # ---- add to album from a folder view
            ev = page.request.get(U.URL + f"/api/events/{big['id']}").json()
            folder = ev["items"][0]["folder"]
            page.goto(U.URL + "/#/folder?path=" + quote(folder, safe=""))
            page.wait_for_selector(".tile")
            page.locator(".tile .check").first.click(force=True)
            page.locator('[data-testid="album-pick"]').click()
            page.fill('[data-testid="album-pick-new-name"]', "UI Auswahl")
            page.locator('[data-testid="album-pick-new-save"]').click()
            settle(page, 800)
            sel = [a for a in page.request.get(U.URL + "/api/albums").json()["items"] if a["name"] == "UI Auswahl"]
            check("folder view: 'Zum Album' creates an album from the selection", len(sel) == 1 and sel[0]["n"] == 1, str(sel))

            # ---- folder structure: preview only
            page.goto(U.URL + f"/#/structure?event={big['id']}")
            page.wait_for_selector('[data-testid="structure-form"]')
            check("structure: apply disabled until previewed", page.locator('[data-testid="structure-apply"]').is_disabled()
                  and page.locator('[data-testid="structure-why"]').is_visible())
            page.fill('[data-testid="structure-base"]', "Fotos")
            check("structure: example folder from the template", page.locator('[data-testid="structure-example"]').inner_text().startswith(big["start"][:4] + "/"))
            page.locator('[data-testid="structure-preview"]').click()
            page.wait_for_selector('[data-testid="structure-summary"]')
            txt = page.locator('[data-testid="structure-summary"]').inner_text()
            check("structure: preview shows moves and skips", "Verschiebungen" in txt, txt)
            check("structure: backup copies are skipped", page.locator('[data-testid="structure-skip-backup"]').count() == 1, txt)
            check("structure: groups per event with the target folder", page.locator('[data-testid="structure-group"]').count() >= 1)
            U.shot(page, "43-structure")
            page.fill('[data-testid="structure-template"]', "{year}/{bad}")
            page.locator('[data-testid="structure-preview"]').click()
            page.wait_for_selector('[data-testid="structure-error"]')
            check("structure: invalid template explained", "Platzhalter" in page.locator('[data-testid="structure-error"]').inner_text())
            check("no uncaught JavaScript errors", not errors, str(errors[:3]))
        finally:
            for a in page.request.get(U.URL + "/api/albums").json()["items"]:
                if a["id"] not in albums0:
                    page.request.delete(U.URL + f"/api/albums/{a['id']}", headers=H)
            for e in page.request.get(U.URL + "/api/events").json()["items"]:
                if e.get("user_title") == "UI Testfeier":
                    page.request.put(U.URL + f"/api/events/{e['id']}", data=json.dumps({"title": ""}), headers=H)
            page.request.put(U.URL + "/api/prefs", data=json.dumps({"organize_template": "{year}/{date} {event}", "organize_base": ""}), headers=H)
        browser.close()
    failed = U.results.count(False)
    print(f"\n{len(U.results) - failed}/{len(U.results)} passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
