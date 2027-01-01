# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Browser test for duplicate videos, run after `tests/e2e_video_dupes.py --keep` (fixture folder
"Videodubletten" selected and scanned). Group labelled "same content", side-by-side comparison
with playable videos and their data (folder, name, date, duration, resolution, size, codec,
bit rate), keyboard (arrows, Del, K, O, B, Esc), review basket, apply (dry-run preview; undo is covered by e2e_video_dupes)."""
import os
import sys

from playwright.sync_api import sync_playwright
from settle import settle  # noqa: E402

import ui_test as U

check = U.check
VD = os.environ.get("KS_TEST_PREFIX", "testuser/files") + "/Videodubletten"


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
        U.clear_bins(page)
        page.goto(U.URL + "/#/dupes")
        page.wait_for_selector('.filters input[type=text]')
        page.locator('.filters input[type=text]').fill(VD)
        page.locator('.filters input[type=text]').dispatch_event("change")
        try:                                   # the filtered list can take a moment on a busy test machine
            page.wait_for_function("() => [...document.querySelectorAll('[data-testid=dupe-kind]')]"
                                   ".some(e => e.textContent.includes('inhaltsgleich'))", timeout=20000)
        except Exception:
            pass
        page.wait_for_timeout(500)
        kinds = page.locator('[data-testid="dupe-kind"]').all_inner_texts()
        check("video group labelled 'inhaltsgleich'", any("inhaltsgleich" in k for k in kinds), str(kinds))
        grp = page.locator('.group', has=page.locator('[data-testid="dupe-kind"]', has_text="inhaltsgleich")).first
        check("group shows the videos with duration badge", grp.locator('[data-testid="dupe-video"]').count() >= 4)
        grp.locator('[data-testid="dupe-compare-open"]').click()
        page.wait_for_selector('[data-testid="dupe-compare"]')
        settle(page, 1200)
        cols = page.locator('[data-testid="compare-item"]')
        n = cols.count()
        check("comparison shows every video of the group side by side", n >= 5, str(n))
        boxes = [cols.nth(i).bounding_box() for i in range(min(n, 4))]
        check("first videos next to each other (same row)", len({round(b["y"]) for b in boxes}) == 1, str(boxes))
        vids = page.locator('[data-testid="compare-video"]')
        check("playable video elements", vids.count() == n)
        meta = cols.first.inner_text()
        for label, testid in (("folder", "compare-folder"), ("name", "compare-name"), ("duration", "compare-duration"),
                              ("resolution", "compare-resolution"), ("codec", "compare-codec"), ("bit rate", "compare-bitrate")):
            v = cols.first.locator(f'[data-testid="{testid}"]').inner_text().strip()
            check(f"comparison data: {label}", v not in ("", "–"), v)
        check("full folder path with the source", "Videodubletten" in cols.first.locator('[data-testid="compare-folder"]').inner_text())
        check("suggested video marked", page.locator('[data-testid="compare-suggested"]').count() == 1)
        # playable: the test browser (Chromium without H.264) cannot decode MP4, so check what a
        # browser needs - a video element per item and the file served with range requests
        info = page.evaluate("""async () => {
          const v = [...document.querySelectorAll('[data-testid=compare-video]')];
          const src = v[0] && (v[0].currentSrc || v[0].src || v[0].querySelector('source')?.src);
          if (!src) return {n: v.length};
          const r = await fetch(src, {headers: {Range: 'bytes=0-99'}});
          return {n: v.length, status: r.status, type: r.headers.get('content-type'), range: r.headers.get('content-range')};
        }""")
        check("one playable video per item (range request answered)", info.get("n", 0) >= 2 and info.get("status") == 206
              and (info.get("type") or "").startswith("video/") and info.get("range"), str(info))
        U.shot(page, "27-video-compare")

        # keyboard: O keeps only the focused (first = suggested) one, K / Del toggle
        page.keyboard.press("o")
        page.wait_for_timeout(200)
        rm = page.locator('[data-testid="compare-item"].rm').count()
        check("O: keep only this one, all others marked for removal", rm == n - 1, f"{rm} of {n}")
        page.keyboard.press("ArrowRight")
        page.keyboard.press("k")
        page.wait_for_timeout(200)
        check("→ then K: second video kept again", page.locator('[data-testid="compare-item"].rm').count() == n - 2)
        page.keyboard.press("Delete")
        page.wait_for_timeout(200)
        check("Del: second video marked for removal again", page.locator('[data-testid="compare-item"].rm').count() == n - 1)
        toggle = cols.nth(1).locator('[data-testid="compare-toggle"]').inner_text()
        check("marker wording 'aussortieren' for a clean-up source", "aussortieren" in toggle, toggle)

        # B: decisions into the review basket
        page.keyboard.press("b")
        settle(page, 1200)
        cnt = page.evaluate("fetch('/api/bins').then(r => r.json()).then(b => [b.remove.length, b.keep.length])")
        check("B: decisions in the review basket (remove + keep)", cnt[0] == n - 1 and cnt[1] == 1, str(cnt))
        U.clear_bins(page)

        # Enter: apply the group, then undo from the toast
        page.keyboard.press("Enter")
        page.wait_for_timeout(600)
        if page.locator('.modal button.btn.danger').count():
            page.locator('.modal button.btn.danger').click()
        settle(page, 1500)
        dry = page.locator('.modal').count() and page.locator('.modal').inner_text()
        check("Enter: applying respects the dry run (preview shown)", bool(dry), str(dry)[:120])
        if page.locator('.modal').count():
            page.keyboard.press("Escape")
            page.wait_for_timeout(300)
        page.keyboard.press("Escape")
        page.wait_for_timeout(400)
        check("Esc closes the comparison", page.locator('[data-testid="dupe-compare"]').count() == 0)
        check("no uncaught JavaScript errors", not errors, str(errors[:3]))
        browser.close()
    failed = U.results.count(False)
    print(f"\n{len(U.results) - failed}/{len(U.results)} passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
