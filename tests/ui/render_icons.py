# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Render PNG app icons from frontend/public/brand/koala.svg (run inside koalasift-uitest:local).

    python render_icons.py <brand dir>
Writes icon-192.png, icon-512.png and apple-touch-icon.png (180) on the brand background.
"""
import pathlib
import sys

from playwright.sync_api import sync_playwright

BG = "#16191B"
brand = pathlib.Path(sys.argv[1])
svg = (brand / "koala.svg").read_text()

with sync_playwright() as p:
    browser = p.chromium.launch()
    for name, size in (("icon-192.png", 192), ("icon-512.png", 512), ("apple-touch-icon.png", 180)):
        page = browser.new_page(viewport={"width": size, "height": size})
        pad = round(size * 0.1)
        page.set_content(
            f'<html><body style="margin:0;background:{BG};display:grid;place-items:center;'
            f'width:{size}px;height:{size}px">'
            f'<div style="width:{size - 2 * pad}px;height:{size - 2 * pad}px">{svg}</div></body></html>')
        page.add_style_tag(content="svg{width:100%;height:100%;display:block}")
        page.screenshot(path=str(brand / name), omit_background=False)
        page.close()
    browser.close()
print("ok")
