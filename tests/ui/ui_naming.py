# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Browser test for the file names of the album export (synthetic data only): the naming card
on the album page, ready-made patterns with live preview of the first five names, own template with
placeholder buttons, error for an unknown placeholder, saving, the export preview with folder
tree and new names; the library offers the same naming panel. No JavaScript errors."""
import json
import sys

from playwright.sync_api import sync_playwright
from settle import settle  # noqa: E402

import ui_test as U

check = U.check
H = {"Content-Type": "application/json", "X-KoalaSift": "1"}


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
        aid = None
        old = page.request.get(U.URL + "/api/album-export").json()["config"]
        # the old global "001_" prefix setting would be the fallback naming: off for this test
        page.request.put(U.URL + "/api/album-export", data=json.dumps({"prefix": False}), headers=H)
        try:
            items = page.request.get(U.URL + "/api/review?limit=50").json()["items"]
            ids = [f["id"] for f in items if f.get("media", "image") == "image"][:4]
            aid = page.request.post(U.URL + "/api/albums", data=json.dumps({"name": "UI Namen", "ids": ids}), headers=H).json()["id"]
            run(page, aid)
            check("no uncaught JavaScript errors", not errors, str(errors[:3]))
        finally:
            if aid:
                page.request.delete(U.URL + f"/api/albums/{aid}", headers=H)
            page.request.put(U.URL + "/api/album-export", data=json.dumps({"prefix": bool(old.get("prefix"))}), headers=H)
        browser.close()
    failed = U.results.count(False)
    print(f"\n{len(U.results) - failed}/{len(U.results)} passed")
    sys.exit(1 if failed else 0)


def first_name(page):
    return page.locator('[data-testid="naming-preview-item"] b').first.inner_text()


def run(page, aid):
    page.goto(U.URL + f"/#/albums?id={aid}")
    page.wait_for_selector('[data-testid="album-naming"]', timeout=15000)
    page.wait_for_selector('[data-testid="naming-preview-item"]', timeout=10000)
    check("naming card with live preview of the first names", page.locator('[data-testid="naming-preview-item"]').count() == 4)
    orig = page.locator('[data-testid="naming-preview-item"] .muted').first.inner_text()
    check("default: original name", first_name(page) == orig, f"{first_name(page)} vs {orig}")
    page.select_option('[data-testid="naming-preset"]', "nr_original")
    page.wait_for_function("() => document.querySelector('[data-testid=naming-preview-item] b')?.textContent.startsWith('001_')", timeout=5000)
    check("preset 'Nummer + Originalname': preview 001_…", first_name(page) == "001_" + orig, first_name(page))
    check("numbering options shown", page.locator('[data-testid="naming-digits"]').count() == 1 and page.locator('[data-testid="naming-numbering"]').count() == 1)
    page.select_option('[data-testid="naming-digits"]', "4")
    page.wait_for_function("() => document.querySelector('[data-testid=naming-preview-item] b')?.textContent.startsWith('0001_')", timeout=5000)
    check("four digits: 0001_…", first_name(page).startswith("0001_"))
    page.select_option('[data-testid="naming-preset"]', "custom")
    page.fill('[data-testid="naming-template"]', "")
    page.locator('[data-testid="naming-tokens"] button', has_text="{nr}").click()
    page.locator('[data-testid="naming-tokens"] button', has_text="{album}").click()
    val = page.input_value('[data-testid="naming-template"]')
    check("placeholder buttons build the template", val == "{nr}_{album}", val)
    page.wait_for_timeout(700)
    check("own template in the preview", first_name(page).startswith("0001_UI-Namen"), first_name(page))
    page.fill('[data-testid="naming-template"]', "{nope}")
    page.wait_for_selector('[data-testid="naming-error"]', timeout=5000)
    check("unknown placeholder: clear error", "nope" in page.locator('[data-testid="naming-error"]').inner_text())
    page.select_option('[data-testid="naming-preset"]', "nr_original")
    page.wait_for_timeout(500)
    page.click('[data-testid="naming-save"]')
    settle(page, 800)
    saved = page.request.get(U.URL + f"/api/albums/{aid}/naming").json()["naming"]
    check("naming saved with the album", saved["preset"] == "nr_original" and saved["digits"] == 4, str(saved))
    U.shot(page, "80-naming")
    # export preview: tree and new names
    page.goto(U.URL + "/#/albums")
    page.wait_for_selector('[data-testid="albums-export"]')
    if page.locator('[data-testid="export-preview"]').count():
        page.click('[data-testid="export-preview"]')
        page.wait_for_selector('[data-testid="export-plan"]', timeout=15000)
        txt = page.locator('[data-testid="export-plan"]').inner_text()
        check("export preview: folder tree and new names", page.locator('[data-testid="export-plan-tree"]').count() == 1
              and "0001_" + orig in txt, txt[:300])
    # library: same naming panel
    page.goto(U.URL + "/#/library")
    page.wait_for_selector('[data-testid="library-page"]')
    if page.locator('[data-testid="library-naming"]').count():
        page.click('[data-testid="library-naming"] summary')
        check("library: same naming panel", page.locator('[data-testid="library-naming-editor"] [data-testid="naming-preset"]').count() == 1)
    else:
        check("library: same naming panel", False, "missing")


if __name__ == "__main__":
    main()
