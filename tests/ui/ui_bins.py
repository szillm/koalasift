# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Browser test for the review basket area below the big view in review mode: previews fill
the height (several rows, no empty band), splitter with limits, collapse with a summary,
preview size S/M/L, remembered per browser (also without working localStorage), keyboard
unchanged, no thumbnails reloaded while dragging. Runs at 1366x768 and 1920x1080 on the
synthetic test library ("Fotos" scanned); only the review basket is changed and emptied again."""
import sys

from playwright.sync_api import sync_playwright

import ui_test as U

check = U.check
SB = 10   # px kept free for the horizontal scrollbar (BinStrip.svelte)


def login(page):
    page.goto(U.URL + "/")
    page.fill("input[autocomplete=username]", U.USER)
    page.fill("input[type=password]", U.PASS)
    page.click("button.btn.primary")
    page.wait_for_selector('[data-testid="nav"]')


def put(page, ids, b):
    page.evaluate("""async ([ids, b]) => fetch('/api/bins/put', {method: 'POST', headers: {'X-KoalaSift': '1',
                     'Content-Type': 'application/json'}, body: JSON.stringify({ids, bin: b})})""", [ids, b])


def geom(page):
    """Rows, tile size and empty band below the last row of the "To remove" column."""
    return page.evaluate("""() => {
      const box = document.querySelector('[data-testid=bin-remove] .thumbs');
      const th = [...box.querySelectorAll('.th')];
      const b = box.getBoundingClientRect();
      const ys = [...new Set(th.map(t => Math.round(t.getBoundingClientRect().top)))];
      const last = th.length ? Math.max(...th.map(t => t.getBoundingClientRect().bottom)) : b.top;
      const area = document.querySelector('[data-testid=bins-area] .strip');
      return {rows: ys.length, tile: th.length ? Math.round(th[0].getBoundingClientRect().height) : 0,
              band: Math.round(b.bottom - last), n: th.length,
              strip: area ? Math.round(area.getBoundingClientRect().height) : 0};
    }""")


def stage_h(page):
    return page.locator('[data-testid="lightbox-stage"]').bounding_box()["height"]


def drag(page, dy):
    s = page.locator('[data-testid="bins-splitter"]').bounding_box()
    x, y = s["x"] + s["width"] / 2, s["y"] + s["height"] / 2
    page.mouse.move(x, y)
    page.mouse.down()
    steps = max(4, int(abs(dy) / 20))
    for i in range(1, steps + 1):
        page.mouse.move(x, y + dy * i / steps)
    page.mouse.up()
    page.wait_for_timeout(250)


def run(browser, w, h, ids, broken_storage=False):
    tag = f"{w}x{h}"
    ctx = browser.new_context(viewport={"width": w, "height": h}, locale="de-DE")
    if broken_storage:
        # like a private window that refuses to store anything: writing throws
        ctx.add_init_script("Storage.prototype.setItem = function () { throw new Error('quota') };")
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)[:200]))
    login(page)
    U.open_review(page)
    page.wait_for_selector('[data-testid="bins-splitter"]')
    page.wait_for_timeout(600)
    if broken_storage:
        page.locator('[data-testid="bins-size-l"]').click()
        drag(page, -60)
        page.locator('[data-testid="bins-toggle"]').click()
        page.wait_for_timeout(300)
        check(f"{tag} without localStorage: collapse still works",
              page.locator('[data-testid="bins-collapsed-summary"]').is_visible())
        check(f"{tag} without localStorage: no page errors", not errors, str(errors[:3]))
        ctx.close()
        return

    g0 = geom(page)
    check(f"{tag}: previews fill the height (empty band <= {SB + 3} px)", g0["band"] <= SB + 3, str(g0))
    U.shot(page, f"40-bins-{tag}-default")

    # drag up: area grows, big view shrinks live, no thumbnail requested again
    # previews that were already shown must not be fetched again (newly visible ones may load)
    shown = set(page.evaluate("() => [...document.querySelectorAll('[data-testid=bins-area] img')]"
                              ".filter(i => i.complete && i.naturalWidth).map(i => i.src)"))
    thumb_reqs = []
    page.on("request", lambda r: thumb_reqs.append(r.url) if r.url in shown else None)
    s0 = stage_h(page)
    drag(page, -120)
    g1, s1 = geom(page), stage_h(page)
    check(f"{tag}: splitter makes the area higher", g1["strip"] >= g0["strip"] + 60, f"{g0['strip']} -> {g1['strip']}")
    check(f"{tag}: big view adapts", s1 <= s0 - 60, f"{s0} -> {s1}")
    check(f"{tag}: more rows or bigger previews", g1["rows"] > g0["rows"] or g1["tile"] > g0["tile"], f"{g0} -> {g1}")
    check(f"{tag}: still no empty band after dragging", g1["band"] <= SB + 3, str(g1))
    check(f"{tag}: no shown preview reloaded while dragging", shown and not thumb_reqs, f"{len(shown)} shown, {thumb_reqs[:3]}")
    U.shot(page, f"40-bins-{tag}-tall")

    # limits
    drag(page, -2000)
    gmax, smax = geom(page), stage_h(page)
    check(f"{tag}: maximum height leaves the big view usable", smax >= 170 and gmax["strip"] <= h * 0.5, f"stage {smax}, strip {gmax['strip']}")
    drag(page, 2000)
    gmin = geom(page)
    check(f"{tag}: minimum height keeps one row", gmin["rows"] >= 1 and 60 <= gmin["strip"] <= 90, str(gmin))
    page.locator('[data-testid="bins-splitter"]').dblclick()
    page.wait_for_timeout(250)

    # preview size
    page.locator('[data-testid="bins-size-s"]').click()
    page.wait_for_timeout(250)
    gs = geom(page)
    page.locator('[data-testid="bins-size-l"]').click()
    page.wait_for_timeout(250)
    gl = geom(page)
    check(f"{tag}: size L gives bigger previews than S", gl["tile"] > gs["tile"] and gl["band"] <= SB + 3, f"S {gs} L {gl}")
    U.shot(page, f"40-bins-{tag}-large")

    # keyboard unchanged (focus was on a button that has been blurred)
    n_keep = int(page.locator('[data-testid="bin-keep-count"]').inner_text().replace(".", ""))
    name1 = page.locator('[data-testid="lightbox"] .name').first.inner_text()
    page.keyboard.press("ArrowRight")
    page.wait_for_timeout(500)
    name2 = page.locator('[data-testid="lightbox"] .name').first.inner_text()
    check(f"{tag}: → still goes to the next picture", name1 != name2, f"{name1} -> {name2}")
    page.keyboard.press("k")
    page.wait_for_timeout(900)
    n_keep2 = int(page.locator('[data-testid="bin-keep-count"]').inner_text().replace(".", ""))
    check(f"{tag}: K still puts the picture into the basket", n_keep2 == n_keep + 1, f"{n_keep} -> {n_keep2}")

    # collapse
    s_open = stage_h(page)
    page.locator('[data-testid="bins-toggle"]').click()
    page.wait_for_timeout(300)
    summ = page.locator('[data-testid="bins-collapsed-summary"]')
    st = summ.inner_text() if summ.count() else ""
    check(f"{tag}: collapsed shows a slim bar with both counts", summ.is_visible() and str(n_keep2) in st
          and not page.locator('[data-testid="bin-remove"]').count(), st)
    check(f"{tag}: collapsed gives the big view the space", stage_h(page) > s_open + 40)
    check(f"{tag}: check button still reachable when collapsed",
          page.locator('[data-testid="bins-check-collapsed"]').is_visible())
    U.shot(page, f"40-bins-{tag}-collapsed")

    # remembered per browser
    drag_state = page.evaluate("() => ({h: localStorage.getItem('ks.bins.h'), c: localStorage.getItem('ks.bins.collapsed'),"
                               " s: localStorage.getItem('ks.bins.size')})")
    U.open_review(page)
    page.wait_for_timeout(400)
    check(f"{tag}: collapsed state remembered", page.locator('[data-testid="bins-collapsed-summary"]').is_visible(), str(drag_state))
    page.locator('[data-testid="bins-toggle"]').click()
    page.wait_for_timeout(300)
    gr = geom(page)
    check(f"{tag}: size remembered", page.locator('[data-testid="bins-size-l"]').get_attribute("aria-pressed") == "true")
    check(f"{tag}: height remembered", abs(gr["strip"] - gl["strip"]) <= 2, f"{gl['strip']} vs {gr['strip']}")
    check(f"{tag}: no page errors", not errors, str(errors[:3]))
    ctx.close()


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(viewport={"width": 1440, "height": 900})
        page = ctx.new_page()
        login(page)
        U.clear_bins(page)
        ids = U.open_review(page)
        check("review run has enough pictures", len(ids) >= 40, str(len(ids)))
        put(page, ids[2:32], "remove")
        put(page, ids[32:42], "keep")
        ctx.close()
        try:
            run(browser, 1366, 768, ids)
            run(browser, 1920, 1080, ids)
            run(browser, 1366, 768, ids, broken_storage=True)
        finally:
            ctx = browser.new_context()
            page = ctx.new_page()
            login(page)
            U.clear_bins(page)
            ctx.close()
        browser.close()
    failed = U.results.count(False)
    print(f"\n{len(U.results) - failed}/{len(U.results)} passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
