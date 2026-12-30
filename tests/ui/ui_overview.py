# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Browser test: the Overview (dashboard) renders with numbers and without errors.
Regression test for 0.10.1 (the overview stayed empty when /api/stats failed). Run after
`tests/e2e_bigfile.py --keep` to cover large broken files, or on its own."""
import sys

from playwright.sync_api import sync_playwright

import ui_test as U

check = U.check


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1366, "height": 768}, locale="de-DE")
        errors, failed_api = [], []
        page.on("pageerror", lambda e: errors.append(str(e)[:200]))
        page.on("console", lambda m: m.type == "error" and errors.append(m.text[:200]))
        page.on("response", lambda r: "/api/" in r.url and r.status >= 500 and failed_api.append(f"{r.status} {r.url}"))
        page.goto(U.URL + "/")
        page.fill("input[autocomplete=username]", U.USER)
        page.fill("input[type=password]", U.PASS)
        page.click("button.btn.primary")
        page.wait_for_selector('[data-testid="nav"]')
        errors.clear()                     # the 401 of the login page itself does not count
        page.goto(U.URL + "/#/")
        page.wait_for_selector('[data-testid="flow"]', timeout=15000)
        page.wait_for_selector('[data-testid="kpi-broken"]', timeout=15000)
        page.wait_for_timeout(800)
        kpi = page.locator('[data-testid="kpi-broken"]').inner_text().strip()
        check("overview: shows the workflow steps", page.locator('[data-testid^="flow-"]').count() >= 5)
        check("overview: broken pictures counted (a number)", kpi.replace(".", "").replace(" ", "").isdigit(), kpi)
        check("overview: reviewed counter filled", page.locator('[data-testid="flow-reviewed"]').count() == 1)
        check("overview: no API answer with a server error", not failed_api, str(failed_api[:3]))
        check("overview: no JavaScript or console errors", not errors, str(errors[:3]))
        U.shot(page, "01-overview")
        browser.close()
    failed = U.results.count(False)
    print(f"\n{len(U.results) - failed}/{len(U.results)} passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
