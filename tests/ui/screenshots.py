# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""README screenshots: English interface, SYNTHETIC library only (tests/screenshots_fresh.sh).

On a fresh instance: first-run setup, the setup assistant (adds /photos as source), scan,
then a little state (a few duplicates moved, one broken image replaced - only on the
synthetic library) and PNGs for docs/screenshots/.
Env: KS_URL, KS_USER, KS_PASS, KS_SHOTS (default /out)
"""
import os
import time
import urllib.parse

from playwright.sync_api import sync_playwright

URL = os.environ.get("KS_URL", "http://127.0.0.1:8765").rstrip("/")
USER, PASS = os.environ["KS_USER"], os.environ["KS_PASS"]
SHOTS = os.environ.get("KS_SHOTS", "/out")


def api(page, method, path, body=None):
    return page.evaluate(
        """async ([m, p, b]) => { const r = await fetch(p, {method: m, headers: {'Content-Type': 'application/json', 'X-KoalaSift': '1'},
           body: b === null ? undefined : JSON.stringify(b)}); return r.json() }""", [method, path, body])


def shot(page, name, wait=900):
    page.wait_for_timeout(wait)
    os.makedirs(SHOTS, exist_ok=True)
    page.screenshot(path=f"{SHOTS}/{name}.png")
    print("saved", name, flush=True)


def wait_job(page, kind, timeout=1800):
    t0 = time.time()
    while time.time() - t0 < timeout:
        j = api(page, "GET", "/api/jobs/current")["job"]
        if j and j["kind"] == kind and j["status"] not in ("queued", "running", "paused"):
            return j
        time.sleep(2)
    raise SystemExit("timeout " + kind)


def prepare(page, prefix):
    me = api(page, "GET", "/api/me")
    assert [x["name"] for x in me["libraries"]] == ["Photos"] and me["nextcloud"] is False, "only for the synthetic library"
    wait_job(page, "list")
    api(page, "POST", "/api/folders/rule", {"path": f"{prefix}/Backup", "role": "backup"})
    api(page, "POST", "/api/scan/start")
    wait_job(page, "scan")
    api(page, "PUT", "/api/prefs", {"dry_run": False, "first_write_ack": True})
    d = api(page, "GET", "/api/dupes?mode=exact&limit=50")
    ids = [i["id"] for g in d["groups"][:4] for i in g["items"] if i["id"] != g["keep"]]
    api(page, "POST", "/api/actions/remove", {"ids": ids, "reason": "@manual", "source": "dupes"})
    br = [b for b in api(page, "GET", "/api/broken?kind=with")["items"] if "/Photos/Broken/" in b["path"]]
    if len(br) > 1:
        api(page, "POST", "/api/actions/replace", {"broken_id": br[1]["id"], "candidate_id": br[1]["best"]["id"]})
    api(page, "PUT", "/api/prefs", {"dry_run": True})


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1440, "height": 900}, locale="en-US")
        page.goto(URL + "/")
        page.wait_for_selector('[data-testid="setup"]')
        page.fill("input[autocomplete=username]", USER)
        pw = page.locator("input[autocomplete=new-password]")
        pw.nth(0).fill(PASS)
        pw.nth(1).fill(PASS)
        page.click('[data-testid="setup"] button.btn.primary')

        # setup assistant: the source step with the suggested /photos folder
        page.wait_for_selector('[data-testid="wizard"]')
        page.click('[data-testid="wizard-next"]')
        page.wait_for_timeout(600)
        page.fill('[data-testid="wizard-source-name"]', "Photos")
        shot(page, "wizard")
        page.click('[data-testid="wizard-add-source"]')
        page.wait_for_selector('[data-testid="wizard-added"]')
        page.click('[data-testid="wizard-next"]')
        page.wait_for_selector('[data-testid="wizard-analysis-video"]')
        page.click('[data-testid="wizard-next"]')
        page.click('[data-testid="wizard-finish"]')
        page.wait_for_selector('[data-testid="nav"]')
        prefix = api(page, "GET", "/api/sources")["items"][0]["prefix"]
        prepare(page, prefix)

        page.goto(URL + "/#/overview")
        page.reload()
        page.wait_for_selector(".kpi .value")
        shot(page, "overview", 1500)

        page.goto(URL + "/#/folder?path=" + urllib.parse.quote(f"{prefix}/Photos/Event", safe=""))
        page.wait_for_selector(".grid .tile img")
        shot(page, "folder", 2500)

        page.goto(URL + "/#/broken")
        page.wait_for_selector(".tabs button")
        page.wait_for_timeout(1000)
        items = page.locator(".list .item")
        if items.count():
            items.first.click()
            page.wait_for_selector('[data-testid="compare"]')
            shot(page, "compare", 2000)
            page.keyboard.press("Escape")

        page.goto(URL + "/#/dupes")
        page.wait_for_timeout(1500)
        shot(page, "duplicates", 2000)

        page.goto(URL + "/#/cleanup")
        page.wait_for_timeout(1500)
        shot(page, "cleanup", 2000)
        browser.close()


if __name__ == "__main__":
    main()
