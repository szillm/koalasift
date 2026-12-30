# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 szillm
"""Start the web server. X-Forwarded-* headers are only honoured from KS_TRUSTED_PROXIES."""
import uvicorn

from .config import settings


def main() -> None:
    proxies = settings.trusted_proxies
    uvicorn.run("koalasift.main:app", host="0.0.0.0", port=8765,
                proxy_headers=bool(proxies), forwarded_allow_ips=proxies or None,
                server_header=False)


if __name__ == "__main__":
    main()
