# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Browser test for the swipe view on a phone (touch, 390 x 844; synthetic data): the phone
starts in the swipe view, swipe right = keep, left = sort out (both only into the basket), up =
album bottom sheet, tap = info, undo, filters (videos play), the next three pictures are loaded
ahead in phone size, "normal view" is remembered; a desktop browser starts normally. Every
decision is taken back at the end. No JavaScript errors."""
import json
import sys

from playwright.sync_api import sync_playwright
from settle import settle  # noqa: E402

import ui_test as U

check = U.check
H = {"Content-Type": "application/json", "X-KoalaSift": "1"}


def api(page, method, path, body=None):
    r = page.request.fetch(U.URL + path, method=method, headers=H, data=json.dumps(body) if body is not None else None)
    return r.json() if r.ok else None


def login(page):
    page.goto(U.URL + "/")
    page.fill("input[autocomplete=username]", U.USER)
    page.fill("input[type=password]", U.PASS)
    page.click("button.btn.primary")


def swipe(page, dx, dy):
    box = page.locator('[data-testid="swipe-stage"]').bounding_box()
    x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    page.mouse.move(x, y)
    page.mouse.down()
    for i in range(1, 9):
        page.mouse.move(x + dx * i / 8, y + dy * i / 8)
    page.mouse.up()
    page.wait_for_timeout(450)


def card_id(page):
    loc = page.locator('[data-testid="swipe-card"]')
    return int(loc.get_attribute("data-id")) if loc.count() else None


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch()
        # desktop: normal start page
        d = browser.new_page(viewport={"width": 1440, "height": 1000}, locale="de-DE")
        login(d)
        d.wait_for_selector('[data-testid="nav"]')
        d.wait_for_timeout(800)
        check("desktop: normal view at the start", "#/swipe" not in d.url and d.locator('[data-testid="swipe-page"]').count() == 0, d.url)
        d.close()

        ctx = browser.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True, locale="de-DE",
                                  device_scale_factor=3)
        page = ctx.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)[:200]))
        reqs = []
        page.on("request", lambda r: reqs.append(r.url))
        login(page)
        page.wait_for_selector('[data-testid="swipe-page"]', timeout=15000)
        check("phone: starts in the swipe view", "#/swipe" in page.url, page.url)
        decided, aid = [], None
        try:
            aid = api(page, "POST", "/api/albums", {"name": "UI Wischen"})["id"]
            run(page, reqs, decided, aid)
            check("no uncaught JavaScript errors", not errors, str(errors[:3]))
        finally:
            if decided:
                api(page, "POST", "/api/bins/put", {"ids": decided, "bin": None})
            if aid:
                api(page, "DELETE", f"/api/albums/{aid}")
        ctx.close()
        browser.close()
    failed = U.results.count(False)
    print(f"\n{len(U.results) - failed}/{len(U.results)} passed")
    sys.exit(1 if failed else 0)


def run(page, reqs, decided, aid):
    page.click('[data-testid="swipe-filter-all"]')
    page.wait_for_selector('[data-testid="swipe-card"]')
    page.wait_for_timeout(1200)
    small = [u for u in reqs if "/api/preview/" in u and "size=m" in u]
    check("phone-sized previews, next three loaded ahead", len(set(small)) >= 4, str(len(set(small))))
    check("no full-size originals loaded for pictures", not any("/api/original/" in u for u in reqs if "size" not in u)
          or page.locator('[data-testid="swipe-video"]').count() > 0)
    first = card_id(page)
    swipe(page, 220, 10)
    b = api(page, "GET", "/api/bins")
    keep_ids = {i["id"] for i in (b.get("keep") or [])}
    check("swipe right: into the basket as 'keep'", first in keep_ids, str(first))
    decided.append(first)
    second = card_id(page)
    check("next picture shown", second and second != first)
    swipe(page, -220, 10)
    b = api(page, "GET", "/api/bins")
    check("swipe left: into the basket as 'sort out' (nothing moved)", second in {i["id"] for i in (b.get("remove") or [])})
    decided.append(second)
    rv = api(page, "GET", "/api/review?unreviewed=0&limit=100000")
    check("nothing moved right away", any(f["id"] == second and f.get("status", "present") == "present" for f in rv["items"]))
    page.click('[data-testid="swipe-undo"]')
    page.wait_for_timeout(500)
    b = api(page, "GET", "/api/bins")
    check("undo: decision taken back, picture shown again", second not in {i["id"] for i in (b.get("remove") or [])}
          and card_id(page) == second, str(card_id(page)))
    third = card_id(page)
    swipe(page, 0, -220)
    check("swipe up: album bottom sheet", page.locator('[data-testid="swipe-sheet"]').is_visible())
    page.fill('[data-testid="swipe-sheet-search"]', "UI Wisch")
    page.locator('[data-testid="swipe-sheet-album"]').first.click()
    page.wait_for_timeout(600)
    al = api(page, "GET", f"/api/albums/{aid}")
    ids = {i["id"] for i in (al.get("items") or [])}
    check("album chosen in the sheet: picture added", third in ids, str(ids))
    page.click('[data-testid="swipe-undo"]')
    page.wait_for_timeout(500)
    al = api(page, "GET", f"/api/albums/{aid}")
    check("undo: picture out of the album again", third not in {i["id"] for i in (al.get("items") or [])})
    box = page.locator('[data-testid="swipe-stage"]').bounding_box()
    page.touchscreen.tap(box["x"] + box["width"] / 2, box["y"] + box["height"] / 3)
    page.wait_for_timeout(300)
    check("tap: info shown", page.locator('[data-testid="swipe-info"]').is_visible())
    page.click('[data-testid="swipe-keep"]')
    page.wait_for_timeout(400)
    decided.append(third)
    check("buttons work like swiping", third in {i["id"] for i in (api(page, "GET", "/api/bins").get("keep") or [])})
    # filters
    page.click('[data-testid="swipe-filter-video"]')
    settle(page, 1000)
    check("filter videos: video playable", page.locator('[data-testid="swipe-video"]').count() == 1
          and page.locator('[data-testid="swipe-video"]').get_attribute("controls") is not None)
    page.click('[data-testid="swipe-filter-noalbum"]')
    page.wait_for_selector('[data-testid="swipe-card"], [data-testid="swipe-empty"]')
    check("filter without album", page.locator('[data-testid="swipe-filters"] .active').inner_text().strip() == "Ohne Album")
    page.click('[data-testid="swipe-filter-inbox"]')
    page.wait_for_selector('[data-testid="swipe-card"], [data-testid="swipe-empty"]')
    check("filter inbox", page.locator('[data-testid="swipe-filters"] .active').inner_text().strip() == "Eingang")
    page.click('[data-testid="swipe-filter-all"]')
    # switch to the normal view, remembered
    page.click('[data-testid="swipe-desktop"]')
    page.wait_for_timeout(600)
    check("normal view chosen", "#/review" in page.url and page.locator('[data-testid="swipe-page"]').count() == 0, page.url)
    page.goto(U.URL + "/#/overview")
    page.reload()
    settle(page, 1500)
    check("normal view remembered on the phone", page.locator('[data-testid="swipe-page"]').count() == 0)
    page.goto(U.URL + "/#/review")
    page.wait_for_selector('[data-testid="review-swipe"]')
    page.click('[data-testid="review-swipe"]')
    page.wait_for_selector('[data-testid="swipe-page"]')
    check("back to the swipe view from review mode", "#/swipe" in page.url)


if __name__ == "__main__":
    main()
