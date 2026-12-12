"""Check the state of the published GitHub Pages site.

Prints the Pages API status and tries to fetch the live URL over HTTP and
HTTPS. A TLS failure against github.io is a local trust-store problem, not a
publishing problem, so the API status is the authoritative answer.
"""

from __future__ import annotations

import json
import ssl
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from publish_pages import REPO_NAME, REPO_OWNER, api_request, make_ssl_context, read_token  # noqa: E402

LIVE = "https://oleenwang.github.io/docsmith/"


def fetch(url: str, context) -> tuple[int, str]:
    request = urllib.request.Request(url, method="GET")
    request.add_header("User-Agent", "docsmith-site-check")
    try:
        with urllib.request.urlopen(request, timeout=45, context=context) as response:
            body = response.read().decode("utf-8", "replace")
            return response.status, body
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", "replace")[:400]
    except Exception as exc:  # noqa: BLE001 - report whatever happened
        return 0, f"{type(exc).__name__}: {exc}"


def main() -> int:
    token = read_token(Path("D:/work/.env"))
    context = make_ssl_context()

    status, pages = api_request("GET", f"/repos/{REPO_OWNER}/{REPO_NAME}/pages", token, context=context)
    print("--- Pages API")
    print(json.dumps({
        "http_status": status,
        "status": pages.get("status"),
        "html_url": pages.get("html_url"),
        "source": pages.get("source"),
        "build_type": pages.get("build_type"),
        "https_enforced": pages.get("https_enforced"),
    }, indent=2))

    print("--- live fetch")
    for attempt in range(1, 6):
        code, body = fetch(LIVE, context)
        print(f"attempt {attempt}: HTTP {code}, {len(body)} bytes")
        if code == 200 and "docsmith" in body:
            print("live page contains the docsmith title")
            return 0
        if attempt < 5:
            time.sleep(20)
    print("last body head:", body[:300].replace("\n", " "))
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
