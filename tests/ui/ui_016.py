# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""0.16 in the browser:
  mobile mode: every page at 390x844 (phone), 820x1180 (tablet portrait), 1180x820 (tablet
    landscape) and 1366x768 (desktop): no horizontal scrolling, no cut-off buttons or fields,
    bottom navigation only on the phone, touch targets of at least 44 px there; a screenshot of
    every page in every view; "Ansicht: Mobil" switches a tablet to the phone layout;
  learning: tab "Unsichere Fälle", answer yes/no, the settings table of the categories;
  "more like this": page with similarity control and results;
  no uncaught JavaScript errors.
Run after e2e_016 (tags, CLIP vectors, events)."""
import json
import sys
import urllib.request

from playwright.sync_api import sync_playwright
from settle import settle  # noqa: E402

import ui_test as U

check = U.check
VIEWS = [("phone", {"width": 390, "height": 844}, True), ("tablet-portrait", {"width": 820, "height": 1180}, True),
         ("tablet-landscape", {"width": 1180, "height": 820}, True), ("desktop", {"width": 1366, "height": 768}, False)]
# in the order of the plan: review, cleanup, albums, inbox first, then the rest
PAGES = ["swipe", "review", "suggestions", "cleanup", "dupes", "basket", "albums", "inbox", "structure", "library",
         "events", "folders", "settings", "stats", "diagnose", "map", "search?q=Hund", "overview", "people", "log",
         "dates", "help"]
# everything visible that can be clicked or typed in must lie inside the screen (unless it sits in a
# container that scrolls sideways on purpose, like the tab bar)
CLIPPED = """() => {
  const W = window.innerWidth, out = [];
  const scrollsX = el => { for (let p = el.parentElement; p; p = p.parentElement) {
    const o = getComputedStyle(p).overflowX; if ((o === 'auto' || o === 'scroll') && p.scrollWidth > p.clientWidth + 1) return true;
    if (o === 'hidden' && p.scrollWidth > p.clientWidth + 1 && p !== document.body) return false } return false };
  for (const el of document.querySelectorAll('button, a[href], input, select, textarea')) {
    if (!el.offsetParent || el.closest('[aria-hidden=true], .sidebar, .lightbox, dialog:not([open])')) continue;
    const r = el.getBoundingClientRect(); if (r.width < 2 || r.height < 2) continue;
    if ((r.right > W + 1 || r.left < -1) && !scrollsX(el)) out.push((el.dataset.testid || el.tagName + ':' + (el.textContent || el.name || '').trim().slice(0, 20)) + '@' + Math.round(r.left) + '-' + Math.round(r.right));
  }
  return out.slice(0, 6) }"""
HSCROLL = """() => { const c = document.querySelector('.content');
  return {doc: document.documentElement.scrollWidth - window.innerWidth, content: c ? c.scrollWidth - c.clientWidth : 0} }"""
SMALL_TARGETS = """() => [...document.querySelectorAll('[data-testid=bottom-nav] a, [data-testid=bottom-nav] button, header button, header a[href]')]
  .filter(e => e.offsetParent).map(e => e.getBoundingClientRect()).filter(r => r.width > 2 && (r.height < 43.5 || r.width < 43.5)).length"""


def api(path):
    """GET through the test login (cookie jar of a small opener)."""
    rq = urllib.request.Request(U.URL + path, headers={"X-KoalaSift": "1"})
    return json.loads(OP.open(rq, timeout=60).read())


def login_api():
    global OP
    import http.cookiejar
    OP = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    rq = urllib.request.Request(U.URL + "/api/login", data=json.dumps({"username": U.USER, "password": U.PASS}).encode(),
                                headers={"Content-Type": "application/json", "X-KoalaSift": "1"}, method="POST")
    OP.open(rq, timeout=60)


def login(page):
    page.goto(U.URL + "/")
    page.fill("input[autocomplete=username]", U.USER)
    page.fill("input[type=password]", U.PASS)
    page.click("button.btn.primary")
    page.wait_for_selector('[data-testid="content"]')
    settle(page, 1500)


def main():
    login_api()
    some = api("/api/review?unreviewed=0&limit=20")["items"]
    img = next(f for f in some if f.get("media", "image") == "image")
    pages = PAGES + [f"similar?ids={img['id']}&min=0.6"]
    not_ok: dict[str, list[str]] = {}
    with sync_playwright() as p:
        browser = p.chromium.launch()
        errors = []
        for name, vp, mobile in VIEWS:
            ctx = browser.new_context(viewport=vp, locale="de-DE", is_mobile=mobile, has_touch=mobile,
                                      device_scale_factor=2 if mobile else 1)
            page = ctx.new_page()
            page.on("pageerror", lambda e, n=name: errors.append(f"{n}: {str(e)[:200]}"))
            login(page)
            for pg in pages:
                page.goto(f"{U.URL}/#/{pg}")
                page.wait_for_selector('[data-testid="content"]')
                settle(page, 1500)
                hs = page.evaluate(HSCROLL)
                cl = page.evaluate(CLIPPED)
                base = pg.split("?")[0]
                ok = hs["doc"] <= 1 and hs["content"] <= 1 and not cl
                if not ok:
                    not_ok.setdefault(base, []).append(name)
                check(f"{name} {base}: no sideways scrolling, nothing cut off", ok, f"{hs} {cl}")
                U.shot(page, f"m16-{name}-{base}")
            bn = page.locator('[data-testid="bottom-nav"]')
            if name == "phone":
                check(f"{name}: bottom navigation shown", bn.count() == 1 and bn.is_visible())
                page.goto(f"{U.URL}/#/albums")
                settle(page, 1000)
                check(f"{name}: touch targets at least 44 px (bottom bar, header)", page.evaluate(SMALL_TARGETS) == 0,
                      str(page.evaluate(SMALL_TARGETS)))
                check(f"{name}: mode and dry run stay visible in the header",
                      page.locator("header [data-testid^=workmode], header [data-testid*=dry]").count() >= 1)
                page.click('[data-testid="bnav-menu"]')
                settle(page, 600)
                check(f"{name}: menu opens the full navigation", page.locator("aside.sidebar").evaluate(
                    "e => e.getBoundingClientRect().left >= -1"))
                page.locator(".backdrop").click(position={"x": vp["width"] - 10, "y": 200})   # menu closes again
                settle(page, 500)
                page.click('[data-testid="bnav-inbox"]')
                settle(page, 800)
                check(f"{name}: bottom navigation goes to the inbox", "#/inbox" in page.url, page.url)
            else:
                check(f"{name}: no bottom navigation", bn.count() == 0)
            if name == "tablet-landscape":            # manual switch: phone layout on the tablet
                page.goto(f"{U.URL}/#/settings")
                page.wait_for_selector('[data-testid="settings-view"]')
                page.click('[data-testid="view-mobile"]')
                settle(page, 600)
                check(f"{name}: 'Mobil' gives the phone layout", page.evaluate("document.documentElement.classList.contains('ks-phone')")
                      and page.locator('[data-testid="bottom-nav"]').count() == 1)
                U.shot(page, f"m16-{name}-forced-mobile")
                page.reload()
                page.wait_for_selector('[data-testid="content"]')
                settle(page, 800)
                check(f"{name}: choice remembered on this device", page.evaluate("document.documentElement.classList.contains('ks-phone')"))
                page.goto(f"{U.URL}/#/settings")
                page.wait_for_selector('[data-testid="view-auto"]')
                page.click('[data-testid="view-auto"]')
                settle(page, 600)
                check(f"{name}: back to automatic", not page.evaluate("document.documentElement.classList.contains('ks-phone')"))
            ctx.close()

        # ---- learning and "more like this" (desktop)
        ctx = browser.new_context(viewport={"width": 1366, "height": 768}, locale="de-DE")
        page = ctx.new_page()
        page.on("pageerror", lambda e: errors.append(f"desktop: {str(e)[:200]}"))
        login(page)
        page.goto(f"{U.URL}/#/suggestions")
        page.wait_for_selector('[data-testid="sugg-tab-unsure"]')
        page.click('[data-testid="sugg-tab-unsure"]')
        page.wait_for_selector('[data-testid="unsure-panel"]')
        page.click('[data-testid="unsure-cat-meme"]')
        page.wait_for_selector('[data-testid="unsure-item"], [data-testid="unsure-empty"]')
        settle(page, 800)
        n_items = page.locator('[data-testid="unsure-item"]').count()
        check("unsure: pictures listed", n_items > 0, str(n_items))
        before = api("/api/learn/status")["categories"]["meme"]["examples"]
        page.locator('[data-testid="unsure-item"]').first.locator('[data-testid="unsure-no"]').click()
        settle(page, 800)
        page.locator('[data-testid="unsure-item"]').first.locator('[data-testid="unsure-yes"]').click()
        settle(page, 800)
        after = api("/api/learn/status")["categories"]["meme"]["examples"]
        check("unsure: two answers stored as examples", after == before + 2, f"{before} -> {after}")
        check("unsure: answered pictures leave the list", page.locator('[data-testid="unsure-item"]').count() <= max(0, n_items - 2) + 1)
        U.shot(page, "f16-unsure")
        page.goto(f"{U.URL}/#/settings")
        page.wait_for_selector('[data-testid="settings-learn"]')
        settle(page, 600)
        check("settings: learning table with five categories", page.locator('[data-testid^="learn-row-"]').count() == 5)
        page.locator('[data-testid="settings-learn"]').scroll_into_view_if_needed()
        U.shot(page, "f16-settings-learn")
        page.click('[data-testid="learn-reset-meme"]')
        settle(page, 400)
        if page.locator(".modal button.primary, [role=dialog] button.primary, button.danger").count():
            page.locator(".modal button.primary, [role=dialog] button.primary, button.danger").last.click()
        settle(page, 800)
        check("settings: reset empties the category", api("/api/learn/status")["categories"]["meme"]["examples"] == 0)
        page.goto(f"{U.URL}/#/similar?ids={img['id']}&min=0.6")
        page.wait_for_selector('[data-testid="similar-page"]')
        page.wait_for_selector('[data-testid="similar-tile"], [data-testid="similar-empty"]')
        settle(page, 800)
        n1 = page.locator('[data-testid="similar-tile"]').count()
        check("similar: results shown", n1 > 0, str(n1))
        check("similar: query picture shown", page.locator('[data-testid="similar-query"]').count() >= 1)
        page.locator('[data-testid="similar-min"]').fill("0.95")
        settle(page, 1200)
        n2 = page.locator('[data-testid="similar-tile"]').count()
        check("similar: stricter similarity control, fewer results", n2 <= n1, f"{n1} -> {n2}")
        U.shot(page, "f16-similar")
        ctx.close()
        check("no uncaught JavaScript errors", not errors, str(errors[:3]))
        browser.close()
    print("pages with findings: " + (", ".join(f"{k} ({'/'.join(v)})" for k, v in not_ok.items()) or "none"))
    failed = U.results.count(False)
    print(f"\n{len(U.results) - failed}/{len(U.results)} passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
