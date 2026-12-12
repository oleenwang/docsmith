"""Small helper: print the GitHub repo state used by the publish report."""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from publish_pages import API, REPO_NAME, REPO_OWNER, api_request, make_ssl_context, read_token  # noqa: E402


def main() -> int:
    token = read_token(Path("D:/work/.env"))
    context = make_ssl_context()
    for label, path in [
        ("repo", f"/repos/{REPO_OWNER}/{REPO_NAME}"),
        ("branches", f"/repos/{REPO_OWNER}/{REPO_NAME}/branches"),
        ("pages", f"/repos/{REPO_OWNER}/{REPO_NAME}/pages"),
    ]:
        status, body = api_request("GET", path, token, context=context)
        if label == "repo" and status == 200:
            body = {
                "full_name": body.get("full_name"),
                "private": body.get("private"),
                "default_branch": body.get("default_branch"),
                "html_url": body.get("html_url"),
                "updated_at": body.get("updated_at"),
                "stargazers_count": body.get("stargazers_count"),
                "open_issues_count": body.get("open_issues_count"),
                "license": (body.get("license") or {}).get("spdx_id"),
                "size": body.get("size"),
            }
        elif label == "branches" and status == 200:
            body = [b.get("name") for b in body]
        print(f"--- {label} (HTTP {status})")
        print(json.dumps(body, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
