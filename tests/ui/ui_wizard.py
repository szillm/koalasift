# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Browser test on a FRESH instance without Nextcloud (tests/thirdparty_fresh.sh): first-run
setup in English (browser language), the setup wizard (welcome, source with the suggested
/photos folder, dry run, workflow), then the main pages - no Nextcloud term anywhere.

Env: KS_URL, KS_USER, KS_PASS (the account is created by this test).
"""
import re
import sys

from playwright.sync_api import sync_playwright
from settle import settle  # noqa: E402

import ui_test as U

check = U.check
PAGES = ["overview", "folders", "broken", "dupes", "review", "basket", "cleanup", "settings"]
NC = re.compile(r"nextcloud|\bocc\b|www-data|33:0|files:scan", re.I)


def visible(page):
    return page.evaluate("document.body.innerText")


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1440, "height": 900}, locale="en-US")
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)[:200]))

        # ---- first-run setup, in English because the browser is English
        page.goto(U.URL + "/")
        page.wait_for_selector('[data-testid="setup"]')
        check("setup page in English", "First-time setup" in visible(page) and "Create user" in visible(page), visible(page)[:200])
        check("language switch on the setup page", page.locator('[data-testid="lang-switch"]').count() == 1)
        page.fill("input[autocomplete=username]", U.USER)
        pw = page.locator("input[autocomplete=new-password]")
        pw.nth(0).fill(U.PASS)
        pw.nth(1).fill(U.PASS)
        page.click('[data-testid="setup"] button.btn.primary')

        # ---- wizard
        page.wait_for_selector('[data-testid="wizard"]', timeout=15000)
        step = lambda: page.get_attribute('[data-testid="wizard-step"]', "data-step")  # noqa: E731
        check("wizard opens after the first login", step() == "welcome")
        check("wizard: no Nextcloud on the welcome step", not NC.search(visible(page)), visible(page)[:300])
        U.shot(page, "wizard-1-welcome")
        page.click('[data-testid="wizard-next"]')
        page.wait_for_timeout(600)
        check("wizard: source step", step() == "source")
        check("wizard: suggests /photos", page.inner_text('[data-testid="wizard-source-path"]').strip() == "/photos")
        check("wizard: name prefilled from the folder", page.input_value('[data-testid="wizard-source-name"]') == "photos")
        check("wizard: no Nextcloud type offered for a plain folder",
              page.locator('[data-testid="wizard-kind"]').count() == 0 and not NC.search(visible(page)), visible(page)[:400])
        check("wizard: info icon explains the role", page.locator('[data-testid="term-role"]').count() >= 1)
        check("wizard: asks for the mode of the source", page.locator('[data-testid="wizard-mode"]').is_visible()
              and page.locator('[data-testid="term-source_mode"]').count() == 1)
        check("wizard: 'Preserve archive' is preselected for a new installation",
              page.is_checked('[data-testid="wizard-mode-preserve"]') and not page.is_checked('[data-testid="wizard-mode-cleanup"]'))
        check("wizard: both modes explained in English", "Preserve archive" in visible(page) and "Clean up" in visible(page))
        page.fill('[data-testid="wizard-source-name"]', "Photos")
        U.shot(page, "wizard-2-source")
        page.click('[data-testid="wizard-add-source"]')
        page.wait_for_selector('[data-testid="wizard-added"], [data-testid="wizard-error"]', timeout=20000)
        if page.locator('[data-testid="wizard-error"]').count():
            U.shot(page, "wizard-2-error")
            check("wizard: adding the source works", False, page.inner_text('[data-testid="wizard-error"]'))
            print(f"\n{len(U.results) - results_failed()}/{len(U.results)} passed")
            sys.exit(1)
        check("wizard: source added", step() == "dryrun" and "Photos" in page.inner_text('[data-testid="wizard-added"]'))
        check("wizard: dry run is on", page.is_checked('[data-testid="wizard-dry"]'))
        me = page.request.get(U.URL + "/api/me").json()
        check("wizard: the chosen mode becomes the work mode (header)", me.get("work_mode") == "preserve", str(me.get("work_mode")))
        U.shot(page, "wizard-3-dryrun")
        page.click('[data-testid="wizard-next"]')
        page.wait_for_selector('[data-testid="wizard-step"][data-step="analysis"]', timeout=5000)
        page.wait_for_selector('[data-testid="wizard-analysis-video"]', timeout=5000)
        check("wizard: analyses preset 'recommended' (all but video)",
              page.is_checked('[data-testid="wizard-analysis-faces"]') and not page.is_checked('[data-testid="wizard-analysis-video"]'))
        check("wizard: privacy note at sensitive content and OCR",
              page.locator('[data-testid="wizard-privacy-sensitive"]').count() == 1 and page.locator('[data-testid="wizard-privacy-ocr"]').count() == 1)
        U.shot(page, "wizard-3b-analysis")
        page.click('[data-testid="wizard-next"]')
        page.wait_for_selector('[data-testid="wizard-step"][data-step="flow"]', timeout=5000)
        check("wizard: workflow step", step() == "flow")
        U.shot(page, "wizard-4-flow")
        page.click('[data-testid="wizard-finish"]')
        page.wait_for_selector('[data-testid="nav"]', timeout=15000)
        settle(page, 1500)
        check("wizard closed, folders page open", page.locator('[data-testid="wizard"]').count() == 0 and "#/folders" in page.url,
              page.url)
        me = page.evaluate("fetch('/api/me',{headers:{'X-KoalaSift':'1'}}).then(r=>r.json())")
        check("wizard saved: done, dry run on, one folder source",
              me["wizard_done"] and me["dry_run"] and [x["kind"] for x in me["libraries"]] == ["folder"], str(me)[:300])
        check("wizard saved: the source is an archive (mode preserve)",
              [x.get("mode") for x in me["libraries"]] == ["preserve"], str(me["libraries"])[:300])

        # ---- wait for the listing the wizard started, then the pages
        for _ in range(120):
            j = page.evaluate("fetch('/api/jobs/current',{headers:{'X-KoalaSift':'1'}}).then(r=>r.json())")["job"]
            if j and j["kind"] == "list" and j["status"] != "running":
                break
            page.wait_for_timeout(1000)
        page.reload()
        page.wait_for_selector('[data-testid="nav"]')
        check("no wizard after reload", page.locator('[data-testid="wizard"]').count() == 0)
        for name in PAGES:
            page.goto(U.URL + "/#/" + name)
            page.wait_for_timeout(1200)
            txt = visible(page)
            hits = sorted({m.group(0) for m in NC.finditer(txt)})
            check(f"page {name}: no Nextcloud terms", not hits, str(hits))
        page.goto(U.URL + "/#/cleanup")
        settle(page, 1000)
        check("cleanup page: hint for other indexing apps instead of occ",
              page.locator('[data-testid="other-apps-hint"]').count() == 1 and page.locator('[data-testid="occ-why"]').count() == 0)
        page.goto(U.URL + "/#/settings")
        page.wait_for_timeout(1000)
        check("settings: language section", page.locator('[data-testid="settings-language"]').count() == 1)
        U.shot(page, "wizard-5-settings")
        check("no JavaScript errors", not errors, str(errors[:3]))
        browser.close()
    failed = results_failed()
    print(f"\n{len(U.results) - failed}/{len(U.results)} passed")
    sys.exit(1 if failed else 0)


def results_failed():
    return sum(1 for r in U.results if not r)


if __name__ == "__main__":
    main()
