# Publish report - docsmith landing page

**Date:** 2026-12-12
**Live URL:** <https://oleenwang.github.io/docsmith/>
**Repository:** <https://github.com/oleenwang/docsmith>
**Branch used:** `gh-pages` (orphan branch, site files only - the published
`main` branch of the library was not modified)

---

## 1. Did Pages publish?

Yes.

```
GET /repos/oleenwang/docsmith/pages -> HTTP 200
{
  "status": "built",
  "html_url": "https://oleenwang.github.io/docsmith/",
  "source": { "branch": "gh-pages", "path": "/" },
  "build_type": "legacy",
  "https_enforced": true
}
```

`status` was `building` for the first minute and then became `built`.

The live URL was fetched from this machine and answered **HTTP 200** with the
real page (17,198 bytes). Every asset the page references was fetched over
the network and answered **HTTP 200**:

```
index.html  HTTP 200  17198 bytes
assets/favicon.svg  HTTP 200  663 bytes
style.css  HTTP 200  10826 bytes
assets/logo.svg  HTTP 200  675 bytes
demo-data.js  HTTP 200  10296 bytes
demo.js  HTTP 200  40470 bytes
```

No TLS problem was hit: the calls were made with the workspace CA bundle
(`venture/collab/ca-bundle.pem`), and `github.io` validated against it.

### How it was published without git

There is no `git` binary on this machine, so the GitHub REST API was used
directly (`site/tools/publish_pages.py`):

1. `POST /repos/oleenwang/docsmith/git/blobs` - one blob per file
2. `POST /repos/oleenwang/docsmith/git/trees` - one tree holding them
   (no `base_tree`, so the branch contains the site and nothing else)
3. `POST /repos/oleenwang/docsmith/git/commits` - one root commit
4. `POST /repos/oleenwang/docsmith/git/refs` - `refs/heads/gh-pages`
5. `POST /repos/oleenwang/docsmith/pages` - `{"source": {"branch": "gh-pages", "path": "/"}}`

The branch tip moves with every publish, because the report itself lives on
the branch. The current tip can be read with:

```
GET /repos/oleenwang/docsmith/git/ref/heads/gh-pages
```

The `docs/` fallback was **not** needed and was **not** used: nothing on the
published `main` branch was touched.

---

## 2. Files

Published on `gh-pages` (and kept in `venture/overseas/public-repo/site/`):

| File | Purpose |
| --- | --- |
| `index.html` | The landing page (English + a 中文 section) |
| `style.css` | Hand-written CSS, light/dark, system font stack |
| `demo.js` | Browser approximation of the Python rules + page wiring |
| `demo-data.js` | **Generated**: the real Python outputs for the four samples |
| `assets/logo.svg` | Hand-written SVG logo (no binary assets) |
| `assets/favicon.svg` | Hand-written SVG favicon |
| `samples/invoice-clean.txt` | Demo sample 1 |
| `samples/invoice-messy.txt` | Demo sample 2 |
| `samples/invoice-itemized.txt` | Demo sample 3 |
| `samples/table-messy.csv` | Demo sample 4 (table normalization) |
| `tools/generate_demo_data.py` | Regenerates `demo-data.js` from the real library |
| `tools/validate_site.py` | HTML / link / asset / SVG validation |
| `tools/check_demo_parity.js` | JavaScript vs Python output parity check |
| `tools/publish_pages.py` | The publisher described above |
| `tools/check_pages.py` | Reads the Pages API status and fetches the live URL |
| `tools/check_live.py` | Fetches the live page and every referenced asset |
| `tools/gh_probe.py` | Prints the repository state for this report |
| `README.md` | How to publish and how to regenerate the demo data |
| `PUBLISH-REPORT.md` | This file |

No screenshots, no binary assets, no CDN references, no web fonts, no npm and
no build step. The page works when opened directly from `file://`.

---

## 3. The real Python outputs behind the demo

Every JSON object shown in the demo came out of the real package. They were
captured by running:

```bash
python site/tools/generate_demo_data.py
```

against `site/samples/` with Python 3.12.14 (Windows), and are stored verbatim
in `demo-data.js`.

### Sample 1 - clean invoice (`samples/invoice-clean.txt`)

```json
{
  "source": "(pasted text)",
  "text_length": 336,
  "needs_review": false,
  "confidence_note": "confidence is a rule-strength score in [0, 1], not a calibrated probability",
  "fields": {
    "vendor":    { "value": "Acme Robotics Ltd", "confidence": 0.9,  "evidence": "From: Acme Robotics Ltd", "note": "matched an explicit vendor/supplier label" },
    "invoice_no":{ "value": "INV-2026-001",      "confidence": 0.9,  "evidence": "Invoice No: INV-2026-001", "note": "matched an explicit invoice number label" },
    "date":      { "value": "2026-12-05",        "confidence": 0.95, "evidence": "Invoice Date: 2026-12-05", "note": "" },
    "currency":  { "value": "EUR",               "confidence": 0.95, "evidence": "explicit code EUR", "note": "" },
    "total":     { "value": 416.48,              "confidence": 0.95, "evidence": "Total Due: EUR 416.48", "note": "" },
    "tax":       { "value": 66.5,                "confidence": 0.75, "evidence": "Tax 19%    66.50", "note": "" },
    "tax_rate":  { "value": 19.0,                "confidence": 0.85, "evidence": "Tax 19%    66.50", "note": "percentage shown on the document" },
    "line_items":{ "value": 2,                   "confidence": 0.8,  "evidence": "Description              Qty   Unit Price   Amount", "note": "counted non-empty rows after the item header at line 8" }
  },
  "warnings": []
}
```

