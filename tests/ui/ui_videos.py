# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Browser test for the video hints in "Clean up" (old #/videos links redirect there) and playback, run after tests/e2e_videos.py (synthetic
library with the generated clips, "Fotos" and "Sicherung" scanned). Read-only apart from
the review basket, which is emptied again."""
import json
import sys

from playwright.sync_api import sync_playwright

import ui_test as U

check = U.check
H = {"Content-Type": "application/json", "X-KoalaSift": "1"}
H264 = 'video/mp4; codecs="avc1.42E01E"'


def login(page):
    page.goto(U.URL + "/")
    page.fill("input[autocomplete=username]", U.USER)
    page.fill("input[type=password]", U.PASS)
    page.click("button.btn.primary")
    page.wait_for_selector('[data-testid="nav"]')
    page.evaluate("localStorage.removeItem('ks-src'); localStorage.removeItem('ks-videos-filter'); localStorage.removeItem('ks-media')")


def clear_bins(page):
    b = page.request.get(U.URL + "/api/bins").json()
    ids = [f["id"] for k in ("remove", "keep") for f in b[k]]
    if ids:
        page.request.post(U.URL + "/api/bins/put", data=json.dumps({"ids": ids, "bin": None}), headers=H)


def open_first(page):
    page.locator('[data-testid="video-tile"]').first.click()
    page.wait_for_selector('[data-testid="video-player"]', timeout=5000)


def plays(page):
    """Start the player and wait until the time advances; None when the browser has no H.264."""
    if not page.evaluate(f"document.createElement('video').canPlayType('{H264}')"):
        return None
    page.locator('[data-testid="video-player"]').evaluate("v => { v.muted = true; return v.play() }")
    page.wait_for_timeout(1500)
    return page.locator('[data-testid="video-player"]').evaluate("v => ({t: v.currentTime, rs: v.readyState, err: v.error && v.error.code})")


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(viewport={"width": 1440, "height": 900}, locale="de-DE")
        page = ctx.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)[:200]))
        ranges = []
        page.on("request", lambda r: ranges.append(r.headers.get("range")) if "/api/original/" in r.url else None)
        login(page)
        clear_bins(page)
        api = page.request.get(U.URL + "/api/videos").json()

        # ---- navigation: no separate videos section; the video hints are part of "Clean up"
        check("nav: no separate 'Videos' entry any more", page.locator('[data-testid="nav-videos"]').count() == 0)
        page.goto(U.URL + "/#/videos?filter=similar")
        page.wait_for_selector('[data-testid="media-filter"]')
        page.wait_for_timeout(500)
        check("old link #/videos?filter=similar leads to the duplicates with the filter 'Videos'",
              "#/dupes" in page.url and page.get_attribute('[data-testid="media-filter"]', "data-value") == "video", page.url)
        page.goto(U.URL + "/#/videos")
        page.wait_for_selector('[data-testid="videos-page"]')
        check("old link #/videos leads to the video hints in 'Clean up' (suggestions, filter 'Videos')",
              "#/suggestions" in page.url and page.get_attribute('[data-testid="media-filter"]', "data-value") == "video", page.url)
        page.wait_for_selector('[data-testid="video-tile"]')
        page.wait_for_timeout(800)
        check("videos page: no 'soon' info page", page.locator('[data-testid="soon-page"]').count() == 0)
        tiles = page.locator('[data-testid="video-tile"]')
        check("grid: one tile per video", tiles.count() == api["counts"]["all"] == 8, f"{tiles.count()} vs {api['counts']}")
        badges = page.locator('[data-testid="video-badge"]').all_inner_texts()
        check("grid: duration badge (m:ss) on every tile", len(badges) == 8 and all(":" in b for b in badges), str(badges))
        check("grid: posters loaded", page.locator('[data-testid="video-tile"] img.loaded').count() >= 7)
        tabs = page.locator('[data-testid="videos-tabs"] button').all_inner_texts()
        check("filters: all / very short / screen recordings / WhatsApp / duplicates with counts",
              [t.split(" · ")[0] for t in tabs] == ["Alle", "Sehr kurz", "Bildschirmaufnahmen", "WhatsApp", "Dubletten"]
              and all(" · " in t for t in tabs), str(tabs))
        U.shot(page, "30-videos")
        for f, n in (("short", 1), ("screen", 1), ("whatsapp", 1), ("similar", 4)):
            page.locator(f'[data-testid="videos-tab-{f}"]').click()
            page.wait_for_timeout(700)
            check(f"filter '{f}': {n} video(s)", page.locator('[data-testid="video-tile"]').count() == n,
                  str(page.locator('[data-testid="video-tile"]').count()))
        page.reload()
        page.wait_for_selector('[data-testid="video-tile"]')
        check("filter: choice survives a reload", page.locator('[data-testid="videos-tab-similar"]').get_attribute("class").find("active") >= 0)
        page.locator('[data-testid="videos-tab-all"]').click()
        page.wait_for_timeout(700)

        # ---- playback in the big view
        open_first(page)
        v = page.locator('[data-testid="video-player"]')
        src, poster = v.get_attribute("src"), v.get_attribute("poster")
        check("lightbox: <video controls> streams the original", src.startswith("/api/original/") and v.get_attribute("controls") is not None, src)
        check("lightbox: poster frame shown before playing", (poster or "").startswith("/api/preview/"), poster)
        check("lightbox: duration shown, no zoom button", page.locator('[data-testid="lightbox-video"]').count() == 1
              and ":" in page.locator('[data-testid="lightbox-video"]').inner_text())
        check("lightbox: video details in the info panel", page.locator('[data-testid="fileinfo-video"]').count() == 1
              and "fps" in page.locator('[data-testid="fileinfo-video"]').inner_text())
        res = plays(page)
        if res is None:
            # Playwright's Chromium has no H.264 decoder; the test falls back to Firefox below
            check("playback: this Chromium build has no H.264 (checked with Firefox below)", True)
        else:
            check("playback: time advances", res["t"] > 0.3 and not res["err"], str(res))
        check("playback: the browser loads the video with range requests", any(r and r.startswith("bytes=") for r in ranges), str(ranges[:3]))
        U.shot(page, "31-video-lightbox")
        page.keyboard.press("k")
        page.wait_for_timeout(700)
        kb = page.request.get(U.URL + "/api/bins").json()
        check("lightbox: K puts the video into 'Bleibt'", len(kb["keep"]) == 1 and kb["keep"][0]["media"] == "video", str(len(kb["keep"])))
        page.keyboard.press("Escape")
        clear_bins(page)

        # ---- selection -> review basket
        page.locator('[data-testid="video-tile"] .check').first.click()
        page.locator('[data-testid="videos-remove"]').click()
        page.wait_for_timeout(700)
        kb = page.request.get(U.URL + "/api/bins").json()
        check("selection: 'Wird entfernt' takes the video", len(kb["remove"]) == 1 and kb["remove"][0]["media"] == "video")
        page.goto(U.URL + "/#/basket")
        page.wait_for_timeout(1200)
        check("basket: video shown with play icon", page.locator('[data-testid="video-badge"], .th .play').count() >= 1)
        clear_bins(page)

        # ---- folder view, duplicates, review mode
        page.goto(U.URL + "/#/folder?path=" + "testuser/files/Fotos/Videos")
        page.wait_for_timeout(1500)
        check("folder view: videos with duration badge", page.locator('[data-testid="video-badge"]').count() == 6,
              str(page.locator('[data-testid="video-badge"]').count()))
        page.goto(U.URL + "/#/dupes")
        page.wait_for_timeout(1200)
        fld = page.locator('input[list="ks-folders"]').first
        fld.fill("testuser/files/Fotos/Videos")
        fld.press("Enter")
        fld.blur()
        page.wait_for_timeout(1500)
        check("duplicates: video badge and length", page.locator('[data-testid="dupe-video"]').count() >= 2
              and page.locator('[data-testid="dupe-duration"]').count() >= 2)
        page.goto(U.URL + "/#/review")
        page.wait_for_selector('[data-testid="review-filters"]')
        page.wait_for_timeout(1000)
        page.locator('[data-testid="review-folder"]').fill("testuser/files/Fotos/Videos")
        page.wait_for_timeout(1200)
        page.locator('[data-testid="review-start"]').click()
        page.wait_for_selector('[data-testid="lightbox"]')
        page.wait_for_timeout(1000)
        check("review mode: the video plays in the big view", page.locator('[data-testid="video-player"]').count() == 1)
        check("review mode: film strip shows posters with a play icon", page.locator('[data-testid="film-video"]').count() >= 3
              and page.locator('[data-testid="film-track"] img').count() >= 3)
        U.shot(page, "32-video-review")
        page.keyboard.press("Escape")
        check("no uncaught JavaScript errors", not errors, str(errors[:3]))
        browser.close()

        # ---- playback with Firefox (H.264 via the system codecs) when Chromium could not
        if res is None:
            try:
                fb = p.firefox.launch()
            except Exception as e:  # noqa: BLE001
                fb = None
                check("playback (Firefox): browser available", False, str(e)[:200])
            if fb:
                page = fb.new_context(viewport={"width": 1280, "height": 800}, locale="de-DE").new_page()
                login(page)
                page.goto(U.URL + "/#/videos")
                page.wait_for_selector('[data-testid="video-tile"]', timeout=15000)
                open_first(page)
                r2 = plays(page)
                check("playback (Firefox): time advances", r2 is not None and r2["t"] > 0.3 and not r2["err"], str(r2))
                fb.close()
    failed = U.results.count(False)
    print(f"\n{len(U.results) - failed}/{len(U.results)} passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
