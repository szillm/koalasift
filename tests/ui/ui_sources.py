# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Browser test for several sources, run after `tests/e2e_sources.py --keep` (second source
"USB Test" on /media/usb-renamed). Sources list with state, folder browser limited to the
allowed areas, source name in front of paths, source filter in the top bar."""
import os
import re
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
        page.evaluate("localStorage.removeItem('ks-src')")

        page.goto(U.URL + "/#/folders")
        page.wait_for_selector('[data-testid="source-row"]')
        settle(page, 800)
        rows = page.locator('[data-testid="source-row"]')
        check("sources: both sources listed with their state", rows.count() == 2
              and all(s == "verfügbar" for s in page.locator('[data-testid="source-state"]').all_inner_texts()),
              str(page.locator('[data-testid="sources"]').inner_text())[:300])
        usb = page.locator('[data-testid="source-row"]', has_text="USB Test")
        check("sources: the drive with type, role and path", "Ordner" in usb.inner_text() and "Sicherung" in usb.inner_text()
              and "/media/usb-renamed" in usb.inner_text(), usb.inner_text())
        check("folder tree: root of the drive shows the source name",
              page.locator('.tree .name', has_text="USB Test").count() >= 1)
        U.shot(page, "24-sources")

        page.locator('[data-testid="source-add"]').click()
        page.wait_for_selector('[data-testid="folder-browser"]')
        page.wait_for_timeout(600)
        dirs = page.locator('[data-testid="fb-dir"]').all_inner_texts()
        check("folder browser: starts with the allowed areas only", [d.strip() for d in dirs] == ["/library", "/mnt", "/media"], str(dirs))
        page.locator('[data-testid="fb-dir"]', has_text="/media").click()
        page.wait_for_timeout(600)
        check("folder browser: opens an area", page.locator('[data-testid="fb-path"]').inner_text() == "/media")
        used = page.locator('[data-testid="fb-dir"]', has_text="usb-renamed").inner_text()
        check("folder browser: marks folders already used as a source", "USB Test" in used, used)
        U.shot(page, "24-source-browser")
        page.keyboard.press("Escape")

        sel = page.locator('[data-testid="source-filter"]')
        opts = sel.locator("option").all_inner_texts()
        check("top bar: source filter with all sources", opts[:1] == ["Alle Quellen"] and "USB Test" in opts, str(opts))
        prefix = page.locator('[data-testid="source-row"]', has_text="USB Test").get_attribute("data-prefix")
        sel.select_option(prefix)
        page.goto(U.URL + "/#/review")
        page.reload()
        page.wait_for_selector('[data-testid="review-count"]')
        page.wait_for_timeout(1200)
        cnt = page.locator('[data-testid="review-count"]').inner_text()
        check("source filter: the click-through counts only the drive", re.search(r"von\s*4\b", cnt) is not None, cnt)

        page.goto(U.URL + f"/#/folder?path={prefix}/DCIM")
        page.wait_for_selector(".tile")
        page.locator(".tile").first.click()
        page.wait_for_selector('[data-testid="lightbox"]')
        page.wait_for_timeout(600)
        if not page.locator('[data-testid="fileinfo-path"]').count():
            page.keyboard.press("i")
            page.wait_for_timeout(300)
        path = page.locator('[data-testid="fileinfo-path"]').inner_text()
        folder = page.locator('[data-testid="lightbox-folder"]').inner_text()
        check("paths with the source name in front", path.startswith("USB Test · /DCIM/") and folder == "USB Test · /DCIM", f"{path} | {folder}")
        U.shot(page, "24-source-path")
        page.keyboard.press("Escape")
        page.locator('[data-testid="source-filter"]').select_option("*")
        page.wait_for_timeout(500)
        check("source filter can be reset", page.evaluate("localStorage.getItem('ks-src')") is None)
        check("no uncaught JavaScript errors", not errors, str(errors[:3]))
        browser.close()
    failed = U.results.count(False)
    print(f"\n{len(U.results) - failed}/{len(U.results)} passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
