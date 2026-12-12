"""Fetch the published page and every asset it references, over the network."""

from __future__ import annotations

import re
import ssl
import sys
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from publish_pages import make_ssl_context  # noqa: E402

LIVE = "https://oleenwang.github.io/docsmith/"


def fetch(url: str, context):
    request = urllib.request.Request(url, method="GET")
    request.add_header("User-Agent", "docsmith-site-check")
    try:
        with urllib.request.urlopen(request, timeout=45, context=context) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()


def main() -> int:
    context = make_ssl_context()
    status, body = fetch(LIVE, context)
    html = body.decode("utf-8", "replace")
    print(f"index.html  HTTP {status}  {len(body)} bytes")

    refs = re.findall(r'(?:src|href)="([^"#:]+)"', html)
    refs = [r for r in refs if not r.startswith(("http", "mailto", "data:")) and "." in r.split("/")[-1]]
    seen = []
    for ref in refs:
        if ref in seen:
            continue
        seen.append(ref)
        url = LIVE + ref
        code, data = fetch(url, context)
        flag = "ok " if code == 200 else "FAIL"
        print(f"{flag} {ref}  HTTP {code}  {len(data)} bytes")
        if code != 200:
            return 1

    code, data = fetch(LIVE + "demo-data.js", context)
    text = data.decode("utf-8", "replace")
    print("demo-data.js carries", text.count('"id":'), "samples")
    print("page mentions the repo URL:", "github.com/oleenwang/docsmith" in html)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
