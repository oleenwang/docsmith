"""Static sanity checks for the docsmith landing page.

Run from the repository root::

    python site/tools/validate_site.py

Checks:
  1. index.html parses with html.parser and every tag is balanced.
  2. Every local asset referenced by the page exists on disk.
  3. Every in-page anchor (``href="#id"``) resolves to an element id.
  4. The SVG assets are well-formed XML.
  5. The demo data file parses as JavaScript and carries the expected keys.
"""

from __future__ import annotations

import json
import re
import sys
from html.parser import HTMLParser
from pathlib import Path
from xml.etree import ElementTree

SITE = Path(__file__).resolve().parent.parent
PAGE = SITE / "index.html"

VOID_ELEMENTS = {
    "area", "base", "br", "col", "embed", "hr", "img", "input",
    "link", "meta", "param", "source", "track", "wbr",
}


class Checker(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.stack: list[tuple[str, int]] = []
        self.errors: list[str] = []
        self.ids: set[str] = set()
        self.refs: list[tuple[str, str]] = []  # (kind, value)
        self.tags: list[str] = []

    def handle_starttag(self, tag, attrs):
        self.tags.append(tag)
        attributes = dict(attrs)
        if "id" in attributes:
            self.ids.add(attributes["id"])
        for name in ("href", "src"):
            if name in attributes:
                self.refs.append((name, attributes[name]))
        if tag not in VOID_ELEMENTS:
            self.stack.append((tag, self.getpos()[0]))

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in VOID_ELEMENTS:
            self.stack.pop()

    def handle_endtag(self, tag):
        if tag in VOID_ELEMENTS:
            return
        if not self.stack:
            self.errors.append(f"line {self.getpos()[0]}: </{tag}> with nothing open")
            return
        open_tag, open_line = self.stack.pop()
        if open_tag != tag:
            self.errors.append(
                f"line {self.getpos()[0]}: </{tag}> closes <{open_tag}> opened on line {open_line}"
            )


def main() -> int:
    problems: list[str] = []

    html = PAGE.read_text(encoding="utf-8")
    checker = Checker()
    checker.feed(html)
    checker.close()
    problems.extend(checker.errors)
    for tag, line in checker.stack:
        problems.append(f"line {line}: <{tag}> is never closed")

    if "<!DOCTYPE html>" not in html:
        problems.append("missing <!DOCTYPE html>")
    if 'lang="en"' not in html:
        problems.append("missing lang attribute on <html>")
    if "<title>" not in html:
        problems.append("missing <title>")

    # 2 + 3: references
    for kind, value in checker.refs:
        if not value:
            continue
        if value.startswith(("http://", "https://", "mailto:", "data:")):
            continue
        if value.startswith("#"):
            anchor = value[1:]
            if anchor not in checker.ids:
                problems.append(f"anchor {value} has no matching id")
            continue
        target = value.split("#", 1)[0].split("?", 1)[0]
        if not target:
            continue
        path = SITE / target
        if not path.exists():
            problems.append(f"{kind}={value} does not exist on disk")
        elif target.endswith((".html", ".css", ".js")) and path.is_file():
            if path.suffix == ".js":
                body = path.read_text(encoding="utf-8")
                if not body.strip():
                    problems.append(f"{target} is empty")

    # 4: SVG well-formedness
    for svg in sorted((SITE / "assets").glob("*.svg")):
        try:
            ElementTree.parse(svg)
        except ElementTree.ParseError as exc:
            problems.append(f"{svg.name} is not well-formed XML: {exc}")

    # 5: demo data
    demo_data = SITE / "demo-data.js"
    text = demo_data.read_text(encoding="utf-8")
    match = re.search(r"window\.DOCSMITH_DEMO\s*=\s*(\{.*\});\s*$", text, re.DOTALL)
    if not match:
        problems.append("demo-data.js does not assign window.DOCSMITH_DEMO")
    else:
        data = json.loads(match.group(1))
        for key in ("samples", "table", "confidence_note"):
            if key not in data:
                problems.append(f"demo-data.js is missing the key {key!r}")
        if len(data.get("samples", [])) != 3:
            problems.append("demo-data.js should hold exactly 3 invoice samples")

    if problems:
        print(f"{len(problems)} problem(s):")
        for problem in problems:
            print(f"  - {problem}")
        return 1

    print("ok   index.html parses, tags are balanced")
    print(f"ok   {len(checker.refs)} references checked, all local files exist")
    print(f"ok   {len(checker.ids)} ids, all in-page anchors resolve")
    print(f"ok   {len(list((SITE / 'assets').glob('*.svg')))} SVG assets are well-formed")
    print("ok   demo-data.js parses and carries the expected keys")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
