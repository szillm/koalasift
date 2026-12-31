# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Load-test measurements against a KoalaSift instance with a large (synthetic) library.
Runs in the Playwright image (tests/ui/Dockerfile):

  docker run --rm --network host -e KS_URL=... -e KS_USER=... -e KS_PASS=... \\
    -v "$PWD/tests/perf:/work" -v "<out>:/out" koalasift-uitest:local python measure.py <label>

Per page (switched inside the app, like a click in the menu): time until the page shows its
frame (heading, no loading placeholder) and until all its data requests are answered, the
slowest API answer and any error; plus the first full load of the overview after login. Review mode:
time per step to the next picture. Results as JSON in /out/measure-<label>.json and a table.
"""
import json
import os
import sys
import time

from playwright.sync_api import sync_playwright

URL = os.environ.get("KS_URL", "http://127.0.0.1:8765").rstrip("/")
USER, PASS = os.environ["KS_USER"], os.environ["KS_PASS"]
PAGES = ["overview", "folders", "broken", "dupes", "people", "suggestions", "review", "basket", "reviewed", "kept",
         "cleanup", "events", "albums", "structure", "videos", "log", "settings"]
LOADING = ("Laden", "Loading", "lädt", "loading")


def page_ready(page, timeout=60.0) -> bool:
    t0 = time.time()
    while time.time() - t0 < timeout:
        ok = page.evaluate("""(loading) => {
          const h = document.querySelector('.page h1, .page-head h1');
          if (!h) return false;
          const busy = [...document.querySelectorAll('.page .empty, .page .loading')]
            .some(e => loading.some(w => (e.textContent || '').includes(w)));
          return !busy;
        }""", list(LOADING))
        if ok:
            return True
        time.sleep(0.02)
    return False


def main():
    label = sys.argv[1] if len(sys.argv) > 1 else "run"
    folder = os.environ.get("KS_REVIEW_FOLDER", "")
    res = {"label": label, "pages": {}, "review": None}
    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(viewport={"width": 1440, "height": 900}, locale="de-DE")
        page = ctx.new_page()
        page.goto(URL + "/")
        page.fill("input[autocomplete=username]", USER)
        page.fill("input[type=password]", PASS)
        page.click("button.btn.primary")
        page.wait_for_selector('[data-testid="nav"]', timeout=60000)
        t0 = time.time()
        page.reload()
        page.wait_for_function("() => /\\d/.test(document.querySelector('[data-testid=kpi-broken]')?.textContent || '')", timeout=180000)
        res["overview_full_load_s"] = round(time.time() - t0, 3)
        print(f"overview full load (numbers shown): {res['overview_full_load_s']:.2f} s", flush=True)
        IGNORE = ["/api/health", "/api/jobs/current", "/api/thumb/", "/api/preview/", "/api/face/", "/api/original/"]
        JS = """([t0, ignore]) => performance.getEntriesByType('resource')
            .filter(e => e.name.includes('/api/') && !ignore.some(x => e.name.includes(x)) && e.startTime >= t0)
            .map(e => [e.name.split('/api/')[1].slice(0, 60), e.startTime, e.responseEnd, e.responseStatus || 0])"""
        for name in PAGES:
            errors = []
            page.evaluate("h => { location.hash = h }", "#/log" if name != "log" else "#/settings")
            page.wait_for_timeout(2500)
            on_err = lambda e: errors.append(str(e)[:160])  # noqa: E731
            page.on("pageerror", on_err)
            inflight = {}                                  # requests still running (Resource Timing lists finished ones)
            on_req = lambda r: ("/api/" in r.url and not any(x in r.url for x in IGNORE)  # noqa: E731
                                and inflight.__setitem__(r, r.url.split("/api/", 1)[1][:60]))
            on_end = lambda r: inflight.pop(r, None)  # noqa: E731
            page.on("request", on_req)
            page.on("requestfinished", on_end)
            page.on("requestfailed", on_end)
            t0_js = page.evaluate("performance.now()")
            t0 = time.time()
            page.evaluate("h => { location.hash = h }", f"#/{name}")
            page.wait_for_timeout(30)
            ok = page_ready(page, 180)
            first = time.time() - t0                       # frame shown: heading, no loading placeholder
            last_n, stable_since = -1, time.time()
            while time.time() - t0 < 180:                  # then: all data requests of the page answered
                ent = page.evaluate(JS, [t0_js, IGNORE])
                done = all(e[2] > 0 for e in ent) and not inflight
                if len(ent) != last_n or not done:
                    last_n, stable_since = len(ent), time.time()
                elif time.time() - stable_since > 0.5:
                    break
                time.sleep(0.05)
            page.remove_listener("pageerror", on_err)
            for ev, fn in (("request", on_req), ("requestfinished", on_end), ("requestfailed", on_end)):
                page.remove_listener(ev, fn)
            if inflight:                                    # still running after 180 s
                ent = ent + [[u, 0, 0, 0] for u in inflight.values()]
            data_s = max([(e[2] - t0_js) / 1000 for e in ent if e[2] > 0], default=0)
            if inflight:
                data_s = time.time() - t0
            slow = max(ent, key=lambda e: e[2] - e[1], default=("", 0, 0, 0))
            bad = [f"{e[3]} {e[0]}" for e in ent if e[3] >= 400]
            pend = [e[0] for e in ent if e[2] <= 0]
            res["pages"][name] = {"first_render_s": round(first, 3), "data_loaded_s": round(data_s, 3), "ready": ok,
                                  "slowest_api": slow[0], "slowest_api_ms": round(slow[2] - slow[1]), "api_errors": bad,
                                  "js_errors": errors, "pending": pend}
            print(f"{name:12s} frame {first:6.2f} s  data {data_s:6.2f} s  slowest {slow[2] - slow[1]:7.0f} ms {slow[0]}  "
                  f"{bad or ''} {errors or ''} {'PENDING ' + str(pend) if pend else ''}", flush=True)

        os.makedirs("/out", exist_ok=True)
        with open(f"/out/measure-{label}.json", "w") as f:
            json.dump(res, f, indent=1)
        try:
            review(page, folder, res)
        except Exception as e:
            res["review"] = {"error": str(e)[:300]}
            print("review failed:", str(e)[:300], flush=True)
        browser.close()
    with open(f"/out/measure-{label}.json", "w") as f:
        json.dump(res, f, indent=1)


def review(page, folder, res):
    if True:
        # review mode: time per step (→) until the next picture is shown
        page.goto(f"{URL}/#/review")
        page.reload()
        page.wait_for_selector('[data-testid="review-filters"]', timeout=60000)
        page.wait_for_timeout(800)
        if folder:
            page.locator('[data-testid="review-folder"]').fill(folder)
            page.wait_for_timeout(1500)
        page.wait_for_selector('[data-testid="review-start"]:not([disabled])', timeout=180000)
        t0 = time.time()
        page.locator('[data-testid="review-start"]').click()
        page.wait_for_selector('[data-testid="lightbox"]', timeout=60000)
        start_s = time.time() - t0
        page.wait_for_timeout(1500)
        steps = []
        for _ in range(20):
            cur = page.evaluate("document.querySelector('[data-testid=lightbox-stage] img')?.currentSrc || ''")
            t0 = time.time()
            page.keyboard.press("ArrowRight")
            while time.time() - t0 < 10:
                done = page.evaluate("""(cur) => { const i = document.querySelector('[data-testid=lightbox-stage] img');
                    return !!i && i.currentSrc !== cur && i.complete && i.naturalWidth > 0 }""", cur)
                if done:
                    break
                time.sleep(0.01)
            steps.append(time.time() - t0)
        steps.sort()
        res["review"] = {"open_s": round(start_s, 3), "median_step_s": round(steps[len(steps) // 2], 3),
                         "max_step_s": round(steps[-1], 3)}
        print(f"review: open {start_s:.2f} s, step median {steps[len(steps) // 2]:.3f} s, max {steps[-1]:.3f} s", flush=True)


if __name__ == "__main__":
    main()
