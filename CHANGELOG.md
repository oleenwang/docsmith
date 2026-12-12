# Changelog

All notable changes to this project are documented here. The format loosely
follows Keep a Changelog; the project uses semantic versioning.

## 0.1.0 - 2026-12-12

First public release. Everything below was built and tested against Python 3.12;
the package also targets 3.9+ and the CI matrix covers 3.11 and 3.12.

### Added

- `docsmith extract <file>` for `.txt`, `.md`, `.markdown`, `.log`, `.rst`,
  `.json`, `.csv`, `.tsv`, `.docx`, `.docm`, `.pdf`.
- DOCX text extraction with `zipfile` + `ElementTree`, including table rows.
- Best-effort native PDF extraction: `FlateDecode` streams via `zlib`, literal
  and hex strings shown by `Tj`/`TJ`/`'`/`"`, page counting.
- Explicit `UnsupportedPdfError` for encrypted PDFs and PDFs without a text
  layer, with the no-OCR limitation in the message.
- Optional `pypdf` PDF reader behind `--pdf-engine pypdf` / `docsmith[pdf]`.
- `docsmith tables <file>`: delimiter sniffing, cell trimming, whitespace
  collapsing, header deduplication, ragged-row padding, empty-column removal,
  numeric coercion and per-column statistics.
- `docsmith invoice <file>`: rule-based vendor, invoice number, date, currency,
  total, tax, tax rate and line-item extraction, each with a confidence score
  and the evidence used. `needs_review` and `--strict` make low confidence
  explicit instead of guessing.
- `--json` output for all three commands and documented exit codes.
- Python API: `extract_text`, `load_table`/`parse_table`, `extract_invoice`.
- 63 stdlib `unittest` tests, a GitHub Actions matrix (3.11/3.12), MIT license.

### Known limitations

- No OCR, no scanned-PDF support, no layout reconstruction.
- No encrypted PDFs; no `.xlsx`, `.pptx`, old `.doc`, or HTML input.
- Invoice confidence is a rule-strength score, not a calibrated probability.
- Ambiguous European decimals (`1.234,56`) are left as text on purpose.
