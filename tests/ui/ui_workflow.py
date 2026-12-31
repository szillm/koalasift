# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Browser test for the album workflow (synthetic data only; events must be built):
right sidebar in the viewer with the tabs Info / Alben (tab and width remembered), album list
with search, new album, rename in place, shortcut 1-9 (assignable, the key puts the picture in,
toast with undo); organizing: a whole event and a single picture dragged onto an album, a
picture dragged onto a suggested album creates it; old video addresses lead to the new place.
Albums created by the test are removed. No JavaScript errors."""
import json
import sys

from playwright.sync_api import sync_playwright

import ui_test as U

check = U.check
H = {"Content-Type": "application/json", "X-KoalaSift": "1"}


def api(page, method, path, body=None):
    r = page.request.fetch(U.URL + path, method=method, headers=H, data=json.dumps(body) if body is not None else None)
    return r.json() if r.ok else None


def total(page, aid):
    return (api(page, "GET", f"/api/albums/{aid}") or {}).get("total", -1)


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
        before = {a["id"] for a in api(page, "GET", "/api/albums")["items"]}
        try:
            run(page)
            check("no uncaught JavaScript errors", not errors, str(errors[:3]))
        finally:
            for a in api(page, "GET", "/api/albums")["items"]:
                if a["id"] not in before:
                    api(page, "DELETE", f"/api/albums/{a['id']}")
            page.evaluate("() => { for (const k of ['ks-media', 'ks-side-tab', 'ks-side-w']) localStorage.removeItem(k) }")
        browser.close()
    failed = U.results.count(False)
    print(f"\n{len(U.results) - failed}/{len(U.results)} passed")
    sys.exit(1 if failed else 0)


def row(scope, name):
    return scope.locator('[data-testid="ap-album"]', has_text=name)


def run(page):
    a1 = api(page, "POST", "/api/albums", {"name": "UI W Eins"})["id"]
    a2 = api(page, "POST", "/api/albums", {"name": "UI W Zwei"})["id"]
    api(page, "PUT", f"/api/albums/{a1}", {"keyslot": 1})

    # ---- viewer sidebar
    page.goto(U.URL + "/#/review")
    page.wait_for_selector('[data-testid="review-start"]')
    page.click('[data-testid="review-start"]')
    lb = page.locator('[data-testid="lightbox"]')
    lb.wait_for()
    if not page.locator('[data-testid="side-tabs"]').is_visible():
        page.click('[data-testid="info-toggle"]')
    page.wait_for_selector('[data-testid="side-tabs"]')
    check("viewer sidebar: tabs Info and Alben", page.locator('[data-testid="side-tab-info"]').is_visible()
          and page.locator('[data-testid="side-tab-albums"]').is_visible())
    page.click('[data-testid="side-tab-albums"]')
    page.wait_for_selector('[data-testid="ap-album"]')
    check("album tab lists the albums", row(lb, "UI W Eins").count() == 1 and row(lb, "UI W Zwei").count() == 1)
    check("shortcut shown at the album", row(lb, "UI W Eins").locator('[data-testid="ap-key"]').inner_text().strip() == "1")

    page.keyboard.press("1")
    # in the big view the note is one line in its header (toast-inline), not the toast box
    page.wait_for_selector('[data-testid="toast-inline"]:has-text("UI W Eins")', timeout=5000)
    check("key 1 puts the picture into the album with shortcut 1", total(page, a1) == 1, str(total(page, a1)))
    page.locator('[data-testid="toast-inline"]:has-text("UI W Eins") [data-testid="toast-inline-action"]').first.click()
    page.wait_for_timeout(600)
    check("toast: undo takes it out again", total(page, a1) == 0, str(total(page, a1)))

    row(lb, "UI W Zwei").locator('[data-testid="ap-add"]').click()
    page.wait_for_timeout(600)
    check("click on an album adds the shown picture", total(page, a2) == 1, str(total(page, a2)))

    page.fill('[data-testid="ap-search"]', "Zwei")
    check("search filters the albums", row(lb, "UI W Eins").count() == 0 and row(lb, "UI W Zwei").count() == 1)
    page.fill('[data-testid="ap-search"]', "")

    page.click('[data-testid="ap-new"]')
    page.fill('[data-testid="ap-new-name"]', "UI W Neu")
    page.click('[data-testid="ap-new-save"]')
    page.wait_for_timeout(800)
    new = next((a for a in api(page, "GET", "/api/albums")["items"] if a["name"] == "UI W Neu"), None)
    check("+ Neues Album: created with the shown picture", new is not None and total(page, new["id"]) == 1)

    row(lb, "UI W Zwei").locator('[data-testid="ap-rename"]').click()
    page.fill('[data-testid="ap-rename-input"]', "UI W Zwei neu")
    page.keyboard.press("Enter")
    page.wait_for_timeout(600)
    check("rename in place", api(page, "GET", f"/api/albums/{a2}")["name"] == "UI W Zwei neu")

    row(lb, "UI W Zwei neu").locator('[data-testid="ap-slot"]').select_option("1")
    page.wait_for_timeout(600)
    ks = {a["id"]: a.get("keyslot") for a in api(page, "GET", "/api/albums")["items"]}
    check("shortcut reassigned: each digit only once", ks.get(a2) == 1 and not ks.get(a1), str({a1: ks.get(a1), a2: ks.get(a2)}))

    h = page.locator('[data-testid="side-resize"]').bounding_box()
    w0 = page.evaluate("() => localStorage.getItem('ks-side-w')")
    page.mouse.move(h["x"] + h["width"] / 2, h["y"] + 200)
    page.mouse.down()
    page.mouse.move(h["x"] - 120, h["y"] + 200, steps=5)
    page.mouse.up()
    w1 = page.evaluate("() => localStorage.getItem('ks-side-w')")
    check("sidebar width can be dragged and is remembered", w1 and w1 != w0 and int(w1) > int(w0 or 340), f"{w0} -> {w1}")
    page.keyboard.press("Escape")
    page.reload()
    page.wait_for_selector('[data-testid="review-start"]')
    page.click('[data-testid="review-start"]')
    page.wait_for_selector('[data-testid="side-tabs"]')
    check("tab Alben remembered after reload", "active" in (page.get_attribute('[data-testid="side-tab-albums"]', "class") or ""))
    page.keyboard.press("Escape")

    # ---- organizing: drag and drop
    evs = sorted(api(page, "GET", "/api/events")["items"], key=lambda e: e["n"])
    if not evs:
        check("events built", False)
        return
    page.goto(U.URL + "/#/events")
    page.wait_for_selector('[data-testid="event-card"]')
    side = page.locator('[data-testid="organize-albums"]')
    side.locator('[data-testid="ap-album"]').first.wait_for()
    n0 = total(page, a1)
    card = page.locator('[data-testid="event-card"]', has=page.locator('[data-testid="event-card-title"]', has_text=evs[0]["title"])).first
    card.drag_to(row(side, "UI W Eins"))
    page.wait_for_timeout(1000)
    check("whole event dragged onto an album", total(page, a1) > n0, f"{n0} -> {total(page, a1)}")
    check("toast after the drop", page.locator('[data-testid="toast"]:has-text("UI W Eins")').count() >= 1)

    big = evs[-1]
    page.goto(U.URL + f"/#/events?id={big['id']}")
    page.wait_for_selector('[data-testid="organize-filter"]')
    page.click('[data-testid="organize-all"]')
    page.wait_for_selector('[data-testid="event-tile"]')
    side = page.locator('[data-testid="organize-albums"]')
    side.locator('[data-testid="ap-album"]').first.wait_for()
    n2 = total(page, a2)
    page.locator('[data-testid="event-tile"]').nth(1).drag_to(row(side, "UI W Zwei neu"))
    page.wait_for_timeout(1000)
    check("single picture dragged onto an album", total(page, a2) == n2 + 1, f"{n2} -> {total(page, a2)}")

    page.locator('[data-testid="event-tile"]').nth(2).click(modifiers=["Control"])
    page.locator('[data-testid="event-tile"]').nth(3).click(modifiers=["Control"])
    n2 = total(page, a2)
    page.locator('[data-testid="event-tile"]').nth(2).drag_to(row(side, "UI W Zwei neu"))
    page.wait_for_timeout(1000)
    check("selection (Ctrl) dragged onto an album", total(page, a2) == n2 + 2, f"{n2} -> {total(page, a2)}")

    props = side.locator('[data-testid="ap-proposal"]')
    if props.count():
        names = {a["name"] for a in api(page, "GET", "/api/albums")["items"]}
        page.locator('[data-testid="event-tile"]').nth(4).drag_to(props.first)
        page.wait_for_timeout(1000)
        names2 = {a["name"] for a in api(page, "GET", "/api/albums")["items"]}
        check("picture dropped onto a suggested album creates it", len(names2 - names) == 1, str(names2 - names))
    else:
        check("suggested albums listed in the sidebar", False, "no proposals")

    # ---- old video addresses
    page.goto(U.URL + "/#/videos?filter=similar")
    page.wait_for_timeout(800)
    check("#/videos?filter=similar leads to the duplicates with filter Videos",
          page.evaluate("() => location.hash").startswith("#/dupes") and page.evaluate("() => localStorage.getItem('ks-media')") == "video",
          page.evaluate("() => location.hash"))
    page.goto(U.URL + "/#/videos")
    page.wait_for_timeout(800)
    check("#/videos leads to the suggestions with the video notes", page.evaluate("() => location.hash").startswith("#/suggestions")
          and page.locator('[data-testid="videos-page"]').count() == 1)


if __name__ == "__main__":
    main()
