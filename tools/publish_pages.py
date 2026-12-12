"""Publish the docsmith landing page to GitHub Pages without a git binary.

The script talks to the GitHub REST API with ``urllib`` only:

  * ``POST /repos/{owner}/{repo}/git/blobs``  - one blob per file
  * ``POST /repos/{owner}/{repo}/git/trees``  - one tree that holds them
  * ``POST /repos/{owner}/{repo}/git/commits``- one commit on top of the tree
  * ``POST /repos/{owner}/{repo}/git/refs``   - the ``gh-pages`` branch
  * ``POST /repos/{owner}/{repo}/pages``      - enable Pages for that branch

Usage::

    python site/tools/publish_pages.py            # publish and report
    python site/tools/publish_pages.py --dry-run  # only list what would be sent

The token is read from the ``GITHUB_TOKEN`` key of the ``.env`` file whose
path is given by ``--env`` (default ``D:/work/.env``). The token is never
written to disk or to stdout.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import ssl
import sys
import urllib.error
import urllib.request
from pathlib import Path

SITE = Path(__file__).resolve().parent.parent
REPO_OWNER = "oleenwang"
REPO_NAME = "docsmith"
BRANCH = "gh-pages"
API = "https://api.github.com"

# Files published to the site branch. Paths are relative to site/.
PUBLISH_FILES = [
    "index.html",
    "style.css",
    "demo.js",
    "demo-data.js",
    "README.md",
    "PUBLISH-REPORT.md",
    "assets/logo.svg",
    "assets/favicon.svg",
    "samples/invoice-clean.txt",
    "samples/invoice-messy.txt",
    "samples/invoice-itemized.txt",
    "samples/table-messy.csv",
    "tools/generate_demo_data.py",
    "tools/validate_site.py",
    "tools/check_demo_parity.js",
    "tools/publish_pages.py",
    "tools/check_pages.py",
    "tools/check_live.py",
    "tools/gh_probe.py",
]


def read_token(env_path: Path) -> str:
    for raw in env_path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        if key.strip() == "GITHUB_TOKEN":
            return value.strip().strip('"').strip("'")
    raise SystemExit(f"GITHUB_TOKEN not found in {env_path}")


def make_ssl_context() -> ssl.SSLContext:
    here = Path(__file__).resolve()
    for parent in here.parents:
        candidate = parent / "venture" / "collab" / "ca-bundle.pem"
        if candidate.exists():
            os.environ.setdefault("SSL_CERT_FILE", str(candidate))
            return ssl.create_default_context(cafile=str(candidate))
    return ssl.create_default_context()


def api_request(method: str, path: str, token: str, payload=None, context=None):
    """Return ``(status, body)``. HTTP errors are returned, not raised."""
    url = path if path.startswith("http") else API + path
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    request = urllib.request.Request(url, data=data, method=method)
    request.add_header("Accept", "application/vnd.github+json")
    request.add_header("X-GitHub-Api-Version", "2022-11-28")
    request.add_header("User-Agent", "docsmith-site-publisher")
    if token:
        request.add_header("Authorization", f"Bearer {token}")
    if data is not None:
        request.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(request, timeout=60, context=context) as response:
            body = response.read().decode("utf-8", "replace")
            return response.status, (json.loads(body) if body.strip() else {})
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")
        try:
            parsed = json.loads(detail)
            message = parsed.get("message", detail)
        except json.JSONDecodeError:
            message = detail
        return exc.code, {"message": message}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env", default="D:/work/.env", help="path to the .env file with GITHUB_TOKEN")
    parser.add_argument("--dry-run", action="store_true", help="do not send anything")
    args = parser.parse_args()

    token = read_token(Path(args.env))
    context = make_ssl_context()

    files = []
    for relative in PUBLISH_FILES:
        path = SITE / relative
        if not path.exists():
            print(f"skip   {relative} (missing)")
            continue
        files.append((relative, path.read_bytes()))
    print(f"{len(files)} file(s) to publish on branch {BRANCH}")

    if args.dry_run:
        for relative, content in files:
            print(f"  {relative}  {len(content)} bytes")
        return 0

    # 1. blobs
    entries = []
    for relative, content in files:
        status, blob = api_request(
            "POST",
            f"/repos/{REPO_OWNER}/{REPO_NAME}/git/blobs",
            token,
            {"content": base64.b64encode(content).decode("ascii"), "encoding": "base64"},
            context,
        )
        if status not in (200, 201):
            raise SystemExit(f"blob upload for {relative} failed: {blob}")
        entries.append({"path": relative, "mode": "100644", "type": "blob", "sha": blob["sha"]})
        print(f"blob   {relative} -> {blob['sha'][:10]}")

    # 2. tree (no base_tree: the branch holds only the site)
    status, tree = api_request(
        "POST",
        f"/repos/{REPO_OWNER}/{REPO_NAME}/git/trees",
        token,
        {"tree": entries},
        context,
    )
    if status not in (200, 201):
        raise SystemExit(f"tree creation failed: {tree}")
    print(f"tree   {tree['sha']}")

    # 3. commit
    status, commit = api_request(
        "POST",
        f"/repos/{REPO_OWNER}/{REPO_NAME}/git/commits",
        token,
        {
            "message": "Publish the docsmith landing page",
            "tree": tree["sha"],
            "parents": [],
        },
        context,
    )
    if status not in (200, 201):
        raise SystemExit(f"commit creation failed: {commit}")
    print(f"commit {commit['sha']}")

    # 4. branch (create it, or move it if it already exists)
    status, payload = api_request(
        "POST",
        f"/repos/{REPO_OWNER}/{REPO_NAME}/git/refs",
        token,
        {"ref": f"refs/heads/{BRANCH}", "sha": commit["sha"]},
        context,
    )
    if status not in (200, 201):
        status, payload = api_request(
            "PATCH",
            f"/repos/{REPO_OWNER}/{REPO_NAME}/git/refs/heads/{BRANCH}",
            token,
            {"sha": commit["sha"], "force": True},
            context,
        )
        if status not in (200, 201):
            raise SystemExit(f"could not create or update {BRANCH}: {payload}")
        print(f"branch refs/heads/{BRANCH} moved -> {commit['sha']}")
    else:
        print(f"branch refs/heads/{BRANCH} created -> {commit['sha']}")

    # 5. Pages
    status, pages = api_request(
        "POST",
        f"/repos/{REPO_OWNER}/{REPO_NAME}/pages",
        token,
        {"source": {"branch": BRANCH, "path": "/"}},
        context,
    )
    if status not in (200, 201, 409):
        print(f"pages  POST returned {status}: {pages.get('message')}")
    print(f"pages  status={pages.get('status')} url={pages.get('html_url')}")

    # 6. read it back
    status, pages = api_request("GET", f"/repos/{REPO_OWNER}/{REPO_NAME}/pages", token, context=context)
    print(json.dumps({
        "http_status": status,
        "status": pages.get("status"),
        "html_url": pages.get("html_url"),
        "source": pages.get("source"),
        "build_type": pages.get("build_type"),
        "https_enforced": pages.get("https_enforced"),
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
