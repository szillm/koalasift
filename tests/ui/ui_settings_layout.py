# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Visual check of the settings page: every section has the same width, the same left edge and
the same spacing (one shared class), at 1366x768, 1920x1080 and on a phone; no horizontal
scrolling. Screenshots go to the shots folder. No JavaScript errors."""
import sys

from playwright.sync_api import sync_playwright
from settle import settle  # noqa: E402

import ui_test as U

check = U.check
VIEWS = [("1366x768", {"width": 1366, "height": 768}, False), ("1920x1080", {"width": 1920, "height": 1080}, False),
         ("phone", {"width": 390, "height": 844}, True)]
MEASURE = """() => [...document.querySelectorAll('section.settings-section')].filter(s => s.offsetParent !== null).map(s => {
  const r = s.getBoundingClientRect(); return {id: s.dataset.testid || s.querySelector('h2')?.textContent || '?',
  x: r.left, w: r.width, top: r.top + window.scrollY, bottom: r.bottom + window.scrollY} })"""


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch()
        errors = []
        for name, vp, mobile in VIEWS:
            ctx = browser.new_context(viewport=vp, locale="de-DE", is_mobile=mobile, has_touch=mobile,
                                      device_scale_factor=2 if mobile else 1)
            page = ctx.new_page()
            page.on("pageerror", lambda e: errors.append(str(e)[:200]))
            page.goto(U.URL + "/")
            page.fill("input[autocomplete=username]", U.USER)
            page.fill("input[type=password]", U.PASS)
            page.click("button.btn.primary")
            settle(page, 1500)
            page.goto(U.URL + "/#/settings")
            page.wait_for_selector('[data-testid="settings-mqtt"]')
            page.wait_for_selector('[data-testid="settings-autoscan"]')
            settle(page, 800)
            secs = page.evaluate(MEASURE)
            check(f"{name}: all settings sections found", len(secs) >= 14, str([s["id"] for s in secs]))
            ws = [round(s["w"]) for s in secs]
            xs = [round(s["x"]) for s in secs]
            check(f"{name}: same width for every section", max(ws) - min(ws) <= 1,
                  str(sorted({(s['id'], round(s['w'])) for s in secs}, key=lambda t: t[1])[-4:]))
            check(f"{name}: same left edge", max(xs) - min(xs) <= 1, str(sorted(set(xs))))
            gaps = [round(b["top"] - a["bottom"]) for a, b in zip(secs, secs[1:])]
            check(f"{name}: same spacing between sections", gaps and max(gaps) - min(gaps) <= 1, str(gaps))
            sw = page.evaluate("[document.documentElement.scrollWidth, window.innerWidth]")
            check(f"{name}: no horizontal scrolling", sw[0] <= sw[1] + 1, str(sw))
            if mobile:
                check(f"{name}: sections use the screen width", min(ws) >= vp["width"] - 60, str(min(ws)))
            else:
                check(f"{name}: sections keep the reading width", max(ws) <= 760, str(max(ws)))
            U.shot(page, f"settings-layout-{name}")
            ctx.close()
        check("no uncaught JavaScript errors", not errors, str(errors[:3]))
        browser.close()
    failed = U.results.count(False)
    print(f"\n{len(U.results) - failed}/{len(U.results)} passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
