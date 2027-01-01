# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Browser test for the warning about missing rights, run after `tests/e2e_access.py --keep`
(folder "Rechte Test" owned by root, root-owned images in "Rechte Dateien")."""
import sys

from playwright.sync_api import sync_playwright
from settle import settle  # noqa: E402

import ui_test as U

check = U.check


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(viewport={"width": 1440, "height": 900}, locale="de-DE")
        page = ctx.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)[:200]))
        page.goto(U.URL + "/")
        page.fill("input[autocomplete=username]", U.USER)
        page.fill("input[type=password]", U.PASS)
        page.click("button.btn.primary")
        page.wait_for_selector('[data-testid="nav"]')
        page.evaluate("localStorage.removeItem('ks-src')")

        page.goto(U.URL + "/#/")
        page.wait_for_selector('[data-testid="flow"]')
        settle(page, 800)
        dash = page.locator('[data-testid="dash-access"]')
        check("overview: note about missing rights with a link", dash.count() == 1 and "Fehlende Rechte" in dash.inner_text(),
              dash.inner_text() if dash.count() else "")
        dash.click()
        page.wait_for_selector('[data-testid="access-warning"]')
        page.wait_for_timeout(600)
        check("link leads to the folders page", "#/folders" in page.url, page.url)
        box = page.locator('[data-testid="access-warning"]')
        check("folders page: warning visible above the sources", box.is_visible())
        item = page.locator('[data-testid="access-item"]', has_text="Rechte Test")
        check("warning lists the root folder with the source name", item.count() == 1
              and "testuser · /Rechte Test" in item.inner_text(), box.inner_text()[:400])
        reason = item.locator('[data-testid="access-reason"]').inner_text()
        check("reason with owner, mode and who cannot read it", "gehört root (0:0)" in reason and "Rechte 700" in reason, reason)
        cmd = item.locator('[data-testid="access-command"]').inner_text()
        check("chown command shown", cmd.startswith("sudo chown -R 33:0 ") and cmd.endswith('/Rechte Test"'), cmd)
        check("occ command for Nextcloud shown", item.locator('[data-testid="access-occ"]').count() == 1)
        files = page.locator('[data-testid="access-item"]', has_text="Rechte Dateien")
        check("root-owned images in a normal folder listed with count", files.count() == 1 and "2 Bilder betroffen" in files.inner_text(),
              files.inner_text() if files.count() else "")
        U.shot(page, "25-access-warning")

        ctx.grant_permissions(["clipboard-read", "clipboard-write"], origin=U.URL)
        item.locator('[data-testid="access-copy"]').click()
        page.wait_for_timeout(500)
        check("copy button confirms", page.get_by_text("Kopiert").count() >= 1)
        page.locator('[data-testid="access-copy-all"]').click()
        page.wait_for_timeout(300)
        check("no uncaught JavaScript errors", not errors, str(errors[:3]))
        browser.close()
    failed = U.results.count(False)
    print(f"\n{len(U.results) - failed}/{len(U.results)} passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
