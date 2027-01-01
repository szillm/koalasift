# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Browser test for the page "Auswahl-Bibliothek", run after `tests/e2e_library.py --keep`
(archive source, library target in the Nextcloud test source, one sync done). Target and
structure shown, selection with include / skip / to-confirm counts and reasons, decision from
the big view, preview with number / size / free space / structure, "restore missing" shows a
list first, main person section, no JavaScript errors."""
import sys

from playwright.sync_api import sync_playwright
from settle import settle  # noqa: E402

import ui_test as U

check = U.check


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
        check("navigation: entry 'Auswahl-Bibliothek'", page.locator('[data-testid="nav"]').inner_text().count("Auswahl-Bibliothek") == 1)
        page.goto(U.URL + "/#/library")
        page.reload()
        page.wait_for_selector('[data-testid="library-page"]')
        page.wait_for_selector('[data-testid="library-selection"]', timeout=20000)
        settle(page, 800)
        check("target folder shown", "Bibliothek" in page.locator('[data-testid="library-path"]').inner_text())
        check("structure preset selected", page.locator('[data-testid="library-template"]').input_value() != "")
        inc = page.locator('[data-testid="library-include"]').inner_text()
        skp = page.locator('[data-testid="library-skip"]').inner_text()
        check("selection counts with 'Übernehmen' / 'Nicht übernehmen'", "Übernehmen" in inc and "Nicht übernehmen" in skp, f"{inc} | {skp}")
        page.locator('[data-testid="library-skip"]').click()
        page.wait_for_selector('[data-testid="library-tile"]', timeout=10000)
        n_skip = page.locator('[data-testid="library-tile"]').count()
        check("skipped pictures listed", n_skip >= 1, str(n_skip))
        page.locator('[data-testid="library-tile"]').first.click()
        page.wait_for_selector('[data-testid="library-decision"]')
        check("big view names the decision and its reason", "Nicht übernehmen" in page.locator('[data-testid="library-decision"]').inner_text())
        page.keyboard.press("Escape")
        page.wait_for_timeout(300)

        page.locator('[data-testid="library-preview"]').click()
        page.wait_for_selector('[data-testid="library-plan"]', timeout=20000)
        for tid in ("plan-new", "plan-bytes", "plan-free", "plan-updates", "plan-deleted"):
            check(f"preview: {tid}", page.locator(f'[data-testid="{tid}"]').inner_text().strip() not in ("",))
        check("preview: folder structure shown", page.locator('[data-testid="plan-structure"]').count() == 1)
        U.shot(page, "28-library")

        page.locator('[data-testid="library-missing"]').click()
        page.wait_for_selector('.modal')
        txt = page.locator('.modal').inner_text()
        check("restore missing: shows a list (or 'nothing missing') first", "Es fehlt nichts" in txt or page.locator('[data-testid="missing-list"]').count() == 1, txt[:200])
        page.keyboard.press("Escape")
        page.wait_for_timeout(300)
        check("main person section with explanation", "Mehrere Personen" in page.locator('[data-testid="library-persons"]').inner_text())
        check("no uncaught JavaScript errors", not errors, str(errors[:3]))
        browser.close()
    failed = U.results.count(False)
    print(f"\n{len(U.results) - failed}/{len(U.results)} passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