### Sample 2 - messy invoice (`samples/invoice-messy.txt`)

```json
{
  "source": "(pasted text)",
  "text_length": 84,
  "needs_review": true,
  "confidence_note": "confidence is a rule-strength score in [0, 1], not a calibrated probability",
  "fields": {
    "vendor":     { "value": "NORTHWIND TRADING", "confidence": 0.5,  "evidence": "NORTHWIND TRADING", "note": "no vendor label found; used the first non-label line" },
    "invoice_no": { "value": null, "confidence": 0.0, "evidence": "", "note": "no invoice number with a digit was found" },
    "date":       { "value": "2026-04-03", "confidence": 0.45, "evidence": "date 03/04/2026", "note": "day/month order is ambiguous; assumed DD/MM/YYYY; verify against the source" },
    "currency":   { "value": null, "confidence": 0.0, "evidence": "", "note": "no currency code or symbol found" },
    "total":      { "value": null, "confidence": 0.0, "evidence": "", "note": "no total-like label with an amount was found" },
    "tax":        { "value": null, "confidence": 0.0, "evidence": "", "note": "no tax amount found; it was not derived from the total or a rate" },
    "tax_rate":   { "value": null, "confidence": 0.0, "evidence": "", "note": "no percentage rate found" },
    "line_items": { "value": null, "confidence": 0.0, "evidence": "", "note": "no item rows could be counted" }
  },
  "warnings": []
}
```

### Sample 3 - multi-line itemized invoice (`samples/invoice-itemized.txt`)

```json
{
  "source": "(pasted text)",
  "text_length": 626,
  "needs_review": false,
  "confidence_note": "confidence is a rule-strength score in [0, 1], not a calibrated probability",
  "fields": {
    "vendor":     { "value": "Harbor Lights Studio", "confidence": 0.9,  "evidence": "Bill From: Harbor Lights Studio", "note": "matched an explicit vendor/supplier label" },
    "invoice_no": { "value": "HB-2026-7788", "confidence": 0.9, "evidence": "Invoice #: HB-2026-7788", "note": "matched an explicit invoice number label" },
    "date":       { "value": "2026-12-03", "confidence": 0.95, "evidence": "Invoice Date: Dec 3, 2026", "note": "" },
    "currency":   { "value": "USD", "confidence": 0.95, "evidence": "explicit code USD", "note": "" },
    "total":      { "value": 16434.0, "confidence": 0.95, "evidence": "Total Due: $16,434.00", "note": "" },
    "tax":        { "value": 1494.0, "confidence": 0.9, "evidence": "Sales Tax (10%)                       1494.00", "note": "" },
    "tax_rate":   { "value": 10.0, "confidence": 0.85, "evidence": "Sales Tax (10%)                       1494.00", "note": "percentage shown on the document" },
    "line_items": { "value": 5, "confidence": 0.8, "evidence": "Description                          Qty   Unit Price    Amount", "note": "counted non-empty rows after the item header at line 8" }
  },
  "warnings": []
}
```

### Sample 4 - messy table (`samples/table-messy.csv`)

```json
{
  "source": "samples/table-messy.csv",
  "delimiter": ",",
  "row_count": 4,
  "column_count": 4,
  "header": ["sku", "description", "qty", "unit_price"],
  "rows": [
    ["A-100", "Widget A", 2, 9.99],
    ["A-101", "Widget B", 3, 9.99],
    ["A-102", "Gadget C", 5, 19.5],
    [null,    "Bundle D", 1, 99]
  ],
  "stats": [
    { "name": "sku",         "kind": "text",    "non_empty": 3, "nulls": 1, "unique": 3, "min": null,   "max": null,  "sum": null,   "mean": null,   "unparsed": 3, "sample": ["A-100", "A-101", "A-102"] },
    { "name": "description", "kind": "text",    "non_empty": 4, "nulls": 0, "unique": 4, "min": null,   "max": null,  "sum": null,   "mean": null,   "unparsed": 4, "sample": ["Widget A", "Widget B", "Gadget C"] },
    { "name": "qty",         "kind": "numeric", "non_empty": 4, "nulls": 0, "unique": 4, "min": 1.0,    "max": 5.0,  "sum": 11.0,   "mean": 2.75,   "unparsed": 0, "sample": ["2", "3", "5"] },
    { "name": "unit_price",  "kind": "numeric", "non_empty": 4, "nulls": 0, "unique": 3, "min": 9.99,   "max": 99.0, "sum": 138.48, "mean": 34.62,  "unparsed": 0, "sample": ["9.99", "9.99", "19.5"] }
  ],
  "warnings": []
}
```

