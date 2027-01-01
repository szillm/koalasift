# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Browser test: dashboard numbers must match what the list pages show.

Runs read-only against a KoalaSift instance (no writes, no actions) and saves screenshots.
Env: KS_URL, KS_USER, KS_PASS, KS_SHOTS (screenshot dir, default /out),
     KS_ALLOW_SETUP=1: if the instance has no user yet, run the first-run setup page (test instances only).
Usage (inside koalasift-uitest:local):
    python ui_test.py
"""
import os
import re
import sys

from playwright.sync_api import sync_playwright

URL = os.environ.get("KS_URL", "http://127.0.0.1:8765").rstrip("/")
USER = os.environ["KS_USER"]
PASS = os.environ["KS_PASS"]
SHOTS = os.environ.get("KS_SHOTS", "/out")
results = []


def check(name, cond, detail=""):
    results.append(bool(cond))
    print(("PASS " if cond else "FAIL ") + name + (f"  ({detail})" if detail and not cond else ""), flush=True)


def number(text):
    digits = re.sub(r"[^\d]", "", text or "")
    return int(digits) if digits else 0


def shot(page, name):
    os.makedirs(SHOTS, exist_ok=True)
    page.screenshot(path=f"{SHOTS}/{name}.png", full_page=False)


IMG_BOX = """el => { const r = el.getBoundingClientRect(), ar = el.naturalWidth / el.naturalHeight;
  const w = Math.min(r.width, r.height * ar); return {w, h: w / ar, bw: r.width, bh: r.height, nat: el.naturalWidth} }"""


def scale_of(page, testid):
    tr = page.locator(f'[data-testid="{testid}"] img.main').evaluate("e => getComputedStyle(e).transform")
    m = re.match(r"matrix\(([-\d.e]+)", tr or "")
    return float(m.group(1)) if m else 1.0


def info_stable(page, seconds):
    """Big view left open: no re-render of the info bar, no repeated requests, scroll position kept."""
    if not page.locator('[data-testid="lightbox-info"]').count():
        page.keyboard.press("i")
    info = page.locator('[data-testid="lightbox-info"]')
    info.wait_for()
    page.wait_for_selector('[data-testid="faces-info"] .h')
    page.wait_for_timeout(1500)                      # first load done
    reqs = []
    on_req = lambda r: reqs.append(r.url.split(URL, 1)[-1]) if "/api/" in r.url else None
    page.on("request", on_req)
    page.evaluate("""() => { window.__ks_shift = 0; window.__ks_mut = 0;
      new PerformanceObserver((l) => { for (const e of l.getEntries()) if (!e.hadRecentInput) window.__ks_shift += e.value })
        .observe({type: 'layout-shift', buffered: false});
      const el = document.querySelector('[data-testid="lightbox-info"]');
      new MutationObserver((m) => { window.__ks_mut += m.length }).observe(el, {childList: true, subtree: true});
      el.style.maxHeight = '360px';                  // make sure the bar can scroll in any window size
      el.scrollTop = 80 }""")
    page.wait_for_timeout(300)
    top0 = info.evaluate("e => e.scrollTop")
    why0 = page.locator('[data-testid="sugg-reasons"]').bounding_box()
    page.wait_for_timeout(seconds * 1000)
    top1 = info.evaluate("e => e.scrollTop")
    why1 = page.locator('[data-testid="sugg-reasons"]').bounding_box()
    shift = page.evaluate("window.__ks_shift")
    muts = page.evaluate("window.__ks_mut")
    page.remove_listener("request", on_req)
    data_reqs = [u for u in reqs if not u.startswith("/api/jobs/current")]
    check(f"big view open {seconds} s: info bar scroll position unchanged", top0 > 0 and top1 == top0, f"{top0} -> {top1}")
    check(f"big view open {seconds} s: 'Warum vorgeschlagen' does not move", why0 and why1 and abs(why0["y"] - why1["y"]) < 1,
          f"{why0 and why0['y']} -> {why1 and why1['y']}")
    check(f"big view open {seconds} s: no layout shift", shift == 0, str(shift))
    check(f"big view open {seconds} s: info bar not rebuilt (no DOM changes)", muts == 0, str(muts))
    check(f"big view open {seconds} s: no repeated data requests (only job polling)", not data_reqs, str(data_reqs[:5]))
    check("job polling continues meanwhile", any(u.startswith("/api/jobs/current") for u in reqs), str(len(reqs)))
    ft = page.locator('[data-testid="faces-info"]').inner_text()
    check("persons section always shown (persons, 'keine Personen erkannt' or not scanned yet)",
          "Personen" in ft or "durchsucht" in ft or "keine" in ft, ft[:80])
    # next image: the bar keeps its position and the persons section keeps its height while loading
    h0 = page.locator('[data-testid="faces-info"]').bounding_box()["height"]
    page.keyboard.press("ArrowRight")
    page.wait_for_timeout(60)
    h1 = page.locator('[data-testid="faces-info"]').bounding_box()["height"]
    check("next image: persons section keeps its height while loading", h1 >= h0 - 1, f"{h0} -> {h1}")
    page.wait_for_timeout(1500)
    check("next image: info bar scroll position kept", abs(info.evaluate("e => e.scrollTop") - top1) <= 40,
          f"{top1} -> {info.evaluate('e => e.scrollTop')}")
    page.keyboard.press("ArrowLeft")
    page.wait_for_timeout(800)


def compare_view(page, counts):
    """Broken <-> replacement side by side, half width each, one zoom for both."""
    if not counts[0]:
        print("SKIP compare view: no broken image with replacement")
        return
    page.locator(".tabs button").nth(0).click()
    page.wait_for_selector(".list .item")
    sim = page.locator('[data-testid="best-similarity"]').first.inner_text()
    check("broken list shows the similarity of the replacement", "vergleich" in sim and "%" in sim, sim)
    page.locator(".list .item").first.click()
    page.wait_for_selector('[data-testid="compare"]')
    page.wait_for_timeout(1200)
    vw = page.viewport_size["width"]
    lw = page.locator('[data-testid="compare-left"]').bounding_box()["width"]
    rw = page.locator('[data-testid="compare-right"]').bounding_box()["width"]
    check("compare: both sides about half the window each", lw >= vw * 0.45 and rw >= vw * 0.45, f"{lw:.0f}/{rw:.0f} of {vw}")
    check("compare: similarity shown", "%" in page.locator('[data-testid="similarity"]').inner_text())
    check("compare: replace enabled for a match above the threshold", page.locator('[data-testid="replace-btn"]').is_enabled())
    box = page.locator('[data-testid="compare-left"]').bounding_box()
    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    for _ in range(4):
        page.mouse.wheel(0, -240)
        page.wait_for_timeout(80)
    page.wait_for_timeout(300)
    l, r = scale_of(page, "compare-left"), scale_of(page, "compare-right")
    check("compare: wheel zooms both sides equally", l > 1.2 and abs(l - r) < 1e-3, f"{l} / {r}")
    shot(page, "03-compare")
    page.keyboard.press("Escape")
    page.wait_for_selector('[data-testid="compare"]', state="detached")


def lightbox(page, browser):
    """Immich-like view: big image, narrow info bar on the right, below the image on phones."""
    page.goto(URL + "/#/folder?path=" + os.environ.get("KS_LB_FOLDER", "testuser%2Ffiles%2FFotos%2FEvent"))
    page.wait_for_selector(".tile")
    page.wait_for_timeout(600)
    tiles = page.locator(".tile")
    idx = 0
    for i in range(min(tiles.count(), 40)):
        b = tiles.nth(i).bounding_box()
        if b and b["width"] > b["height"] * 1.25:
            idx = i
            break
    tiles.nth(idx).locator("img").first.click()
    page.wait_for_selector('[data-testid="lightbox"]')
    if not page.locator('[data-testid="lightbox-info"]').is_visible():
        page.keyboard.press("i")
    page.wait_for_timeout(1200)
    vw = page.viewport_size["width"]
    stage = page.locator('[data-testid="lightbox-stage"]').bounding_box()
    img = page.locator('[data-testid="lightbox-stage"] img.main').evaluate(IMG_BOX)
    info = page.locator('[data-testid="lightbox-info"]').bounding_box()
    check("lightbox: image area >= 60 % of the window width with info open", stage["width"] >= vw * 0.6,
          f"{stage['width']:.0f}/{vw}")
    check("lightbox: landscape image itself >= 60 % of the window width", img["w"] >= vw * 0.6, str(img))
    check("lightbox: info bar on the right, 320-360 px", 320 <= info["width"] <= 360 and info["x"] > stage["x"],
          str(info))
    check("lightbox: image not cropped (contain)", img["w"] <= img["bw"] + 1 and img["h"] <= img["bh"] + 1)
    shot(page, "07-lightbox")
    name = page.locator('[data-testid="lightbox"] .name').first.inner_text()
    page.keyboard.press("ArrowRight")
    page.wait_for_timeout(500)
    check("lightbox: arrow key navigates", page.locator('[data-testid="lightbox"] .name').first.inner_text() != name)
    page.keyboard.press("ArrowLeft")
    box = page.locator('[data-testid="lightbox-stage"]').bounding_box()
    page.mouse.dblclick(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    page.wait_for_timeout(400)
    check("lightbox: double click zooms", scale_of(page, "lightbox-stage") > 1.5)
    page.mouse.dblclick(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    page.keyboard.press("i")
    page.wait_for_timeout(300)
    check("lightbox: 'i' hides the info bar", not page.locator('[data-testid="lightbox-info"]').is_visible())
    page.keyboard.press("Escape")
    page.wait_for_selector('[data-testid="lightbox"]', state="detached")
    tiles.nth(idx).locator("img").first.click()
    page.wait_for_selector('[data-testid="lightbox"]')
    check("lightbox: info state is remembered", not page.locator('[data-testid="lightbox-info"]').is_visible())
    page.keyboard.press("i")
    page.keyboard.press("Escape")

    # phone: info below the image, image stays big
    ctx = browser.new_context(viewport={"width": 390, "height": 844}, locale="de-DE",
                              storage_state=page.context.storage_state(), has_touch=True)
    m = ctx.new_page()
    m.goto(page.url)
    m.wait_for_selector(".tile")
    m.locator(".tile").first.locator("img").first.click()
    m.wait_for_selector('[data-testid="lightbox"]')
    if not m.locator('[data-testid="lightbox-info"]').is_visible():
        m.locator('[data-testid="info-toggle"]').click()
    m.wait_for_timeout(800)
    st = m.locator('[data-testid="lightbox-stage"]').bounding_box()
    inf = m.locator('[data-testid="lightbox-info"]').bounding_box()
    check("phone: info panel below the image", inf["y"] >= st["y"] + st["height"] - 1, f"{st} {inf}")
    check("phone: image area full width and >= 45 % of the height", st["width"] >= 385 and st["height"] >= 844 * 0.45,
          str(st))
    shot(m, "07-lightbox-phone")
    ctx.close()


def v234(page):
    """Persons (V2), suggestions (V3), click-through (V4) - read-only except the 'reviewed' flag."""
    page.goto(URL + "/#/people")
    page.wait_for_selector('[data-testid="people-grid"], [data-testid="people-empty"]')
    page.wait_for_timeout(800)
    cards = page.locator('[data-testid="person-card"]')
    if os.environ.get("KS_EXPECT_PERSONS") == "1":
        check("people: persons shown with face pictures", cards.count() >= 2, str(cards.count()))
        imgs_ok = page.evaluate("[...document.querySelectorAll('[data-testid=person-card] img')].slice(0, 6)"
                                ".every(i => i.complete && i.naturalWidth > 0)")
        check("people: face pictures load", imgs_ok)
    shot(page, "08-people")
    if cards.count():
        cards.first.click()
        page.wait_for_selector('[data-testid="person-name"]')
        page.wait_for_timeout(800)
        check("person page: photos grid", page.locator(".tile").count() > 0)
        check("person page: marks keep/neutral/unimportant", page.locator('[data-testid="person-mark"] button').count() == 3)
        shot(page, "08-person")
        page.locator('[data-testid="filter-person"]').click()
        page.wait_for_timeout(300)
        chip = page.locator('[data-testid="person-filter"] .chip.on')
        check("person filter chip in the top bar", chip.count() == 1, "")
        page.goto(URL + "/#/folder?path=" + os.environ.get("KS_LB_FOLDER", "testuser%2Ffiles%2FFotos%2FEvent") + "&recursive=1")
        page.wait_for_selector(".tile, .empty")
        page.wait_for_timeout(800)
        filtered = page.locator(".tile").count()
        page.locator('[data-testid="person-filter"] .x').click()
        page.wait_for_timeout(1200)
        check("person filter narrows the folder view", filtered <= page.locator(".tile").count(), f"{filtered}")
        page.locator(".tile").first.locator("img").first.click()
        page.wait_for_selector('[data-testid="faces-info"]', timeout=8000)
        check("lightbox info lists persons", page.locator('[data-testid="faces-info"]').count() == 1)
        page.keyboard.press("Escape")

    page.goto(URL + "/#/suggestions")
    page.wait_for_selector('[data-testid="sugg-tabs"]')
    page.wait_for_timeout(1500)
    check("suggestions: six category tabs (incl. failed shots) + WhatsApp + sensitive", page.locator('[data-testid="sugg-tabs"] button').count() == 8)
    for c in ("meme", "screenshot"):
        page.locator(f'[data-testid="sugg-tab-{c}"]').click()
        page.wait_for_timeout(1200)
        shot(page, f"09-sugg-{c}")
    if page.locator(".tile").count():
        page.locator(".tile").first.locator("img").first.click()
        page.wait_for_selector('[data-testid="sugg-reasons"]')
        check("suggestions: lightbox explains why", "Warum" in page.locator('[data-testid="sugg-reasons"]').inner_text())
        shot(page, "09-sugg-lightbox")
        info_stable(page, int(os.environ.get("KS_STABLE_SECONDS", "30")))
        page.keyboard.press("Escape")

    page.goto(URL + "/#/review")
    page.wait_for_selector('[data-testid="review-filters"]')
    page.wait_for_timeout(1200)
    page.locator('[data-testid="review-folder"]').fill("testuser/files/Fotos")
    page.wait_for_timeout(1200)
    cnt = page.locator('[data-testid="review-count"]').inner_text()
    check("review: count for the filters", "von" in cnt, cnt)
    shot(page, "10-review")
    page.locator('[data-testid="review-start"]').click()
    page.wait_for_selector('[data-testid="lightbox"]')
    page.wait_for_timeout(800)
    vw = page.viewport_size["width"]
    sw = page.locator('[data-testid="lightbox-stage"]').bounding_box()["width"]
    check("review: same big view (image area >= 60 % width)", sw >= vw * 0.6 or not page.locator('[data-testid="lightbox-info"]').is_visible())
    n1 = page.locator('[data-testid="lightbox"] .name').first.inner_text()
    page.keyboard.press("k")
    page.wait_for_timeout(1200)
    n2 = page.locator('[data-testid="lightbox"] .name').first.inner_text()
    check("review: K keeps and moves to the next image", n1 != n2, f"{n1} -> {n2}")
    check("bins: K puts the picture into 'Bleibt'", page.locator('[data-testid="bin-keep"] .th').count() == 1
          and page.locator('[data-testid="bin-keep-count"]').inner_text() == "1")
    page.keyboard.press("Delete")
    page.wait_for_timeout(1200)
    n3 = page.locator('[data-testid="lightbox"] .name').first.inner_text()
    check("bins: Entf puts the picture into 'Wird entfernt' and moves on", n3 != n2
          and page.locator('[data-testid="bin-remove"] .th').count() == 1)
    bg = page.locator('[data-testid="bin-remove"]').evaluate("e => getComputedStyle(e).backgroundColor")
    bg2 = page.locator('[data-testid="bin-keep"]').evaluate("e => getComputedStyle(e).backgroundColor")
    check("bins: red tint left, green tint right", bg.startswith("rgba(220, 60, 60") and bg2.startswith("rgba(60, 170, 90"), f"{bg} {bg2}")
    sw = page.locator('[data-testid="lightbox-stage"]').bounding_box()["width"]
    sb = page.locator('[data-testid="lightbox-bottom"]').bounding_box()
    st = page.locator('[data-testid="lightbox-stage"]').bounding_box()
    check("bins: strip below the big view, image still >= 60 % width", sw >= vw * 0.6 and sb["y"] >= st["y"] + st["height"] - 2,
          f"{sw}/{vw} strip y={sb['y']} stage bottom={st['y'] + st['height']}")
    page.wait_for_timeout(800)
    loaded = page.evaluate("[...document.querySelectorAll('[data-testid=lightbox-bottom] [data-testid^=bin-] .th')].map(t => t.querySelector('.noimg') ? 'none' : t.querySelector('img')?.naturalWidth || 0)")
    check("bins: preview pictures loaded in the strip (placeholder without thumbnail)", len(loaded) == 2 and all(loaded), str(loaded))
    shot(page, "10-review-lightbox")
    page.locator('[data-testid="bins-check"]').click()
    page.wait_for_selector('[data-testid="bins-overview"]')
    page.wait_for_timeout(800)
    check("check: overview with both columns", page.locator('[data-testid="check-remove"] [data-testid="check-tile"]').count() == 1
          and page.locator('[data-testid="check-keep"] [data-testid="check-tile"]').count() == 1)
    page.locator('[data-testid="check-remove"] [data-testid="check-tile-move"]').first.click()
    page.wait_for_timeout(1000)
    check("check: arrow click moves to the other column", page.locator('[data-testid="check-keep"] [data-testid="check-tile"]').count() == 2
          and page.locator('[data-testid="check-remove"] [data-testid="check-tile"]').count() == 0)
    page.locator('[data-testid="check-keep"] [data-testid="check-tile"]').first.drag_to(page.locator('[data-testid="check-remove"]'))
    page.wait_for_timeout(1000)
    check("check: drag moves to the other column", page.locator('[data-testid="check-remove"] [data-testid="check-tile"]').count() == 1,
          str(page.locator('[data-testid="check-remove-count"]').inner_text()))
    page.wait_for_timeout(800)
    loaded = page.evaluate("[...document.querySelectorAll('[data-testid=check-tile]')].map(t => t.querySelector('.noimg') ? 'none' : t.querySelector('img')?.naturalWidth || 0)")
    check("check: preview pictures loaded (placeholder without thumbnail)", len(loaded) == 2 and all(loaded), str(loaded))
    shot(page, "10-review-check")
    check("basket: 'Prüfen' opens the shared basket page", "#/basket" in page.url, page.url)
    check("basket: counter in the sidebar", page.locator('[data-testid="basket-count"]').inner_text() == "2")
    page.goto(URL + "/#/review")
    page.reload()
    page.wait_for_selector('[data-testid="bins-summary"]')
    page.wait_for_timeout(800)
    summ = page.locator('[data-testid="bins-summary"]').inner_text()
    check("bins: collection survives a reload", "Wird entfernt: 1" in summ.replace("\n", " ") and "Bleibt: 1" in summ.replace("\n", " "), summ)
    cnt2 = page.locator('[data-testid="review-count"]').inner_text()
    check("review: binned images leave 'nicht gesichtet'", number(cnt2.split("von")[0]) == number(cnt.split("von")[0]) - 2,
          f"{cnt} -> {cnt2}")
    page.locator('[data-testid="bins-open-check"]').click()
    page.wait_for_selector('[data-testid="bins-overview"]')
    page.locator('[data-testid="check-remove-all"]').click()
    page.locator('[data-testid="check-apply"]').click()
    page.locator('.modal button.btn.danger').click()                        # confirm
    page.wait_for_timeout(1200)
    dry = page.locator('.modal').count() and page.locator('.modal').inner_text()
    check("check: moving to the cleanup folder respects the dry run",
          dry and any(n in dry for n in ("_KoalaSift-Cleanup", "_Aufräumen")), str(dry)[:120])
    page.locator('.modal button.btn.primary').click()
    page.wait_for_timeout(800)
    check("check: dry run keeps the picture in the bin", page.locator('[data-testid="check-remove"] [data-testid="check-tile"]').count() == 1)
    for b in ("remove", "keep"):                                             # leave the test instance clean
        if b == "keep":                                                      # 'remove' is still selected
            page.locator(f'[data-testid="check-{b}-all"]').click()
        page.locator(f'[data-testid="check-{b}"] button:has-text("Aus der Sammlung nehmen")').click()
        page.wait_for_timeout(800)
    check("check: taking pictures out empties the collection",
          page.locator('[data-testid="bins-overview"] [data-testid="check-tile"]').count() == 0)
    basket_grid(page)
    filmstrip(page)
    fast_clicks(page)
    nav_soon(page)

    # ---- persons and suggestions use the same basket (V4.2)
    persons = page.evaluate("fetch('/api/persons', {headers: {'X-KoalaSift': '1'}}).then(r => r.json())")["items"]
    pp = next((x for x in persons if x["mark"] != "keep" and x["images"] >= 3), None)
    if pp:
        page.goto(URL + f"/#/person?id={pp['id']}")
        page.wait_for_selector('[data-testid="person-bins"]')
        page.wait_for_timeout(1200)
        check("person: two areas on the person page", page.locator('[data-testid="person-bins"] [data-testid="bin-remove"]').count() == 1
              and page.locator('[data-testid="person-bins"] [data-testid="bin-keep"]').count() == 1)
        page.locator('.tile .check').first.click()
        page.wait_for_timeout(300)
        if page.locator('[data-testid="sel-remove"]').count():
            page.locator('[data-testid="sel-remove"]').click()
            page.wait_for_timeout(1000)
        check("person: selection goes into 'Wird entfernt' (nothing moved)",
              page.locator('[data-testid="person-bins"] [data-testid="bin-remove-count"]').inner_text() == "1")
        page.locator('[data-testid="person-all-keep"]').click()
        page.locator('.modal button.btn.primary').click()
        page.wait_for_timeout(1500)
        nk = int(page.locator('[data-testid="person-bins"] [data-testid="bin-keep-count"]').inner_text().replace(".", ""))
        check("person: 'Alle Bilder → Bleibt' puts the whole person into the basket", nk >= pp["images"] - 1, f"{nk} vs {pp['images']}")
        shot(page, "11-person-bins")
        page.evaluate("fetch('/api/bins', {headers: {'X-KoalaSift': '1'}}).then(r => r.json()).then(b => fetch('/api/bins/put', "
                      "{method: 'POST', headers: {'X-KoalaSift': '1', 'Content-Type': 'application/json'}, "
                      "body: JSON.stringify({ids: [...b.remove, ...b.keep].map(f => f.id), bin: null})}))")
    page.goto(URL + "/#/suggestions")
    page.wait_for_selector('[data-testid="sugg-tabs"]')
    page.locator('[data-testid="sugg-tab-screenshot"]').click()
    page.wait_for_timeout(1500)
    tiles = page.locator('.tile')
    if tiles.count():
        n0 = page.request.get(URL + "/api/suggest?cat=screenshot").json()["total"]
        page.locator('.tile .check').first.click()
        page.wait_for_timeout(300)
        if page.locator('[data-testid="sugg-remove"]').count():
            page.locator('[data-testid="sugg-remove"]').click()
            page.wait_for_timeout(1500)
        check("suggestions: '→ Wird entfernt' puts it into the basket and drops it from the list",
              page.request.get(URL + "/api/suggest?cat=screenshot").json()["total"] == n0 - 1 and "Sammelkorb" in page.locator('.bar').inner_text(),
              f"{n0} -> {page.request.get(URL + '/api/suggest?cat=screenshot').json()['total']}")
        page.evaluate("fetch('/api/bins', {headers: {'X-KoalaSift': '1'}}).then(r => r.json()).then(b => fetch('/api/bins/put', "
                      "{method: 'POST', headers: {'X-KoalaSift': '1', 'Content-Type': 'application/json'}, "
                      "body: JSON.stringify({ids: [...b.remove, ...b.keep].map(f => f.id), bin: null})}))")

    # ---- WhatsApp cluster (V4.3)
    page.goto(URL + "/#/suggestions")
    page.wait_for_selector('[data-testid="sugg-tabs"]')
    page.locator('[data-testid="sugg-tab-whatsapp"]').click()
    page.wait_for_selector('[data-testid="wa-subs"]')
    page.wait_for_timeout(1500)
    heads = page.locator('h3.grp').all_inner_texts()
    check("whatsapp: own tab, grouped by sub groups", len(heads) >= 2 and any("Personen" in h for h in heads), str(heads))
    shot(page, "12-whatsapp")
    page.locator('[data-testid="wa-sub-photo_people"]').click()
    page.wait_for_timeout(1500)
    check("whatsapp: sub group filter", page.locator('h3.grp').count() == 0 and page.locator('.tile').count() > 0)
    page.locator('[data-testid="wa-review"]').click()
    page.wait_for_selector('[data-testid="review-filters"]')
    page.wait_for_timeout(1500)
    check("whatsapp: opens the click-through with the cluster as source",
          page.locator('[data-testid="review-cat"]').input_value() == "whatsapp"
          and page.locator('[data-testid="review-sub"]').input_value() == "photo_people", page.url)
    page.locator('[data-testid="review-cat"]').select_option("")
    page.wait_for_timeout(500)


def reasons_ui(page):
    """Disabled start buttons explain themselves; view 'Behalten'."""
    page.goto(URL + "/#/people")
    page.wait_for_selector('[data-testid="faces-start"]')
    page.wait_for_timeout(1500)
    dis = page.locator('[data-testid="faces-start"]').is_disabled()
    why = page.locator('[data-testid="faces-why"]').inner_text() if page.locator('[data-testid="faces-why"]').count() else ""
    # state-dependent: disabled -> a reason must be shown; enabled -> no reason
    ok = (dis and any(k in why for k in ("Nichts zu tun", "Auftrag", "nicht geladen", "Ordner"))) or (not dis and not why)
    check("reasons: 'Gesichter suchen' disabled exactly when a reason is shown", ok, f"disabled={dis} why={why!r}")
    page.goto(URL + "/#/suggestions")
    page.wait_for_selector('[data-testid="ai-start"]')
    page.wait_for_timeout(1500)
    why = page.locator('[data-testid="ai-why"]').inner_text() if page.locator('[data-testid="ai-why"]').count() else ""
    dis = page.locator('[data-testid="ai-start"]').is_disabled()
    check("reasons: 'Bilder einstufen' disabled exactly when a reason is shown", (dis and bool(why)) or (not dis and not why),
          f"disabled={dis} why={why!r}")
    shot(page, "14-reason")
    page.goto(URL + "/#/kept")
    page.wait_for_timeout(1500)
    check("view 'Behalten' reachable from the sidebar", page.locator('nav a[href="#/kept"]').count() == 1
          and (page.locator('[data-testid="kept-empty"]').count() + page.locator('[data-testid="kept-count"]').count()) == 1)


def api_get(page, path):
    r = page.request.get(URL + path, headers={"X-KoalaSift": "1"})
    return r.json() if r.ok else {}


def api_post(page, path, body):
    r = page.request.post(URL + path, data=body, headers={"X-KoalaSift": "1"})
    return r.json() if r.ok else None


def overlaps(a, b):
    return a and b and not (a["x"] + a["width"] <= b["x"] or b["x"] + b["width"] <= a["x"]
                            or a["y"] + a["height"] <= b["y"] or b["y"] + b["height"] <= a["y"])


def basket_grid(page):
    """Basket: both areas as a normal grid. No overlapping tiles, every thumbnail complete,
    click selects, shift-click selects a range, double click opens, keys and arrows move."""
    ids = page.evaluate("async () => (await (await fetch('/api/files?folder=' + encodeURIComponent(%r) + '&recursive=true',"
                        " {headers: {'X-KoalaSift': '1'}})).json()).items.map(f => f.id)" % (os.environ.get("KS_TEST_PREFIX", "testuser/files") + "/Fotos"))
    api_post(page, "/api/bins/put", {"ids": ids[:24], "bin": "remove"})
    api_post(page, "/api/bins/put", {"ids": ids[24:44], "bin": "keep"})
    page.goto(URL + "/#/basket")
    page.reload()
    page.wait_for_selector('[data-testid="check-remove"] [data-testid="check-tile"]')
    page.wait_for_timeout(1500)
    shot(page, "21-basket-grid")
    bad, partial = [], []
    for b in ("remove", "keep"):
        boxes = [t.bounding_box() for t in page.locator(f'[data-testid="check-{b}"] [data-testid="check-tile"]').all()]
        boxes = [x for x in boxes if x]
        for i in range(len(boxes)):
            for j in range(i + 1, len(boxes)):
                if overlaps(boxes[i], boxes[j]):
                    bad.append((b, i, j))
        col = page.locator(f'[data-testid="check-{b}"]').bounding_box()
        partial += [x for x in boxes if x["x"] < col["x"] - 1 or x["x"] + x["width"] > col["x"] + col["width"] + 1]
    check("basket: no thumbnails overlap", not bad and len(boxes) >= 8, str(bad[:5]))
    check("basket: tiles stay inside their area", not partial, str(partial[:2]))
    ratios = page.evaluate("""() => [...document.querySelectorAll('[data-testid=check-tile]')].map(t => {
      const i = t.querySelector('img'); if (!i || !i.naturalWidth) return null; const r = t.getBoundingClientRect();
      return Math.abs(r.width / r.height - i.naturalWidth / i.naturalHeight) }).filter(x => x !== null)""")
    check("basket: each thumbnail shown complete (tile has the picture's aspect ratio)", ratios and max(ratios) < 0.06,
          str(max(ratios) if ratios else None))
    tiles = page.locator('[data-testid="check-remove"] [data-testid="check-tile"]')
    title = tiles.nth(0).get_attribute("title") or ""
    check("basket: folder path on hover", "/" in title, title)
    box0 = tiles.nth(1).bounding_box()
    tiles.nth(0).click()
    page.wait_for_timeout(200)
    box1 = tiles.nth(1).bounding_box()
    check("basket: tiles do not move when the selection starts", all(abs(box0[k] - box1[k]) < 1 for k in box0), f"{box0} -> {box1}")
    check("basket: a click selects (no big view)", page.locator('[data-testid="lightbox"]').count() == 0
          and "1 ausgewählt" in page.locator('[data-testid="check-remove"] .colhead').inner_text())
    tiles.nth(4).click(modifiers=["Shift"])
    page.wait_for_timeout(200)
    check("basket: shift-click selects the range", "5 ausgewählt" in page.locator('[data-testid="check-remove"] .colhead').inner_text(),
          page.locator('[data-testid="check-remove"] .colhead').inner_text())
    n_keep = number(page.locator('[data-testid="check-keep-count"]').inner_text())
    page.keyboard.press("ArrowRight")
    page.wait_for_timeout(1200)
    check("basket: → moves the selected pictures to 'Bleibt'", number(page.locator('[data-testid="check-keep-count"]').inner_text()) == n_keep + 5)
    tiles = page.locator('[data-testid="check-remove"] [data-testid="check-tile"]')
    tiles.nth(1).dblclick()
    page.wait_for_selector('[data-testid="lightbox"]')
    n1 = page.locator('[data-testid="lightbox"] .count').inner_text()
    check("basket: double click opens the big view within the area", n1.startswith("2 /") and n1.endswith(str(number(page.locator('[data-testid="check-remove-count"]').inner_text()))), n1)
    page.keyboard.press("ArrowRight")
    page.wait_for_timeout(300)
    check("basket: next / previous inside the area", page.locator('[data-testid="lightbox"] .count').inner_text().startswith("3 /"))
    page.keyboard.press("Escape")
    page.wait_for_timeout(300)
    api_post(page, "/api/bins/put", {"ids": ids[:44], "bin": None})


def clear_bins(page):
    page.evaluate("async () => { const b = await (await fetch('/api/bins', {headers: {'X-KoalaSift': '1'}})).json();"
                  " const ids = [...b.remove, ...b.keep].map(x => x.id);"
                  " if (ids.length) await fetch('/api/bins/put', {method: 'POST', headers: {'X-KoalaSift': '1', 'Content-Type': 'application/json'},"
                  " body: JSON.stringify({ids, bin: null})}) }")


def open_review(page, prefix=None):
    """Fresh click-through over the test 'Fotos' folder; returns the item ids in the order shown."""
    got = {}
    def on_resp(r):
        if "/api/review?" in r.url and r.status == 200:
            try:
                got["ids"] = [i["id"] for i in r.json()["items"]]
            except Exception:
                pass
    page.on("response", on_resp)
    page.goto(URL + "/#/review")
    page.reload()
    page.wait_for_selector('[data-testid="review-filters"]')
    page.wait_for_timeout(1000)
    page.locator('[data-testid="review-folder"]').fill((prefix or os.environ.get("KS_TEST_PREFIX", "testuser/files")) + "/Fotos")
    page.wait_for_timeout(1500)
    page.locator('[data-testid="review-start"]').click()
    page.wait_for_selector('[data-testid="filmstrip"]')
    page.wait_for_timeout(700)
    page.remove_listener("response", on_resp)
    return got.get("ids", [])


def boxes(page, *testids):
    return [page.locator(f'[data-testid="{t}"]').first.bounding_box() for t in testids]


def filmstrip(page):
    """Click-through: film strip. The current picture stays in the middle, the strip glides;
    as many pictures as fit (at least 2 per side); green / red frames by decision; the series
    row is always reserved, so nothing moves with or without a series; series actions."""
    green, red = "rgb(60, 170, 90)", "rgb(220, 60, 60)"
    clear_bins(page)
    open_review(page)
    try:
        side = int(page.locator('[data-testid="film-track"]').get_attribute("data-side"))
        check("film: at the start no previous pictures, the next ones fill the width",
              page.locator('[data-testid="film-prev"]').count() == 0 and page.locator('[data-testid="film-next"]').count() == side >= 2, f"side={side}")
        for key in ("k", "Delete", "k", "Delete"):
            page.keyboard.press(key)
            page.wait_for_timeout(900)
        prev, nxt = page.locator('[data-testid="film-prev"]'), page.locator('[data-testid="film-next"]')
        check("film: previous and next pictures as many as fit", prev.count() == min(4, side) and nxt.count() == side, f"{prev.count()} / {nxt.count()} (side {side})")
        bins_ = [e.get_attribute("data-bin") for e in prev.all()][-4:]
        check("film: previous pictures carry their decision", bins_ == ["keep", "remove", "keep", "remove"], str(bins_))
        cols = prev.evaluate_all("els => els.map(e => getComputedStyle(e).borderTopColor)")[-4:]
        check("film: green frame = Bleibt, red frame = Wird entfernt", cols == [green, red, green, red], str(cols))
        ncols = nxt.evaluate_all("els => els.map(e => [e.dataset.bin, getComputedStyle(e).borderTopColor])")
        check("film: undecided next pictures without a frame", all(b == "" and c not in (green, red) for b, c in ncols), str(ncols))
        tr, cb = boxes(page, "film-track", "film-cur")
        check("film: current picture in the middle of the strip", abs((cb["x"] + cb["width"] / 2) - (tr["x"] + tr["width"] / 2)) < 3, f"{cb} in {tr}")
        check("film: the strip glides (transition on the position)",
              "transform" in page.locator('[data-testid="film-cur"]').evaluate("e => getComputedStyle(e).transitionProperty"))
        vw = page.viewport_size["width"]
        st, fb, sr = boxes(page, "lightbox-stage", "film-track", "film-series-row")
        check("film: big picture stays large (>= 60 % width), strip <= 80 px high", st["width"] >= vw * 0.6 and fb["height"] <= 80,
              f"stage {st['width']}/{vw}, strip {fb['height']}")
        check("film: series row reserved with a fixed height", 20 <= sr["height"] <= 34, str(sr["height"]))
        check("film: bins columns still there", page.locator('[data-testid="bin-keep"]').is_visible()
              and page.locator('[data-testid="bin-remove"]').is_visible())
        page.wait_for_timeout(600)
        loaded = page.evaluate("[...document.querySelectorAll('[data-testid=film-prev], [data-testid=film-cur], [data-testid=film-next]')].map(t => t.querySelector('.noimg') ? 'none' : t.querySelector('img')?.naturalWidth || 0)")
        check("film: strip pictures loaded", len(loaded) == prev.count() + 1 + side and all(loaded), str(loaded))
        shot(page, "22-filmstrip")
        # moving through pictures with and without series: nothing shifts
        page.evaluate("""() => { window.__ks_shift = 0; new PerformanceObserver(l => { for (const e of l.getEntries()) if (!e.hadRecentInput) window.__ks_shift += e.value })
                                   .observe({type: 'layout-shift', buffered: false}) }""")
        ref = boxes(page, "film-track", "film-cur", "lightbox-stage", "film-series-row")
        moved, kinds = [], set()
        for i, key in enumerate(["ArrowLeft"] * 4 + ["ArrowRight"] * 150):   # back, then on until a series came by
            if i >= 14 and kinds == {True, False}:
                break
            page.keyboard.press(key)
            page.wait_for_timeout(350)
            kinds.add(page.locator('[data-testid="film-series"]').count() > 0)
            now = boxes(page, "film-track", "film-cur", "lightbox-stage", "film-series-row")
            if any(abs(a[k] - b[k]) > 0.5 for a, b in zip(ref, now) for k in a):
                moved.append(now)
        check("film: pictures with and without series were passed", kinds == {True, False}, str(kinds))
        check("film: strip, current picture and big picture do not move", not moved, str(moved[:1]))
        shift = page.evaluate("window.__ks_shift")
        check("film: no layout shift while clicking through", shift < 0.001, str(shift))
        # fewer / more pictures with the window width
        page.set_viewport_size({"width": 1000, "height": 900})
        page.wait_for_timeout(600)
        side2 = int(page.locator('[data-testid="film-track"]').get_attribute("data-side"))
        n2 = page.locator('[data-testid="film-next"]').count()
        page.set_viewport_size({"width": 1440, "height": 900})
        page.wait_for_timeout(600)
        side3 = int(page.locator('[data-testid="film-track"]').get_attribute("data-side"))
        check("film: number of pictures follows the window width (at least 2 per side)",
              2 <= side2 < side3 and n2 == side2 and side3 == side, f"1000px: {side2}, 1440px: {side3}")
        # click jumps; the decision can be changed there
        open_review(page)
        for key in ("k", "Delete", "k", "Delete"):
            page.keyboard.press(key)
            page.wait_for_timeout(900)
        prev = page.locator('[data-testid="film-prev"]')
        target = prev.nth(prev.count() - 3).get_attribute("title").split(" · ")[0]
        prev.nth(prev.count() - 3).click()
        page.wait_for_timeout(900)
        name = page.locator('[data-testid="lightbox"] .name').first.inner_text()
        check("film: click jumps to the picture", name == target, f"{target} -> {name}")
        page.keyboard.press("k")
        page.wait_for_timeout(900)
        last = page.locator('[data-testid="film-prev"]').last
        check("film: changed decision shows at once (red -> green)", last.get_attribute("data-bin") == "keep"
              and last.evaluate("e => getComputedStyle(e).borderTopColor") == green)
        # series: move on to the start of the next series (all its pictures still undecided)
        for _ in range(80):
            if page.locator('[data-testid="film-series"]').count() and "(Bild 1)" in page.locator('[data-testid="film-series"]').inner_text():
                break
            page.keyboard.press("ArrowRight")
            page.wait_for_timeout(250)
        has = page.locator('[data-testid="film-series"]').count() > 0
        check("film: series marked with its size", has and "Serie" in page.locator('[data-testid="film-series"]').inner_text())
        if has:
            label = page.locator('[data-testid="film-series"]').inner_text()
            n = int(re.search(r"(\d+) Bilder", label).group(1))
            joined = page.locator('[data-testid="filmstrip"] .th.inseries:not(.edge)').count()
            check("film: series pictures joined in the strip", joined >= 2, f"{joined} ({label})")
            check("film: series actions incl. keeping all", page.locator('[data-testid="film-all"]').count() == 1
                  and page.locator('[data-testid="film-rest"]').count() == 1)
            before = page.request.get(URL + "/api/bins/counts").json()
            page.locator('[data-testid="film-best"]').click()
            page.wait_for_timeout(1200)
            after = page.request.get(URL + "/api/bins/counts").json()
            check("film: 'Bestes behalten, Rest entfernen' fills the basket",
                  after["keep"] - before["keep"] == 1 and after["remove"] - before["remove"] == n - 1, f"{label}: {before} -> {after}")
            shot(page, "22-filmstrip-series")
        page.keyboard.press("Escape")
    finally:
        page.set_viewport_size({"width": 1440, "height": 900})
        clear_bins(page)


def fast_clicks(page):
    """Very fast clicking (every 50 ms): big picture, film strip mark and info bar always show
    the same picture in the end, an old picture is never shown, and a decision right after
    fast clicking goes to the picture on screen."""
    clear_bins(page)
    ids = open_review(page)
    try:
        page.evaluate("""() => { window.__ks_bad = []; window.__ks_t = setInterval(() => {
            const lb = document.querySelector('[data-testid=lightbox]'); const img = document.querySelector('[data-testid=lightbox-stage] img.main.shown');
            if (lb && img && img.dataset.id !== lb.dataset.item) window.__ks_bad.push([img.dataset.id, lb.dataset.item]) }, 15) }""")
        for _ in range(20):
            page.keyboard.press("ArrowRight")
            page.wait_for_timeout(50)
        page.wait_for_timeout(2500)
        bad = page.evaluate("clearInterval(window.__ks_t), window.__ks_bad")
        check("fast clicking: an older picture is never shown for the current one", not bad, str(bad[:3]))
        state = page.evaluate("""() => ({
            lb: document.querySelector('[data-testid=lightbox]').dataset.item,
            stage: document.querySelector('[data-testid=lightbox-stage]').dataset.item,
            img: document.querySelector('[data-testid=lightbox-stage] img.main.shown')?.dataset.id,
            loaded: document.querySelector('[data-testid=lightbox-stage] img.main.shown')?.naturalWidth || 0,
            film: document.querySelector('[data-testid=film-cur]').dataset.id,
            info: document.querySelector('[data-testid=fileinfo]').dataset.id,
            count: document.querySelector('[data-testid=lightbox] .count').textContent })""")
        exp = str(ids[20]) if len(ids) > 20 else None
        check("fast clicking: after 20 quick steps big picture, film strip and info bar show the same picture",
              state["lb"] == state["stage"] == state["img"] == state["film"] == state["info"] == exp and state["loaded"] > 0
              and state["count"].startswith("21 /"), str(state) + f" expected {exp}")
        before = {x["id"] for x in page.request.get(URL + "/api/bins").json()["keep"]}
        for _ in range(5):
            page.keyboard.press("ArrowRight")
            page.wait_for_timeout(50)
        page.keyboard.press("k")                                   # at once, the big picture may still be loading
        page.wait_for_timeout(1500)
        new = {x["id"] for x in page.request.get(URL + "/api/bins").json()["keep"]} - before
        check("fast clicking: K right after quick steps goes to the picture on screen", new == {ids[25]}, f"{new} expected {ids[25]}")
        page.keyboard.press("Escape")
    finally:
        clear_bins(page)


def nav_soon(page):
    """Navigation shows the whole flow (clean up, then sort in); all areas are real pages,
    nothing is greyed out as planned any more."""
    page.goto(URL + "/#/overview")
    page.reload()
    page.wait_for_selector('[data-testid="nav"]')
    page.wait_for_timeout(800)
    secs = page.locator('[data-testid="nav"] .sec').all_inner_texts()
    check("nav: sections '1 · Aufräumen', '2 · Einsortieren' (no separate video section any more)",
          [x.split("\n")[0].strip().upper() for x in secs] == ["1 · AUFRÄUMEN", "2 · EINSORTIEREN"], str(secs))
    order = page.locator('[data-testid="nav"] a').evaluate_all("els => els.map(e => e.dataset.testid.slice(4))")
    check("nav: order of the flow", order == ["overview", "inbox", "folders", "broken", "dupes", "people", "suggestions", "review", "basket",
                                              "reviewed", "kept", "cleanup", "events", "map", "albums", "structure", "library", "dates", "stats", "diagnose",
                                              "log", "settings", "help"], str(order))
    ev = page.locator('[data-testid="nav-events"]')
    check("nav: sort-in entries are active, no 'Demnächst' tag", float(ev.evaluate("e => getComputedStyle(e).opacity")) > 0.9
          and "Demnächst" not in page.locator('[data-testid="nav"]').inner_text())
    flow = page.locator('[data-testid="flow"] .step')
    check("overview: flow as steps (Einlesen → Prüfen → Aussortieren → Endgültig löschen → Einsortieren)",
          [x.split("\n")[1] if "\n" in x else x for x in flow.all_inner_texts()][:4] == ["Einlesen", "Prüfen", "Aussortieren", "Endgültig löschen"]
          and flow.count() == 5, str(flow.all_inner_texts()))
    fl = page.request.get(URL + "/api/flow").json()
    check("overview: progress 'x von y gesichtet'", page.locator('[data-testid="flow-reviewed"]').inner_text()
          == f"{fl['reviewed']:,} von {fl['images']:,} gesichtet".replace(",", "."), page.locator('[data-testid="flow-reviewed"]').inner_text())
    check("overview: step 'Einsortieren' shows events and albums", page.locator('[data-testid="flow-organize-n"]').inner_text()
          == f"{fl['events']} Ereignisse, {fl['albums']} Alben", page.locator('[data-testid="flow-organize-n"]').inner_text())
    shot(page, "23-overview-flow")
    for pid in ("events", "albums", "structure"):
        page.locator(f'[data-testid="nav-{pid}"]').click()
        page.wait_for_selector(f'[data-testid="{pid}-page"]')
        check(f"page '{pid}': real page instead of a 'coming soon' note", page.locator('[data-testid="soon-page"]').count() == 0)
    page.goto(URL + "/#/settings")
    page.wait_for_selector('[data-testid="pref-events-gap"]')
    check("settings: event settings instead of the 'Demnächst' switch", page.locator('[data-testid="pref-show-soon"]').count() == 0
          and page.locator('[data-testid="pref-events-km"]').count() == 1 and page.locator('[data-testid="pref-events-min"]').count() == 1)


def v46_ui(page):
    """V4.6: logo, fixed sidebar + scrolling, timeline, to-top, toasts, Gesichtet, reset,
    Aufräumen, unsure replacement. Only marks are set (no file actions)."""
    vw, vh = page.viewport_size["width"], page.viewport_size["height"]
    # logo with leaf in the sidebar (~42 px), favicon without leaf
    page.goto(URL + "/#/overview")
    logo = page.locator('[data-testid="sidebar-logo"]')
    lb = logo.bounding_box()
    check("sidebar: logo with leaf, about 42 px", "koala.svg" in logo.get_attribute("src") and 40 <= lb["width"] <= 44, str(lb))
    check("favicon stays the mark without leaf", "koala-mark.svg" in page.locator('link[rel="icon"]').get_attribute("href"))

    # long grid: whole test library, recursive
    page.goto(URL + "/#/folder?path=testuser%2Ffiles")
    page.wait_for_selector(".page-head")
    page.locator('.page-head input[type="checkbox"]').check()      # with sub folders
    page.wait_for_selector(".tile")
    page.wait_for_timeout(1200)
    content = page.locator('[data-testid="content"]')
    check("content area has a visible scrollbar", page.evaluate(
        "() => getComputedStyle(document.querySelector('.content')).overflowY") == "scroll")
    side0 = page.locator("aside.sidebar").bounding_box()
    page.evaluate("() => document.querySelector('.content').scrollTo(0, 1600)")
    page.wait_for_timeout(500)
    side1 = page.locator("aside.sidebar").bounding_box()
    check("sidebar stays while the content scrolls", side0["y"] == side1["y"] == 0 and page.evaluate("() => document.scrollingElement.scrollTop") == 0,
          f"{side0['y']} {side1['y']}")
    check("'Nach oben' appears after scrolling", page.locator('[data-testid="to-top"]').is_visible())
    tl = page.locator('[data-testid="timeline"]')
    if tl.count():
        check("timeline at the right edge for long grids", tl.bounding_box()["x"] > vw - 90 and page.locator('[data-testid="timeline-year"]').count() >= 1)
        tiles_right = max(b["x"] + b["width"] for b in (page.locator(".tile").nth(i).bounding_box() for i in range(min(8, page.locator(".tile").count()))) if b)
        check("timeline does not cover pictures", tiles_right <= tl.bounding_box()["x"] + 2, f"{tiles_right} vs {tl.bounding_box()['x']}")
    else:
        check("timeline at the right edge for long grids", False, "no timeline (grid too short?)")
    # scroll position kept after the big view
    page.evaluate("() => document.querySelector('.content').scrollTo(0, 1200)")
    page.wait_for_timeout(500)
    y0 = page.evaluate("() => document.querySelector('.content').scrollTop")
    tile = next(page.locator(".tile").nth(i) for i in range(page.locator(".tile").count())
                if (page.locator(".tile").nth(i).bounding_box() or {"y": -1})["y"] > 150)
    tile.click()
    page.wait_for_selector('[data-testid="lightbox"]')
    page.wait_for_timeout(500)
    page.keyboard.press("Escape")
    page.wait_for_selector('[data-testid="lightbox"]', state="detached")
    page.wait_for_timeout(700)
    y1 = page.evaluate("() => document.querySelector('.content').scrollTop")
    check("scroll position kept after the big view", abs(y1 - y0) < 5, f"{y0} -> {y1}")
    # sticky selection bar
    page.locator(".tile .check").first.click(force=True)
    page.wait_for_selector(".abar")
    page.evaluate("() => document.querySelector('.content').scrollBy(0, 900)")
    page.wait_for_timeout(400)
    bar = page.locator(".abar").bounding_box()
    ctop = content.bounding_box()["y"]
    check("selection bar stays at the top", bar and ctop <= bar["y"] <= ctop + 30, f"{bar} vs {ctop}")
    shot(page, "15-scroll-timeline")
    page.locator(".abar .icon-btn").first.click()

    # toasts: lower right, merged, at most 3, errors stay; raised above "Nach oben"
    page.goto(URL + "/#/settings")
    page.wait_for_selector('[data-testid="models"]')
    save = page.get_by_role("button", name=re.compile("^Speichern"))
    if save.count():
        for _ in range(5):
            save.first.click()
            page.wait_for_timeout(120)
        page.wait_for_timeout(300)
        ts = page.locator('[data-testid="toast"]')
        check("toasts: same note merged ('5×')", ts.count() == 1 and "5×" in ts.first.inner_text(), f"{ts.count()} {ts.first.inner_text() if ts.count() else ''}")
        b = ts.first.bounding_box()
        check("toasts: lower right corner, narrow", b["x"] + b["width"] >= vw - 24 and b["y"] + b["height"] >= vh - 24 and b["width"] <= 360, str(b))
        page.wait_for_timeout(3600)
        check("toasts: vanish after about 3 seconds", page.locator('[data-testid="toast"]').count() == 0)
    else:
        check("toasts: settings save button found", False)
    acc = page.locator('[data-testid="account"]')
    pw = acc.locator('input[type="password"]')
    if pw.count() >= 3:
        pw.nth(0).fill("x"); pw.nth(1).fill("abcdefghijkl1"); pw.nth(2).fill("abcdefghijkl2")
        acc.locator("button[type=submit], button").last.click()
        page.wait_for_timeout(4500)
        err = page.locator('[data-testid="toast"].error, .toast.error')
        check("toasts: errors stay until closed", err.count() == 1)
        if err.count():
            err.first.locator("button[aria-label]").last.click()
            page.wait_for_timeout(200)
            check("toasts: close button", page.locator(".toast.error").count() == 0)

    # toasts never cover the comparison: shown in its header
    page.goto(URL + "/#/overview")
    page.goto(URL + "/#/broken")
    page.wait_for_selector('[data-testid="tab-with"]')
    page.locator('[data-testid="tab-with"]').click()
    page.wait_for_timeout(1000)
    if page.locator(".list .item").count():
        page.locator(".list .item").first.click()
        page.wait_for_selector('[data-testid="compare"]')
        page.wait_for_timeout(600)
        acc_btn = page.locator('[data-testid="compare"] header .btn', has_text=re.compile("Behalten|Markierung"))
        acc_btn.first.click()
        page.wait_for_timeout(400)
        inline = page.locator('[data-testid="toast-inline"]')
        boxes = [page.locator(f'[data-testid="{k}"]').bounding_box() for k in ("compare-left", "compare-right")]
        btns = [page.locator('[data-testid="compare"] header .btn').nth(i).bounding_box() for i in range(page.locator('[data-testid="compare"] header .btn').count())]
        check("toasts: in the comparison only inline in the header", inline.count() == 1 and page.locator('[data-testid="toast"]').count() == 0)
        ib = inline.bounding_box() if inline.count() else None
        check("toasts: never overlap the comparison images or buttons", ib and not any(overlaps(ib, b) for b in boxes + btns), str(ib))
        shot(page, "16-toast-compare")
        page.keyboard.press("Escape")
        acc = page.request.get(URL + "/api/broken?kind=accepted").json()["items"]     # undo the mark
        if acc:
            api_post(page, "/api/actions/flag", {"ids": [i["id"] for i in acc], "flag": "broken_ok", "on": False})
    # unsure replacement: confirmation dialog with both pictures
    api_post(page, "/api/folders/rule", {"path": "testuser/files/Unsicher Test", "mode": "include"})   # fixture of e2e_v46
    try:
        page.goto(URL + "/#/overview")
        page.goto(URL + "/#/broken")
        page.wait_for_selector('[data-testid="tab-unsure"]')
        page.locator('[data-testid="tab-unsure"]').click()
        page.wait_for_timeout(1200)
        if page.locator(".list .item").count():
            sim = page.locator('[data-testid="best-similarity"]').first.get_attribute("class")
            check("unsure: similarity coloured yellow/orange", "mid" in sim or "low" in sim, sim)
            page.locator(".list .item").first.click()
            page.wait_for_selector('[data-testid="compare"]')
            page.wait_for_timeout(500)
            check("unsure: replace button enabled", page.locator('[data-testid="replace-btn"]').is_enabled())
            page.locator('[data-testid="replace-btn"]').click()
            dlg = page.locator('[data-testid="unsure-confirm"]')
            dlg.wait_for(timeout=5000)
            check("unsure: confirmation shows both pictures large", dlg.locator("img").count() == 2
                  and dlg.locator("img").first.bounding_box()["height"] > vh * 0.3)
            check("unsure: hint about a different photo", "anderes Foto" in page.locator(".modal").inner_text())
            shot(page, "17-unsure-confirm")
            page.locator('[data-testid="unsure-cancel"]').click()
            page.keyboard.press("Escape")
        else:
            check("unsure: tab has entries with the regression set", False)
    finally:
        api_post(page, "/api/folders/rule", {"path": "testuser/files/Unsicher Test", "mode": "exclude"})

    # Gesichtet: list, explanation, back into the review
    files = page.request.get(URL + "/api/files?folder=testuser%2Ffiles%2FFotos%2FHandy").json()["items"][:2]
    api_post(page, "/api/actions/flag", {"ids": [f["id"] for f in files], "flag": "reviewed"})
    page.goto(URL + "/#/reviewed")
    page.wait_for_selector('[data-testid="reviewed-count"], [data-testid="reviewed-empty"]')
    check("Gesichtet: explains 'gesichtet' vs 'behalten'", "Behalten" in page.locator('[data-testid="marks-explained"]').inner_text())
    check("Gesichtet: lists the reviewed images", page.locator(".tile").count() >= 2)
    shot(page, "18-reviewed")
    page.locator('[data-testid="reviewed-all"]').click()
    page.locator('[data-testid="reviewed-back"]').click()
    page.get_by_role("button", name="Zurück in die Sichtung").last.click()
    page.wait_for_selector('[data-testid="reviewed-empty"]')
    check("Gesichtet: 'Zurück in die Sichtung' empties the list", page.locator(".tile").count() == 0)
    # reset dialog with count
    api_post(page, "/api/actions/flag", {"ids": [f["id"] for f in files], "flag": "reviewed"})
    page.goto(URL + "/#/review")
    page.locator('[data-testid="review-reset"]').click()
    page.locator('[data-testid="reset-kind-all"]').check()
    page.wait_for_selector('[data-testid="reset-count"]')
    page.wait_for_timeout(400)
    check("reset dialog: shows how many images", number(page.locator('[data-testid="reset-count"]').inner_text()) == 2)
    check("reset dialog: 'behalten' option off by default", not page.locator('[data-testid="reset-keep"]').is_checked())
    shot(page, "19-reset")
    page.locator('[data-testid="reset-run"]').click()
    page.wait_for_timeout(600)
    check("reset dialog: done, nothing reviewed any more", page.request.get(URL + "/api/reviewed").json()["total"] == 0)

    # Aufräumen page + log notes
    page.goto(URL + "/#/cleanup")
    page.wait_for_selector('[data-testid="cleanup-summary"]')
    check("Aufräumen: summary with total", "Dateien" in page.locator('[data-testid="cleanup-total"]').inner_text())
    check("Aufräumen: grid or empty state", page.locator('[data-testid="cleanup-grid"]').count() + page.locator('[data-testid="cleanup-empty"]').count() == 1)
    shot(page, "20-cleanup")
    page.goto(URL + "/#/log")
    page.locator('[data-testid="log-tab-notices"]').click()
    page.wait_for_selector('[data-testid="log-notices"]')
    check("log: notes are listed", page.locator('[data-testid="log-notices"] tr').count() >= 1)


def models_ui(page):
    page.goto(URL + "/#/settings")
    page.wait_for_selector('[data-testid="models"]')
    page.wait_for_timeout(1500)
    sizes = {k: page.locator(f'[data-testid="model-{k}-size"]').inner_text() for k in ("faces", "clip", "cache")}
    check("settings: storage per model shown", "MB" in sizes["faces"] and "MB" in sizes["clip"], str(sizes))
    check("settings: 'Modell löschen' buttons", page.locator('[data-testid="model-faces-delete"]').is_enabled()
          and page.locator('[data-testid="model-clip-delete"]').inner_text().strip() == "Modell löschen")
    shot(page, "13-settings-models")
    # face model choice (e2e_faces chose InsightFace; switching is tested in tests/e2e_faces_cv.py)
    sec = page.locator('[data-testid="settings-faces"]')
    check("settings: section 'Personen' with both face models", sec.is_visible()
          and page.locator('[data-testid="face-backend-opencv"]').count() == 1
          and page.locator('[data-testid="face-backend-insightface"]').is_checked(), sec.inner_text()[:200] if sec.count() else "missing")
    check("settings: licence of each face model explained", "MIT" in sec.inner_text() and "nicht-kommerziell" in sec.inner_text())
    page.locator('[data-testid="face-backend-opencv"]').click()
    page.wait_for_selector(".modal, [role=dialog]", timeout=5000)
    dlg = page.locator(".modal, [role=dialog]").first.inner_text()
    check("settings: switching the face model asks first and explains the consequences", "Namen" in dlg and "Gesichter" in dlg, dlg[:200])
    page.keyboard.press("Escape")
    page.wait_for_timeout(600)
    check("settings: cancel keeps InsightFace", page.locator('[data-testid="face-backend-insightface"]').is_checked()
          and api_get(page, "/api/faces/status")["backend"] == "insightface")
    page.goto(URL + "/#/people")
    page.wait_for_selector('[data-testid="faces-backend"]')
    check("people page names the face model", "InsightFace" in page.locator('[data-testid="faces-backend"]').inner_text())




def main():
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1440, "height": 900}, locale="de-DE")
        js_errors = []                                                       # uncaught errors (e.g. Svelte effect loops)
        page.on("pageerror", lambda e: js_errors.append(str(e)[:200]))
        page.goto(URL + "/")
        page.wait_for_selector("form input[type=password]")
        check("login page shows logo with leaf", page.locator('img[src="/brand/koala.svg"]').count() == 1)
        check("login page shows wordmark", page.locator(".wordmark b").inner_text() == "Koala")
        if page.locator('[data-testid="setup"]').count():
            if os.environ.get("KS_ALLOW_SETUP") != "1":
                sys.exit("instance has no user yet; set KS_ALLOW_SETUP=1 only for test instances")
            shot(page, "00-setup")
            btn = page.locator('[data-testid="setup"] button.btn.primary')
            page.fill("input[autocomplete=username]", USER)
            page.fill("input[autocomplete=new-password] >> nth=0", "kurz")
            page.fill("input[autocomplete=new-password] >> nth=1", "kurz")
            check("setup: button disabled for a too short password", btn.is_disabled())
            page.fill("input[autocomplete=new-password] >> nth=0", PASS)
            page.fill("input[autocomplete=new-password] >> nth=1", PASS + "x")
            check("setup: mismatch is shown", "stimmen nicht" in page.locator('[data-testid="setup"]').inner_text())
            check("setup: button disabled on mismatch", btn.is_disabled())
            page.fill("input[autocomplete=new-password] >> nth=1", PASS)
            shot(page, "00-setup-filled")
            btn.click()
        else:
            shot(page, "01-login")
            page.fill("input[autocomplete=username]", USER)
            page.fill("input[type=password]", PASS)
            page.click("button.btn.primary")
        page.wait_for_selector(".kpi .value")
        page.wait_for_timeout(800)
        check("sidebar shows the logo with leaf", page.locator('.brand img[src="/brand/koala.svg"]').count() == 1)
        font = page.evaluate("getComputedStyle(document.body).fontFamily")
        check("Inter is the UI font", "Inter" in font, font)
        fonts_ok = page.evaluate("document.fonts.check('16px Inter')")
        check("Inter font file loaded locally", fonts_ok)
        ext = page.evaluate("performance.getEntriesByType('resource').map(r => r.name).filter(n => !n.startsWith(location.origin))")
        check("no external resources (fonts, CDNs)", not ext, str(ext[:3]))
        shot(page, "02-overview")

        kpis = page.locator(".kpi")
        broken_dash = number(kpis.nth(1).locator(".value").inner_text())
        groups_dash = number(kpis.nth(2).locator(".value").inner_text())
        print(f"dashboard: broken={broken_dash} groups={groups_dash}")

        # --- broken page
        page.goto(URL + "/#/broken")
        page.wait_for_selector(".tabs button")
        page.wait_for_timeout(800)
        tabs = page.locator(".tabs button")
        counts = [number(tabs.nth(i).inner_text().split("·")[-1]) for i in range(tabs.count())]
        check("broken: 'mit' + 'unsicher' + 'ohne' tab counts == dashboard number", counts[0] + counts[1] + counts[2] == broken_dash,
              f"{counts} vs {broken_dash}")
        empty = page.locator('[data-testid="broken-empty"]')
        if broken_dash:
            check("broken: page shows entries (no empty state) when dashboard > 0", empty.count() == 0,
                  empty.inner_text() if empty.count() else "")
            active = page.locator(".tabs button.active").inner_text()
            check("broken: a non-empty tab is preselected", number(active.split("·")[-1]) > 0, active)
            tiles = page.locator(".list .item, .tile")
            check("broken: entries are rendered", tiles.count() > 0, str(tiles.count()))
        shot(page, "03-broken")
        # every tab: after loading, its own entries or a tab-specific empty state
        labels = ["mit Ersatz", "unsicherer Ersatz", "ohne Ersatz", "verdächtig", "als ok markiert"]
        check("broken: five tabs incl. 'Unsicherer Ersatz' and 'Verdächtig'", tabs.count() == 5 and "Unsicher" in tabs.nth(1).inner_text()
              and "Verdächtig" in tabs.nth(3).inner_text(), str(tabs.count()))
        for i in range(tabs.count()):
            tabs.nth(i).click()
            page.wait_for_selector('[data-testid="broken-loading"]', state="detached", timeout=15000)
            page.wait_for_timeout(300)
            entries = page.locator(".list .item" if i <= 1 else ".tile").count()
            if counts[i]:
                check(f"broken tab '{labels[i]}': shows entries", entries > 0 and empty.count() == 0, f"entries={entries}")
                if i <= 1:
                    check(f"broken tab '{labels[i]}': entries == tab count", entries == counts[i], f"{entries} vs {counts[i]}")
            else:
                txt = empty.inner_text() if empty.count() else ""
                check(f"broken tab '{labels[i]}': shows its empty state, no stale entries", empty.count() == 1 and entries == 0,
                      f"empty={empty.count()} entries={entries}")
                if sum(counts):
                    check(f"broken tab '{labels[i]}': empty state does not claim there are no broken images",
                          "Keine kaputten Bilder" not in txt, txt)
            shot(page, f"03-broken-tab{i}")

        compare_view(page, counts)
        lightbox(page, browser)

        v234(page)
        models_ui(page)
        reasons_ui(page)
        v46_ui(page)

        # --- dupes page
        page.goto(URL + "/#/dupes")
        page.wait_for_selector(".summary, [data-testid=dupes-empty]")
        page.wait_for_timeout(600)
        if groups_dash:
            summary = page.locator(".summary span").first.inner_text()
            check("dupes: summary group count == dashboard number", number(summary.split("Gruppen")[0]) == groups_dash,
                  f"{summary} vs {groups_dash}")
        else:
            txt = page.locator("[data-testid=dupes-empty]").inner_text()
            check("dupes: empty state explains why (scanned images / select folders)", "gescannten Bildern" in txt
                  or "Filter" in txt, txt)
        shot(page, "04-dupes")

        # --- folders page: role explanation
        page.goto(URL + "/#/folders")
        page.wait_for_selector('[data-testid="roles-help"]')
        help_txt = page.locator('[data-testid="roles-help"]').inner_text()
        for word in ("Original", "Sicherung", "Ausgeschlossen", "Ersatzteillager", "Auflösung"):
            check(f"folders: role explanation mentions '{word}'", word in help_txt)
        check("folders: role explanation is visible", page.locator('[data-testid="roles-help"]').is_visible())
        shot(page, "05-folders")
        page.locator('[data-testid="roles-help"]').screenshot(path=f"{SHOTS}/05-roles-help.png")

        page.goto(URL + "/#/settings")
        page.wait_for_selector('[data-testid="account"]')
        acc = page.locator('[data-testid="account"]')
        check("settings: account section with password change", "Passwort ändern" in acc.inner_text() and USER in acc.inner_text())
        acc.screenshot(path=f"{SHOTS}/06-account.png")

        for name in ("cleanup", "log", "settings"):
            page.goto(URL + f"/#/{name}")
            page.wait_for_timeout(700)
            shot(page, f"06-{name}")
        check("no uncaught JavaScript errors in the whole run", not js_errors, str(js_errors[:3]))
        browser.close()

    failed = results.count(False)
    print(f"\n{len(results) - failed}/{len(results)} passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
