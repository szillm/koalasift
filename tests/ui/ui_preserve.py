# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Browser test for the source mode "Preserve archive", run after `tests/e2e_preserve.py --keep`
(archive sources "Archiv Test" and "Archiv RO" next to the Nextcloud test library).
Checks: archive badge and mode switch with explanation in the sources form (new sources default
to "Clean up"), wording "Übernehmen / Nicht übernehmen" in the review mode for archive pictures,
mixed labels in the basket, apply button disabled with the reason when only archive pictures are
selected. Only the review basket is changed and emptied again; the wizard preselection is checked
in tests/ui/ui_wizard.py (fresh installation)."""
import os
import sys

from playwright.sync_api import sync_playwright
from settle import settle  # noqa: E402

import ui_test as U

check = U.check
ARCH = "Archiv Test"


def login(page):
    page.goto(U.URL + "/")
    page.fill("input[autocomplete=username]", U.USER)
    page.fill("input[type=password]", U.PASS)
    page.click("button.btn.primary")
    page.wait_for_selector('[data-testid="nav"]')


def api(page, method, path, body=None):
    return page.evaluate("""async ([m, p, b]) => {
        const r = await fetch(p, {method: m, headers: {'X-KoalaSift': '1', 'Content-Type': 'application/json'},
                                  body: b === null ? undefined : JSON.stringify(b)});
        return r.json();
    }""", [method, path, body])


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1440, "height": 900}, locale="de-DE")
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)[:200]))
        login(page)
        page.evaluate("localStorage.removeItem('ks-src')")
        srcs = api(page, "GET", "/api/sources")["items"]
        arch = next((s for s in srcs if s["name"] == ARCH), None)
        check("setup: archive source from e2e_preserve --keep present", arch is not None and arch["mode"] == "preserve", str(srcs)[:300])
        if not arch:
            return finish(browser, errors)
        prefix = arch["prefix"]
        nc_prefix = os.environ.get("KS_TEST_PREFIX", "testuser/files")
        afiles = api(page, "GET", f"/api/files?folder={prefix}/DCIM")["items"]
        nfiles = api(page, "GET", f"/api/files?folder={nc_prefix}/Fotos/Handy")["items"]
        api(page, "POST", "/api/bins/put", {"ids": [f["id"] for f in afiles], "bin": None})

        # ---- sources: badge, mode switch with explanation
        page.goto(U.URL + "/#/folders")
        page.wait_for_selector('[data-testid="source-row"]')
        settle(page, 800)
        row = page.locator('[data-testid="source-row"]', has_text=ARCH)
        check("sources: archive badge on the archive source", row.locator('[data-testid="source-archive"]').inner_text() == "Archiv bewahren")
        check("sources: badge only on the two archives, not on the library", page.locator('[data-testid="source-archive"]').count() == 2
              and page.locator('[data-testid="source-row"]').count() == 3)
        row.locator('[data-testid="source-edit"]').click()
        page.wait_for_selector('[data-testid="source-form"]')
        form = page.locator('[data-testid="source-form"]')
        check("source form: mode switch shows 'Archiv bewahren' selected",
              page.is_checked('[data-testid="source-mode-preserve"]') and not page.is_checked('[data-testid="source-mode-cleanup"]'))
        check("source form: info icon explains the mode", form.locator('[data-testid="term-source_mode"]').count() == 1)
        txt = form.inner_text()
        check("source form: both modes explained", "Aufräumen" in txt and "nichts verschoben" in txt, txt[:400])
        check("source form: writable archive explains replacing", page.locator('[data-testid="source-preserve-replace"]').is_visible())
        page.locator('[data-testid="source-mode-cleanup"]').check()
        page.wait_for_timeout(200)
        check("source form: switching to 'Aufräumen' hides the archive hint",
              page.locator('[data-testid="source-preserve-replace"]').count() == 0)
        U.shot(page, "26-source-mode")
        page.keyboard.press("Escape")
        page.wait_for_timeout(300)
        check("source form: closing without saving keeps the mode",
              next(s for s in api(page, "GET", "/api/sources")["items"] if s["name"] == ARCH)["mode"] == "preserve")
        if page.locator('[data-testid="source-form"]').count():
            page.reload()
            page.wait_for_selector('[data-testid="source-add"]')
        page.locator('[data-testid="source-add"]').click()
        page.wait_for_timeout(500)
        if page.locator('[data-testid="folder-browser"]').count():
            page.keyboard.press("Escape")
            page.wait_for_timeout(300)
        if page.locator('[data-testid="source-mode-cleanup"]').count():
            check("new source in an existing installation: 'Aufräumen' preselected",
                  page.is_checked('[data-testid="source-mode-cleanup"]'))
        page.reload()

        # ---- review mode over the archive: Include / Skip
        page.goto(U.URL + "/#/review")
        page.reload()
        page.wait_for_selector('[data-testid="review-filters"]')
        settle(page, 1000)
        page.locator('[data-testid="review-folder"]').fill(f"{prefix}/DCIM")
        settle(page, 1500)
        page.locator('[data-testid="review-start"]').click()
        page.wait_for_selector('[data-testid="lightbox"]')
        settle(page, 800)
        keep_t = page.locator('[data-testid="lightbox-keep"]').inner_text().strip()
        rem = page.locator('[data-testid="lightbox-remove"]')
        check("review in an archive: 'Übernehmen' instead of 'Behalten'", keep_t == "Übernehmen", keep_t)
        check("review in an archive: 'Nicht übernehmen' instead of 'Entfernen'", rem.inner_text().strip() == "Nicht übernehmen", rem.inner_text())
        check("review in an archive: hint that nothing is moved", "nichts verschoben" in (rem.get_attribute("title") or ""))
        rem.click()
        settle(page, 800)
        U.shot(page, "26-review-archive")
        head = page.locator('[data-testid="bin-remove"] b').first.inner_text()
        check("basket with archive and library: mixed column title", "nicht übernommen" in head and "entfernt" in head, head)
        page.keyboard.press("Escape")

        # ---- basket: only archive pictures selected -> apply disabled with the reason
        api(page, "POST", "/api/bins/put", {"ids": [f["id"] for f in afiles[:2]], "bin": "remove"})
        page.goto(U.URL + "/#/basket")
        page.reload()
        page.wait_for_selector('[data-testid="bins-overview"]')
        settle(page, 1000)
        page.locator('[data-testid="check-remove-all"]').click()
        page.wait_for_timeout(300)
        btn = page.locator('[data-testid="check-apply"]')
        check("basket: apply disabled when only archive pictures are selected", btn.is_disabled())
        check("basket: disabled button names the reason", "Archiv bewahren" in (btn.get_attribute("title") or ""), btn.get_attribute("title"))
        why = page.locator('[data-testid="check-preserved"]')
        check("basket: note how many stay as 'Nicht übernehmen'", why.count() == 1 and "Archiv bewahren" in why.inner_text(),
              why.inner_text() if why.count() else "")
        if nfiles:
            api(page, "POST", "/api/bins/put", {"ids": [nfiles[0]["id"]], "bin": "remove"})
            page.reload()
            page.wait_for_selector('[data-testid="bins-overview"]')
            settle(page, 1000)
            page.locator('[data-testid="check-remove-all"]').click()
            page.wait_for_timeout(300)
            check("basket mixed: apply counts only the library picture", btn.is_enabled() and "1" in btn.inner_text(), btn.inner_text())
            check("basket mixed: archive pictures reported as kept back", "2" in why.inner_text(), why.inner_text())
            U.shot(page, "26-basket-mixed")
        api(page, "POST", "/api/bins/put", {"ids": [f["id"] for f in afiles] + [f["id"] for f in nfiles[:1]], "bin": None})

        # ---- cleanup page: original kept after a replace in the archive, restore from there
        bad = next((x for x in api(page, "GET", "/api/broken?kind=with")["items"] if x["path"].startswith(prefix + "/")), None)
        cand = None
        if bad:
            cands = api(page, "GET", f"/api/broken/{bad['id']}/candidates")["candidates"]
            cand = next((c for c in cands if c["path"].startswith(nc_prefix + "/")), None)
        check("setup: broken archive picture with an intact copy", cand is not None)
        if cand:
            # the replace dialog in an archive source explains that replacing is rarely needed there
            page.goto(U.URL + "/#/broken")
            page.wait_for_selector(".list .item")
            settle(page, 800)
            item = page.locator(".list .item", has_text=ARCH).first
            if item.count():
                kept0 = api(page, "GET", "/api/cleanup/replaced")["count"]
                item.click()
                page.wait_for_selector('[data-testid="replace-btn"]')
                page.click('[data-testid="replace-btn"]')
                page.wait_for_selector(".modal")
                settle(page, 400)
                txt = page.inner_text(".modal")
                check("replace dialog in an archive source: note that replacing is rarely needed",
                      "In diesem Modus ist Ersetzen meist nicht nötig" in txt and "zusätzliche identische Datei" in txt, txt[:300])
                U.shot(page, "26-replace-note")
                page.locator(".modal button.btn:not(.danger):not(.primary)").first.click()
                settle(page, 400)
                check("replace dialog: cancel replaces nothing",
                      api(page, "GET", "/api/cleanup/replaced")["count"] == kept0)
                page.keyboard.press("Escape")
            else:
                check("broken list shows the archive picture", False)
            api(page, "PUT", "/api/prefs", {"dry_run": False, "first_write_ack": True})
            try:
                api(page, "POST", "/api/actions/replace", {"broken_id": bad["id"], "candidate_id": cand["id"], "confirm_unsure": True})
                page.goto(U.URL + "/#/cleanup")
                page.reload()
                page.wait_for_selector('[data-testid="archive-backups"]', timeout=10000)
                sec = page.locator('[data-testid="archive-group"]', has_text=ARCH).first
                whole = page.locator('[data-testid="archive-backups"]')
                check("cleanup page: section 'Ersetzte Originale' grouped by source, with path, date, size, copy, place",
                      "Ersetzte Originale" in whole.inner_text() and sec.locator('[data-testid="archive-backup"]').count() == 1
                      and "Ersetzt durch" in sec.inner_text() and ".koalasift/replaced/" in sec.inner_text(), sec.inner_text()[:300])
                check("cleanup page: total size on the sources shown", "Belegt auf den Quellen" in page.inner_text('[data-testid="archive-total"]'))
                check("cleanup page: connected source not marked offline", sec.locator('[data-testid="archive-offline"]').count() == 0)
                sec = page.locator('[data-testid="archive-group"]', has_text=ARCH).first
                check("cleanup page: delete for good offered", sec.locator('[data-testid="archive-delete"]').count() == 1)
                check("cleanup page: retention 'forever' by default", page.input_value('[data-testid="archive-keep"]') == "0")
                U.shot(page, "26-cleanup-archive")
                sec.locator('[data-testid="archive-restore"]').click()
                page.locator('.modal button.btn.danger').click()
                settle(page, 1500)
                check("cleanup page: original restored, the group of the archive is gone",
                      page.locator('[data-testid="archive-group"]', has_text=ARCH).count() == 0)
                left = [g for g in api(page, "GET", "/api/cleanup/replaced")["groups"] if g["name"] == ARCH]
                check("cleanup page: nothing kept any more for the archive", not left, str(left)[:200])
            finally:
                api(page, "PUT", "/api/prefs", {"dry_run": True})
        return finish(browser, errors)


def finish(browser, errors):
    check("no uncaught JavaScript errors", not errors, str(errors[:3]))
    browser.close()
    failed = U.results.count(False)
    print(f"\n{len(U.results) - failed}/{len(U.results)} passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