The complete, unabridged JSON for all four samples is in
`site/demo-data.js`.

---

## 4. Demo accuracy caveat

The page labels the browser demo honestly, in two places (a note above the
demo and a note in the footer of the page body):

> The parsing in this browser tab is a JavaScript approximation of the Python
> rules, written so that this static page can show something. The Python
> library is authoritative.

`demo.js` is a line-by-line port of the subset of `docsmith/invoice.py` and
`docsmith/tables.py` that the demo needs: vendor label matching, invoice
number matching, the date candidates and the ambiguity rule, currency codes and
symbols, the total-label priority table, tax amount and rate, and the
line-item counter. For the table demo it ports the delimiter sniffer, header
de-duplication, cell normalization, ragged-row padding, empty-column dropping
and the per-column statistics.

The port is verified, not asserted. `site/tools/check_demo_parity.js` runs the
JavaScript against the recorded Python outputs and compares them field by
field:

```
$ node site/tools/check_demo_parity.js
ok   invoice sample "clean" matches the Python output
ok   invoice sample "messy" matches the Python output
ok   invoice sample "itemized" matches the Python output
ok   table sample matches the Python output
all samples match
```

(The JavaScript uses Neumaier compensated summation for the column `sum`, to
match CPython 3.12's `sum()` exactly; without it the last decimal digit of
`138.48` drifted.)

Caveats that remain true:

* The parity check covers the four bundled samples. Text the user pastes is
  parsed by the JavaScript approximation only; for anything that matters, run
  the Python library.
* The demo shows the invoice and table rules only. PDF and DOCX reading happen
  in Python and cannot run in a browser at all.

---

## 5. Validation that was run

```bash
$ python site/tools/validate_site.py
ok   index.html parses, tags are balanced
ok   20 references checked, all local files exist
ok   19 ids, all in-page anchors resolve
ok   2 SVG assets are well-formed
ok   demo-data.js parses and carries the expected keys

$ node site/tools/check_demo_parity.js
ok   invoice sample "clean" matches the Python output
ok   invoice sample "messy" matches the Python output
ok   invoice sample "itemized" matches the Python output
ok   table sample matches the Python output
all samples match

$ python site/tools/check_live.py
index.html  HTTP 200  17198 bytes
ok   assets/favicon.svg  HTTP 200  663 bytes
ok   style.css  HTTP 200  10826 bytes
ok   assets/logo.svg  HTTP 200  675 bytes
ok   demo-data.js  HTTP 200  10296 bytes
ok   demo.js  HTTP 200  40470 bytes
demo-data.js carries 3 samples
page mentions the repo URL: True
```

What was checked:

* `index.html` parses with Python's `html.parser` and every tag is balanced
  (no unclosed elements, no mismatched closes, `DOCTYPE`, `lang` and `<title>`
  present).
* Every local `href`/`src` in the page resolves to a file that exists on disk.
* Every in-page anchor (`#what`, `#quickstart`, `#demo`, `#api`, `#status`,
  `#zh`, `#top`, `#main`) resolves to an element id in the page.
* Both SVG assets parse as well-formed XML.
* `demo-data.js` parses as JSON inside its `window.DOCSMITH_DEMO = {...}`
  assignment and carries `samples`, `table` and `confidence_note`.
* The published page and every asset it references answer HTTP 200 over the
  network.

Not done: no browser screenshot. There is no browser automation in this
environment, so the layout was reviewed as source, not as a rendered image.

---

## 6. Still a placeholder - the user must fill these in

| Placeholder | Where | What to do |
| --- | --- | --- |
| `hello@example.com` | `index.html`, footer link and the TODO line next to it; `site/README.md` | Replace with the real contact address. RFC 2606 reserved address, it does not receive mail. |
| x402 wallet address and the final price list | `index.html`, "Hosted API" section (`TODO:` line) | Add the live wallet address and confirm the per-call prices before any outreach that mentions paying. |
| Hosted API host and TLS | `index.html`, "Hosted API" and "Status" sections | `http://47.85.56.25:8649` is plain HTTP today. Swap in the HTTPS hostname once the parallel work lands, and drop the warning about unencrypted connections. |
| "Last updated: 2026-12-12" | `index.html`, Status section | Bump this when the page or the library changes. |
| Distribution name | `index.html` install note, `site/README.md` | The name `docsmith` on PyPI belongs to an unrelated project (v1.1.1, a YAML-to-Word generator). `pip install docsmith` would install that one, so the page currently tells people to install from the repository. Pick a scoped name before publishing to PyPI. |
| Version badge `v0.1.0` | `index.html` hero | Update when the library version changes. |

## 7. Things worth knowing

* The hosted API is presented as **in preview**, not as a live paid service.
  The page says it answers requests but is not ready for real payments, and it
  warns that the endpoint is plain HTTP at the moment.
* Nothing under `venture/overseas/public-repo/` outside `site/` was modified,
  and the published `main` branch of the GitHub repository was not touched.
* The PyPI name conflict above was found while writing the install section; it
  is a publishing decision for the owner, not something this page resolves.
