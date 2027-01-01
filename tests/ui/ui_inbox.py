# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Browser test for the inbox, the statistics, the new settings and the notes (synthetic data;
run right after e2e_test, while the inbox of the new installation is still full):
navigation with "X neu" and the planned areas, the inbox page (tiles, review with the inbox
filter, drag onto an album, "seen" can be cancelled), the overview card and the one-time
question about the version notice, the statistics page with "clear cache" (cancelled), the
settings for the scheduled scan, the version notice and the backup warning, and the backup note
in the confirmation of the basket. Everything is reset at the end. No JavaScript errors."""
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
        aid, binned = None, []
        try:
            aid = api(page, "POST", "/api/albums", {"name": "UI Eingang"})["id"]
            run(page, aid, binned)
            check("no uncaught JavaScript errors", not errors, str(errors[:3]))
        finally:
            if aid:
                api(page, "DELETE", f"/api/albums/{aid}")
            if binned:
                api(page, "POST", "/api/bins/put", {"ids": binned, "bin": None})
            api(page, "PUT", "/api/backup", {"kind": ""})
            api(page, "PUT", "/api/prefs", {"update_check": ""})
        browser.close()
    failed = U.results.count(False)
    print(f"\n{len(U.results) - failed}/{len(U.results)} passed")
    sys.exit(1 if failed else 0)


def run(page, aid, binned):
    n = api(page, "GET", "/api/inbox/count")["n"]
    check("inbox has the new pictures of the new installation", n > 0, str(n))
    page.goto(U.URL + "/#/overview")
    page.wait_for_selector('[data-testid="inbox-count"]')
    check("navigation: 'X neu' at the inbox", page.locator('[data-testid="inbox-count"]').inner_text().strip() == f"{n:,}".replace(",", ".") + " neu",
          page.locator('[data-testid="inbox-count"]').inner_text())
    check("navigation: planned areas shown as 'Demnächst' (the map is a real page now)",
          all(page.locator(f'[data-testid="nav-soon-{k}"]').count() == 1 for k in ("immich", "icloud"))
          and page.locator('[data-testid="nav-soon-map"]').count() == 0 and page.locator('[data-testid="nav-map"]').count() == 1)
    check("navigation: statistics entry", page.locator('[data-testid="nav-stats"]').count() == 1)
    page.wait_for_selector('[data-testid="dash-inbox-n"]')
    page.wait_for_function("() => !document.querySelector('[data-testid=dash-inbox-n]').textContent.includes('…')")
    check("overview: inbox card with the number", "neu" in page.locator('[data-testid="dash-inbox-n"]').inner_text())
    check("overview: one-time question about the version notice", page.locator('[data-testid="dash-update-ask"]').count() == 1)
    page.click('[data-testid="dash-update-off"]')
    page.wait_for_timeout(500)
    check("question answered: it disappears and 'off' is stored", page.locator('[data-testid="dash-update-ask"]').count() == 0
          and api(page, "GET", "/api/prefs")["update_check"] == "off")

    # ---- inbox page
    page.click('[data-testid="nav-inbox"]')
    page.wait_for_selector('[data-testid="inbox-tile"]')
    check("inbox: tiles of the new pictures", page.locator('[data-testid="inbox-tile"]').count() > 0)
    check("inbox: line about the scheduled scan", "03:30" in page.locator('[data-testid="inbox-scan"]').inner_text(),
          page.locator('[data-testid="inbox-scan"]').inner_text())
    check("inbox: album sidebar", page.locator('[data-testid="inbox-albums"] [data-testid="album-panel"]').count() == 1)
    row = page.locator('[data-testid="inbox-albums"] [data-testid="ap-album"]', has_text="UI Eingang")
    row.wait_for()
    page.locator('[data-testid="inbox-tile"]').first.drag_to(row)
    settle(page, 900)
    check("inbox: picture dragged onto an album", (api(page, "GET", f"/api/albums/{aid}") or {}).get("total") == 1)
    page.click('[data-testid="inbox-seen"]')
    page.wait_for_selector(".modal")
    page.locator(".modal button.btn:not(.primary)").first.click()
    page.wait_for_timeout(400)
    check("inbox: 'seen' asks first (cancelled: nothing changes)", api(page, "GET", "/api/inbox/count")["n"] == n)
    page.click('[data-testid="inbox-review"]')
    page.wait_for_selector('[data-testid="review-inbox"]')
    check("inbox: 'Sichten' opens review mode with the inbox filter", page.locator('[data-testid="review-inbox"]').is_checked() and "inbox=1" in page.url, page.url)
    page.locator('[data-testid="review-inbox"]').uncheck()                    # back to the normal review filter

    # ---- statistics
    page.click('[data-testid="nav-stats"]')
    page.wait_for_selector('[data-testid="stats-library"]')
    check("statistics: library, progress, installation", all(page.locator(f'[data-testid="stats-{k}"]').count() == 1 for k in ("library", "progress", "install")))
    check("statistics: number of pictures", int(page.locator('[data-testid="stats-images"]').inner_text().replace(".", "")) > 0)
    check("statistics: table per source", page.locator('[data-testid="stats-sources"] tbody tr').count() >= 1)
    check("statistics: app container memory", page.locator('[data-testid="stats-container-app"]').count() == 1)
    page.click('[data-testid="stats-clear"]')
    page.wait_for_selector(".modal")
    check("clear cache asks first", "Vorschaubilder" in page.locator(".modal").inner_text())
    page.locator(".modal button.btn:not(.primary)").first.click()

    # ---- settings
    page.click('[data-testid="nav-settings"]')
    page.wait_for_selector('[data-testid="settings-autoscan"]')
    check("settings: scheduled scan on, 03:30 (new installation)", page.locator('[data-testid="autoscan-on"]').is_checked()
          and page.locator('[data-testid="autoscan-time"]').input_value() == "03:30")
    check("settings: version notice off (answered above)", not page.locator('[data-testid="updates-on"]').is_checked())
    page.select_option('[data-testid="backup-kind"]', "api")
    check("settings: API address, user, password", all(page.locator(f'[data-testid="backup-{k}"]').count() == 1 for k in ("url", "user", "password")))
    page.select_option('[data-testid="backup-kind"]', "path")
    page.fill('[data-testid="backup-path"]', "/data/state/no-backup-here")
    page.click('[data-testid="backup-save"]')
    page.wait_for_selector('[data-testid="backup-status"]')
    check("settings: backup status shown (missing path: too old)", "zu alt" in page.locator('[data-testid="backup-status"]').inner_text(),
          page.locator('[data-testid="backup-status"]').inner_text())

    # ---- backup note in the basket confirmation
    items = api(page, "GET", "/api/review?limit=5")["items"]
    fid = items[0]["id"]
    api(page, "POST", "/api/bins/put", {"ids": [fid], "bin": "remove", "source": "review"})
    binned.append(fid)
    page.goto(U.URL + "/#/basket")
    page.wait_for_selector('[data-testid="check-remove-all"]')
    page.click('[data-testid="check-remove-all"]')
    page.click('[data-testid="check-apply"]')
    page.wait_for_selector(".modal")
    txt = page.locator(".modal").inner_text()
    check("basket: confirmation warns about the backup", "Sicherung" in txt, txt[-200:])
    page.locator(".modal button.btn:not(.danger)").first.click()
    page.wait_for_timeout(300)
    check("basket: nothing applied after cancelling", api(page, "GET", "/api/bins/counts")["remove"] >= 1)


if __name__ == "__main__":
    main()
