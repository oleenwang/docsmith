# docsmith landing page

A single-page, dependency-free home page for
[docsmith](https://github.com/oleenwang/docsmith). Plain HTML, hand-written CSS
and hand-written JavaScript: no frameworks, no CDN, no build step, no npm. It
works when opened straight from the file system and when served by GitHub
Pages.

```
site/
  index.html                 the page
  style.css                 styles (light and dark, system font stack)
  demo.js                   browser approximation of the docsmith rules
  demo-data.js              generated: real Python outputs for the samples
  assets/logo.svg           logo
  assets/favicon.svg        favicon
  samples/                  the three invoice samples and one messy CSV
  tools/                    generator, validators and the publisher
  PUBLISH-REPORT.md         what was published, how, and what is still a placeholder
```

## Run it locally

Open `index.html` in a browser. No server is required.

```bash
# from the repository root
start site\index.html          # Windows
xdg-open site/index.html       # Linux
open site/index.html           # macOS
```

## Regenerate the demo data from Python

Every JSON object in `demo-data.js` was produced by running the real
`docsmith` package over the files in `site/samples/`. To regenerate it after
changing a sample or the library, run this from the repository root (the
folder that contains `docsmith/`):

```bash
python site/tools/generate_demo_data.py
```

That script imports `docsmith` from the repository, calls
`extract_invoice_from_text()` and `parse_table()`, and writes
`site/demo-data.js`. It never hand-edits any output.

The interpreter used for this build:

```
C:\Users\oleen\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe
```

## Check that the browser demo still matches Python

`demo.js` re-implements the invoice and table rules in JavaScript so the static
page can show something. The Python library is authoritative. This script runs
the JavaScript against the recorded Python outputs and fails when they drift:

```bash
node site/tools/check_demo_parity.js
```

Result at the time of publishing: all three invoice samples and the table
sample match the Python output exactly, field for field.

## Validate the page

```bash
python site/tools/validate_site.py
```

It checks that `index.html` parses with `html.parser` and that every tag is
balanced, that every local asset exists, that every in-page anchor resolves to
an id, that the SVG assets are well-formed XML, and that `demo-data.js` parses
and carries the expected keys.

## Publish to GitHub Pages

The site is published on the `gh-pages` branch of `oleenwang/docsmith` with the
GitHub REST API only, because no `git` binary is available on this machine:

```bash
python site/tools/publish_pages.py
```

The script reads the `GITHUB_TOKEN` key from `D:/work/.env`, uploads one blob
per file, creates a tree, a commit and the `gh-pages` ref, then enables Pages
for that branch. Add `--dry-run` to list the files without sending anything.

To update the site after editing it, run the same command again; the script
moves the existing `gh-pages` branch to the new commit.

Live URL: <https://oleenwang.github.io/docsmith/>

## Things a human still has to do

* Replace the placeholder contact address `hello@example.com` in
  `index.html` (footer and the TODO marker next to it).
* Publish the live x402 wallet address and the final price list for the hosted
  API in the "Hosted API" section.
* Decide on a distribution name before publishing to PyPI: the name `docsmith`
  on PyPI belongs to an unrelated project (v1.1.1, a YAML-to-Word generator).
