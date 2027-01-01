# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Targeted waiting for the UI tests: instead of a fixed pause, wait until the page has had no
request in flight for a short quiet time (data, thumbnails, videos). The old pause stays the upper
limit, so a page that keeps loading never makes a test slower than before."""
import time

_NET: dict[int, "_Net"] = {}


class _Net:
    def __init__(self, page):
        self.open = 0
        self.last = time.monotonic()
        page.on("request", self._up)
        page.on("requestfinished", self._down)
        page.on("requestfailed", self._down)

    def _up(self, _r):
        self.open += 1
        self.last = time.monotonic()

    def _down(self, _r):
        self.open = max(0, self.open - 1)
        self.last = time.monotonic()


def track(page) -> None:
    """Start watching a page's requests (call right after new_page(); settle() does it lazily)."""
    if id(page) not in _NET:
        _NET[id(page)] = _Net(page)


def settle(page, max_ms: int, quiet_ms: int = 350) -> None:
    """Return once no request has been open for quiet_ms (at least quiet_ms in total), at the latest after max_ms."""
    track(page)
    net = _NET[id(page)]
    t0 = time.monotonic()
    while True:
        page.wait_for_timeout(50)
        now = time.monotonic()
        waited = (now - t0) * 1000
        if waited >= max_ms:
            return
        if net.open == 0 and waited >= quiet_ms and (now - net.last) * 1000 >= quiet_ms:
            return
