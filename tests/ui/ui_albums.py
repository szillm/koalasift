# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Browser test for work mode, sorting into albums while reviewing, the album view and the
album export. Run after `tests/e2e_albums.py --keep` (archive source with its own mode, albums
"E2E Urlaub" / "E2E Konflikt" / "E2E Jahre", export target /media/albexport, dry run on).

Header switch "Aufräumen" / "Bewahren & Sortieren" with a confirmation (cancel keeps the mode;
the dialog for "Aufräumen" says that pictures are moved into the cleanup folder), the same
switches as cards on the overview, "weicht ab" on the source with its own mode; review mode:
filters, "A" opens the album picker (search, new album), toast with undo, keys 1-9 for the
recent albums, Escape closes only the picker; album view: manual order with arrows and drag
and drop, sort by date, group by year; album export: preview with count / size / free space,
dry run writes nothing; no JavaScript errors."""
import json
import sys

from playwright.sync_api import sync_playwright
from settle import settle  # noqa: E402

import ui_test as U

check = U.check
H = {"Content-Type": "application/json", "X-KoalaSift": "1"}


def api(page, path):
    return page.request.get(U.URL + path).json()


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1440, "height": 900}, locale="de-DE")
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)[:200]))
        page.goto(U.URL + "/")
        page.fill("input[autocomplete=username]", U.USER)
        page.fill("input[type=password]", U.PASS)
        page.click("button.btn.primary")
        page.wait_for_selector('[data-testid="nav"]')
        page.evaluate("localStorage.removeItem('ks-recent-albums'); localStorage.removeItem('ks-review')")
        try:
            run(page)
            check("no uncaught JavaScript errors", not errors, str(errors[:3]))
        finally:
            for a in api(page, "/api/albums")["items"]:
                if a["name"].startswith("UI "):
                    page.request.delete(U.URL + f"/api/albums/{a['id']}", headers=H)
            page.request.put(U.URL + "/api/work-mode", data=json.dumps({"mode": "cleanup", "apply": False}), headers=H)
        browser.close()
    failed = U.results.count(False)
    print(f"\n{len(U.results) - failed}/{len(U.results)} passed")
    sys.exit(1 if failed else 0)


def wm(page):
    return api(page, "/api/work-mode")["mode"]


def run(page):
    # ---- work mode in the header
    page.goto(U.URL + "/#/")
    page.wait_for_selector('[data-testid="workmode"]')
    hdr = page.locator('[data-testid="workmode"]')
    check("header: work mode switch next to the dry run", hdr.is_visible() and "Aufräumen" in hdr.inner_text()
          and "Bewahren & Sortieren" in hdr.inner_text(), hdr.inner_text())
    check("header: 'Aufräumen' active (existing installation)", page.get_attribute('[data-testid="workmode-cleanup"]', "aria-pressed") == "true")
    page.wait_for_selector('[data-testid="dash-modes"]')
    check("overview: work mode cards and dry run card", page.locator('[data-testid^="dash-mode-"]').count() == 3)
    card = page.locator('[data-testid="dash-mode-preserve"]').inner_text()
    check("overview card explains what happens and what never happens", "Was passiert" in card and "Was nie passiert" in card, card[:200])
    page.click('[data-testid="workmode-preserve"]')
    page.wait_for_selector(".modal")
    check("switching asks for confirmation", "Bewahren" in page.locator(".modal").inner_text())
    page.locator(".modal .btn", has_text="Abbrechen").click()
    page.wait_for_timeout(300)
    check("cancel keeps the mode", wm(page) == "cleanup")
    page.click('[data-testid="dash-mode-preserve"]')
    page.wait_for_selector(".modal")
    page.locator(".modal .btn.primary").click()
    page.wait_for_function("() => document.querySelector('[data-testid=workmode-preserve]')?.getAttribute('aria-pressed') === 'true'", timeout=10000)
    check("switched to 'Bewahren & Sortieren' from the overview card", wm(page) == "preserve")
    page.click('[data-testid="workmode-cleanup"]')
    page.wait_for_selector(".modal")
    txt = page.locator(".modal").inner_text()
    check("dialog for 'Aufräumen' says that pictures are moved into the cleanup folder", "VERSCHOBEN" in txt and "Aufräum-Ordner" in txt, txt[:300])
    page.locator(".modal .btn.danger").click()
    page.wait_for_timeout(600)
    check("back to 'Aufräumen'", wm(page) == "cleanup")
    page.goto(U.URL + "/#/folders")
    page.wait_for_selector('[data-testid="source-differs"]', timeout=15000)
    check("source with its own mode marked 'weicht ab'", "weicht ab" in page.locator('[data-testid="source-differs"]').first.inner_text())
    U.shot(page, "50-workmode")

    # ---- review mode: sorting into albums
    page.goto(U.URL + "/#/review")
    page.wait_for_selector('[data-testid="review-filters"]')
    for tid in ("review-kept", "review-noalbum", "review-year", "review-event", "review-place"):
        check(f"review filter {tid}", page.locator(f'[data-testid="{tid}"]').count() == 1)
    if page.is_checked('[data-testid="review-unreviewed"]'):
        page.click('[data-testid="review-unreviewed"]')
    page.click('[data-testid="review-noalbum"]')
    page.wait_for_function("() => !document.querySelector('[data-testid=review-start]')?.disabled", timeout=15000)
    page.click('[data-testid="review-start"]')
    page.wait_for_selector('[data-testid="lightbox"]')
    fid = int(page.get_attribute('[data-testid="lightbox"]', "data-item"))
    page.keyboard.press("a")
    page.wait_for_selector('[data-testid="album-picker"]')
    check("'A' opens the album picker with search", page.locator('[data-testid="album-picker-search"]').is_visible())
    page.keyboard.press("Escape")
    page.wait_for_timeout(300)
    check("Escape closes only the picker, the viewer stays", page.locator('[data-testid="album-picker"]').count() == 0
          and page.locator('[data-testid="lightbox"]').count() == 1)
    page.keyboard.press("a")
    page.wait_for_selector('[data-testid="album-picker-search"]')
    page.fill('[data-testid="album-picker-search"]', "UI Schnell")
    page.click('[data-testid="album-picker-new"]')
    page.wait_for_selector('[data-testid="toast-inline"]')
    al = None
    for _ in range(25):                 # the toast may come before the list answers with the album
        al = next((a for a in api(page, "/api/albums")["items"] if a["name"] == "UI Schnell"), None)
        if al and al["n"] == 1:
            break
        page.wait_for_timeout(200)
    check("new album from the picker with the picture", al and al["n"] == 1, str(al))
    try:                                # another short message may still be on screen first
        page.wait_for_function("() => [...document.querySelectorAll('[data-testid=toast-inline]')].some(t => t.innerText.includes('UI Schnell'))",
                               timeout=5000)
        toast_ok = True
    except Exception:
        toast_ok = False
    check("toast confirms", toast_ok, page.locator('[data-testid="toast-inline"]').first.inner_text()[:200])
    page.locator('[data-testid="toast-inline"] button.lnk', has_text="Rückgängig").click()
    page.wait_for_timeout(600)
    al = next((a for a in api(page, "/api/albums")["items"] if a["name"] == "UI Schnell"), None)
    check("undo takes the picture out again", al and al["n"] == 0, str(al))
    check("album keys listed in the viewer", "UI Schnell" in page.locator('[data-testid="review-album-keys"]').inner_text())
    page.keyboard.press("1")
    page.wait_for_timeout(700)
    al = next((a for a in api(page, "/api/albums")["items"] if a["name"] == "UI Schnell"), None)
    check("key 1 adds to the most recently used album", al and al["n"] == 1 and al["id"] in api(page, f"/api/file/{fid}/albums")["albums"], str(al))
    check("viewer shows the albums of the picture", "UI Schnell" in page.locator('[data-testid="review-in-albums"]').inner_text())
    U.shot(page, "51-review-albums")
    page.keyboard.press("Escape")
    page.wait_for_timeout(300)

    # ---- album view: order, sort, group
    urlaub = next(a for a in api(page, "/api/albums")["items"] if a["name"] == "E2E Urlaub")
    page.evaluate("localStorage.removeItem('ks-album-view')")
    page.goto(U.URL + f"/#/albums?id={urlaub['id']}")
    page.reload()
    page.wait_for_selector('[data-testid="album-manual"]')
    before = [x["id"] for x in api(page, f"/api/albums/{urlaub['id']}")["items"]]
    page.locator('[data-testid="album-move-later"]').first.click()
    page.wait_for_timeout(600)
    after = [x["id"] for x in api(page, f"/api/albums/{urlaub['id']}")["items"]]
    check("arrow moves a picture in the manual order", after[:2] == [before[1], before[0]] and after[2:] == before[2:], f"{before} -> {after}")
    tiles = page.locator('[data-testid="album-manual"] [data-testid="album-tile"]')
    tiles.nth(0).drag_to(tiles.nth(2))
    settle(page, 800)
    dragged = [x["id"] for x in api(page, f"/api/albums/{urlaub['id']}")["items"]]
    check("drag and drop changes the manual order", dragged != after and sorted(dragged) == sorted(after), f"{after} -> {dragged}")
    page.select_option('[data-testid="album-sort"]', "date_asc")
    page.wait_for_timeout(400)
    check("sorted by date: grid instead of the manual order", page.locator('[data-testid="album-manual"]').count() == 0
          and page.locator('[data-testid="album-tile"]').count() == len(after))
    page.select_option('[data-testid="album-group"]', "year")
    page.wait_for_timeout(400)
    years = {(x.get("taken_at") or "")[:4] for x in api(page, f"/api/albums/{urlaub['id']}")["items"]}
    heads = page.locator(".head").all_inner_texts()
    check("grouped by year", any(h.strip() in years for h in heads), str(heads))
    U.shot(page, "52-album-view")
    page.select_option('[data-testid="album-group"]', "")
    page.select_option('[data-testid="album-sort"]', "manual")

    # ---- album export
    page.goto(U.URL + "/#/albums")
    page.wait_for_selector('[data-testid="albums-export"]')
    try:                                     # the saved target arrives with its own request
        page.wait_for_function("() => (document.querySelector('[data-testid=export-path]')?.textContent || '').includes('albexport')", timeout=5000)
    except Exception:
        pass
    check("export: target shown", "albexport" in page.locator('[data-testid="export-path"]').inner_text(),
          page.locator('[data-testid="export-path"]').inner_text())
    check("export: dry run note", page.locator('[data-testid="export-dry-note"]').is_visible())
    page.click('[data-testid="export-preview"]')
    page.wait_for_selector('[data-testid="export-plan"]', timeout=20000)
    check("export preview: count, size and free space", all(page.locator(f'[data-testid="{t}"]').inner_text().strip()
                                                           for t in ("export-plan-new", "export-plan-bytes", "export-plan-free")))
    check("export preview: one line per album", page.locator('[data-testid="export-plan-albums"] li').count() >= 2)
    n_before = api(page, "/api/album-export")["copies"]
    page.click('[data-testid="export-run"]')
    page.wait_for_timeout(1000)
    check("export with dry run on writes nothing", api(page, "/api/album-export")["copies"] == n_before)
    U.shot(page, "53-album-export")


if __name__ == "__main__":
    main()
