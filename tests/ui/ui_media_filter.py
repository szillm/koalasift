# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Browser test for the media type filter "Alle / Fotos / Videos" (synthetic data only).
Run after `tests/e2e_video_dupes.py --keep` (video duplicates in the library).

The same segment buttons in the page head of duplicates, similar pictures, broken files,
suggestions, review, basket, album view, selection library and cleanup view, with the number
per type ("Alle 1.240 · Fotos 1.180 · Videos 60", German number format); the choice filters the
list, stays when the page changes and after a reload (remembered per browser), "Alle" resets
it; keys F / V / Shift+A (not in text fields); actions follow the filter: the basket
confirmation says that only videos are affected and finishing takes only the videos; no
JavaScript errors."""
import json
import sys

from playwright.sync_api import sync_playwright
from settle import settle  # noqa: E402

import ui_test as U

check = U.check
H = {"Content-Type": "application/json", "X-KoalaSift": "1"}
PAGES = [("dupes", "dupes"), ("dupes-similar", "dupes"), ("broken", "broken"), ("suggestions", "suggestions"),
         ("review", "review"), ("basket", "basket"), ("album", None), ("library", "library"), ("cleanup", "cleanup")]


def api(page, path):
    return page.request.get(U.URL + path).json()


def post(page, path, body):
    return page.request.post(U.URL + path, data=json.dumps(body), headers=H).json()


def seg(page):
    return page.locator('[data-testid="media-filter"]')


def value(page):
    return seg(page).get_attribute("data-value")


def nums(page):
    out = {}
    for m in ("all", "image", "video"):
        b = page.locator(f'[data-testid="media-{m}"] .n')
        out[m] = U.number(b.inner_text()) if b.count() else None
    return out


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
        page.evaluate("localStorage.removeItem('ks-media')")
        state = {}
        try:
            run(page, state)
            check("no uncaught JavaScript errors", not errors, str(errors[:3]))
        finally:
            page.evaluate("localStorage.removeItem('ks-media')")
            if state.get("album"):
                page.request.delete(U.URL + f"/api/albums/{state['album']}", headers=H)
            if state.get("ids"):
                post(page, "/api/bins/put", {"ids": state["ids"], "bin": None})
                post(page, "/api/reviewed/reset", {"scope": {"kind": "selection", "ids": state["ids"]}, "include_keep": True})
        browser.close()
    failed = U.results.count(False)
    print(f"\n{len(U.results) - failed}/{len(U.results)} passed")
    sys.exit(1 if failed else 0)


def open_page(page, name, state):
    if name == "album":
        page.goto(U.URL + f"/#/albums?id={state['album']}")
    else:
        page.goto(U.URL + f"/#/{name.split('-')[0]}")
    page.wait_for_selector('[data-testid="media-filter"]', timeout=15000)
    if name == "dupes-similar":
        page.locator("button", has_text="Ähnlich").first.click()
    settle(page, 900)


def run(page, state):
    items = api(page, "/api/review?unreviewed=1&limit=100000")["items"]
    img = next((x for x in items if x.get("media", "image") == "image" and not x.get("companion")), None)
    vid = next((x for x in items if x.get("media") == "video"), None)
    check("unreviewed photo and video available", img is not None and vid is not None)
    if not (img and vid):
        return
    state["ids"] = [img["id"], vid["id"]]
    post(page, "/api/bins/put", {"ids": state["ids"], "bin": "keep"})
    state["album"] = post(page, "/api/albums", {"name": "UI Medienfilter", "ids": state["ids"]})["id"]

    # ---- one segment control in the page head of every list page, with the number per type
    for name, _ in PAGES:
        open_page(page, name, state)
        s = seg(page)
        ok = s.count() == 1
        head = ok and s.evaluate("e => !!e.closest('.page-head, .head, header, .top')")
        txt = s.inner_text() if ok else ""
        check(f"{name}: 'Alle / Fotos / Videos' in the page head", ok and head and all(w in txt for w in ("Alle", "Fotos", "Videos")),
              txt.replace("\n", " "))
        n = nums(page) if ok else {}
        check(f"{name}: number per type (Alle = Fotos + Videos)", n and None not in n.values() and n["all"] == n["image"] + n["video"], str(n))
        if name == "dupes":
            dm = api(page, "/api/dupes?mode=all")["media_counts"]
            check("dupes: numbers like the server", n == dm, f"{n} vs {dm}")
        if name == "album":
            check("album: one photo and one video", n == {"all": 2, "image": 1, "video": 1}, str(n))
        if name == "basket":
            bm = api(page, "/api/bins")["media_counts"]
            check("basket: numbers like the server", n == bm, f"{n} vs {bm}")
    big = api(page, "/api/review?limit=100000")["media_counts"]
    open_page(page, "review", state)
    t = seg(page).inner_text()
    check("German number format with thousands dot (review)", big["all"] < 1000 or "." in t, t.replace("\n", " "))

    # ---- choice filters, stays across pages and after a reload, "Alle" resets
    open_page(page, "dupes", state)
    page.click('[data-testid="media-video"]')
    settle(page, 900)
    check("dupes: 'Videos' chosen", value(page) == "video"
          and page.locator('[data-testid="media-video"]').get_attribute("aria-pressed") == "true")
    kinds = page.locator('[data-testid="dupe-kind"]')
    vids = page.locator('[data-testid="dupe-video"]')
    check("dupes: only video groups listed", kinds.count() > 0 and vids.count() >= kinds.count(), f"{kinds.count()} groups / {vids.count()} video badges")
    open_page(page, "broken", state)
    check("filter stays when the page changes (broken)", value(page) == "video")
    page.reload()
    page.wait_for_selector('[data-testid="media-filter"]')
    check("filter stays after a reload (remembered per browser)", value(page) == "video"
          and page.evaluate("localStorage.getItem('ks-media')") == "video")
    open_page(page, "album", state)
    at = page.locator('[data-testid="album-tile"]')
    check("album: only the video with the filter 'Videos'", value(page) == "video" and at.count() == 1, f"{at.count()} tiles")
    page.click('[data-testid="media-all"]')
    page.wait_for_timeout(500)
    check("'Alle' resets the filter", value(page) == "all" and page.evaluate("localStorage.getItem('ks-media')") == "all")

    # ---- keys F / V / Shift+A, not while typing
    open_page(page, "broken", state)
    page.evaluate("document.activeElement && document.activeElement.blur()")
    page.keyboard.press("v")
    page.wait_for_timeout(200)
    check("key V: videos", value(page) == "video")
    page.keyboard.press("f")
    page.wait_for_timeout(200)
    check("key F: photos", value(page) == "image")
    page.keyboard.press("Shift+A")
    page.wait_for_timeout(200)
    check("key Shift+A: all", value(page) == "all")
    inp = page.locator("input[type=text], input[type=search], input:not([type])").first
    if inp.count():
        inp.click()
        page.keyboard.press("v")
        page.wait_for_timeout(200)
        check("key V in a text field does not change the filter", value(page) == "all")
        inp.fill("")
        page.keyboard.press("Escape")

    # ---- actions follow the filter: basket finish only for videos, with a note
    open_page(page, "basket", state)
    page.click('[data-testid="media-video"]')
    settle(page, 900)
    fin = page.locator('[data-testid="check-finish"]')
    check("basket check: finish button with the video filter", fin.count() == 1)
    if fin.count():
        fin.click()
        page.wait_for_selector(".modal")
        txt = page.locator(".modal").inner_text()
        check("confirmation says: only videos, photos stay unchanged",
              "Gilt nur für Videos" in txt and "Fotos bleiben unverändert" in txt, txt.replace("\n", " ")[:200])
        page.locator(".modal .btn.primary, .modal .btn.success").last.click()
        page.wait_for_timeout(1200)
        keep = {x["id"] for x in api(page, "/api/bins")["keep"]}
        check("finish with the filter 'Videos': the video left the basket, the photo stays",
              vid["id"] not in keep and img["id"] in keep, str(sorted(keep & set(state["ids"]))))
    page.click('[data-testid="media-all"]')
    U.shot(page, "70-media-filter-basket")


if __name__ == "__main__":
    main()
