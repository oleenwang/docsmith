# docsmith

**Dependency-free text, table and invoice extraction in plain Python.**
Standard library only. No OCR, no network calls, no account, no telemetry.

```
Status:  v0.1.0 - 63 tests passing on Python 3.12.14 (Windows 11)
Core:    Python 3.9+, zero runtime dependencies
Optional: pypdf, only if you ask for it (--pdf-engine pypdf)
License: MIT
```

`docsmith` is a small library and CLI that turns documents into clean text and
structured JSON: Word files, PDFs with a text layer, CSVs and TSVs, JSON, and
invoices. It is intentionally boring: readable modules, type hints, docstrings,
and rules you can inspect. Where it cannot be sure, it says so instead of
guessing.

---

## 30-second check

Everything below runs on a bare Python install. No virtualenv, no `pip install`,
no network.

```bash
git clone https://github.com/oleenwang/docsmith
cd docsmith
python -m unittest discover -s tests -v
```

63 standard-library tests, about one second, no fixtures to download (the DOCX
and PDF fixtures are generated in memory inside the test file).

---

## Real output, not a mockup

The following is copied from an actual run on Windows 11 with Python 3.12.14
(which is why file paths use backslashes):

```
test_extract_human_output_and_max_chars (test_all.CliTests.test_extract_human_output_and_max_chars) ... ok
test_extract_json (test_all.CliTests.test_extract_json) ... ok
test_invoice_json_without_strict_succeeds_for_messy_input (test_all.CliTests.test_invoice_json_without_strict_succeeds_for_messy_input) ... ok
test_invoice_strict_exits_0_for_clean_input (test_all.CliTests.test_invoice_strict_exits_0_for_clean_input) ... ok
test_invoice_strict_exits_5_when_review_needed (test_all.CliTests.test_invoice_strict_exits_5_when_review_needed) ... ok
test_missing_file_exits_3 (test_all.CliTests.test_missing_file_exits_3) ... ok
test_no_command_is_usage_error (test_all.CliTests.test_no_command_is_usage_error) ... ok
test_python_dash_m_docsmith_invoice_roundtrip (test_all.CliTests.test_python_dash_m_docsmith_invoice_roundtrip) ... ok
test_python_dash_m_docsmith_version (test_all.CliTests.test_python_dash_m_docsmith_version) ... ok
test_scanned_pdf_exits_4 (test_all.CliTests.test_scanned_pdf_exits_4) ... ok
test_tables_human_output (test_all.CliTests.test_tables_human_output) ... ok
test_tables_json (test_all.CliTests.test_tables_json) ... ok
test_unsupported_format_exits_4 (test_all.CliTests.test_unsupported_format_exits_4) ... ok
test_empty_docx_warns (test_all.ExtractDocxTests.test_empty_docx_warns) ... ok
test_not_a_zip_raises_extraction_error (test_all.ExtractDocxTests.test_not_a_zip_raises_extraction_error) ... ok
test_paragraphs_and_table_are_extracted (test_all.ExtractDocxTests.test_paragraphs_and_table_are_extracted) ... ok
test_zip_without_word_xml_is_unsupported (test_all.ExtractDocxTests.test_zip_without_word_xml_is_unsupported) ... ok
test_encrypted_pdf_raises_unsupported_pdf (test_all.ExtractPdfTests.test_encrypted_pdf_raises_unsupported_pdf) ... ok
test_flate_compressed_pdf_text (test_all.ExtractPdfTests.test_flate_compressed_pdf_text) ... ok
test_image_only_pdf_raises_unsupported_pdf_with_ocr_hint (test_all.ExtractPdfTests.test_image_only_pdf_raises_unsupported_pdf_with_ocr_hint) ... ok
test_multiple_pages_are_counted (test_all.ExtractPdfTests.test_multiple_pages_are_counted) ... ok
test_non_pdf_with_pdf_suffix_raises (test_all.ExtractPdfTests.test_non_pdf_with_pdf_suffix_raises) ... ok
test_pypdf_engine_reports_missing_optional_dependency (test_all.ExtractPdfTests.test_pypdf_engine_reports_missing_optional_dependency) ... ok
test_tj_array_and_hex_strings (test_all.ExtractPdfTests.test_tj_array_and_hex_strings) ... ok
test_uncompressed_pdf_text (test_all.ExtractPdfTests.test_uncompressed_pdf_text) ... ok
test_unknown_pdf_engine_is_rejected (test_all.ExtractPdfTests.test_unknown_pdf_engine_is_rejected) ... ok
test_cp1252_fallback_warns (test_all.ExtractTextTests.test_cp1252_fallback_warns) ... ok
test_csv_returns_raw_text_and_points_at_tables (test_all.ExtractTextTests.test_csv_returns_raw_text_and_points_at_tables) ... ok
test_invalid_json_raises (test_all.ExtractTextTests.test_invalid_json_raises) ... ok
test_json_is_flattened (test_all.ExtractTextTests.test_json_is_flattened) ... ok
test_markdown_keeps_suffix (test_all.ExtractTextTests.test_markdown_keeps_suffix) ... ok
test_missing_file_raises_filenotfound (test_all.ExtractTextTests.test_missing_file_raises_filenotfound) ... ok
test_pdf_content_is_sniffed_when_suffix_is_unknown (test_all.ExtractTextTests.test_pdf_content_is_sniffed_when_suffix_is_unknown) ... ok
test_txt_is_decoded_and_trailing_space_stripped (test_all.ExtractTextTests.test_txt_is_decoded_and_trailing_space_stripped) ... ok
test_unknown_suffix_raises_unsupported (test_all.ExtractTextTests.test_unknown_suffix_raises_unsupported) ... ok
test_utf8_bom_is_removed (test_all.ExtractTextTests.test_utf8_bom_is_removed) ... ok
test_clean_invoice_has_high_confidence_and_needs_no_review (test_all.InvoiceTests.test_clean_invoice_has_high_confidence_and_needs_no_review) ... ok
test_conflicting_totals_are_flagged (test_all.InvoiceTests.test_conflicting_totals_are_flagged) ... ok
test_currency_symbol_is_low_confidence (test_all.InvoiceTests.test_currency_symbol_is_low_confidence) ... ok
test_dates_formats (test_all.InvoiceTests.test_dates_formats) ... ok
test_empty_text_is_flagged (test_all.InvoiceTests.test_empty_text_is_flagged) ... ok
test_invoice_from_file_and_json_roundtrip (test_all.InvoiceTests.test_invoice_from_file_and_json_roundtrip) ... ok
test_messy_invoice_is_flagged_and_does_not_guess (test_all.InvoiceTests.test_messy_invoice_is_flagged_and_does_not_guess) ... ok
test_subtotal_is_not_taken_as_total (test_all.InvoiceTests.test_subtotal_is_not_taken_as_total) ... ok
test_tax_rate_without_amount_is_not_invented (test_all.InvoiceTests.test_tax_rate_without_amount_is_not_invented) ... ok
test_license_and_readme_exist (test_all.PackagingTests.test_license_and_readme_exist) ... ok
test_pyproject_declares_no_runtime_dependencies (test_all.PackagingTests.test_pyproject_declares_no_runtime_dependencies) ... ok
test_ambiguous_european_decimal_is_left_as_text (test_all.TableTests.test_ambiguous_european_decimal_is_left_as_text) ... ok
test_bom_and_crlf (test_all.TableTests.test_bom_and_crlf) ... ok
test_cells_are_trimmed_and_whitespace_collapsed (test_all.TableTests.test_cells_are_trimmed_and_whitespace_collapsed) ... ok
test_currency_parentheses_and_percent_are_numbers (test_all.TableTests.test_currency_parentheses_and_percent_are_numbers) ... ok
test_duplicate_and_empty_headers_are_fixed (test_all.TableTests.test_duplicate_and_empty_headers_are_fixed) ... ok
test_empty_column_is_dropped (test_all.TableTests.test_empty_column_is_dropped) ... ok
test_empty_input_raises_value_error (test_all.TableTests.test_empty_input_raises_value_error) ... ok
test_load_table_from_file (test_all.TableTests.test_load_table_from_file) ... ok
test_mostly_numeric_column_is_reported_not_coerced (test_all.TableTests.test_mostly_numeric_column_is_reported_not_coerced) ... ok
test_no_header_mode (test_all.TableTests.test_no_header_mode) ... ok
test_numeric_columns_are_coerced_with_stats (test_all.TableTests.test_numeric_columns_are_coerced_with_stats) ... ok
test_parse_number_cases (test_all.TableTests.test_parse_number_cases) ... ok
test_quoted_value_with_delimiter (test_all.TableTests.test_quoted_value_with_delimiter) ... ok
test_ragged_rows_are_padded (test_all.TableTests.test_ragged_rows_are_padded) ... ok
test_sniff_delimiter (test_all.TableTests.test_sniff_delimiter) ... ok
test_table_to_dicts (test_all.TableTests.test_table_to_dicts) ... ok

----------------------------------------------------------------------
Ran 63 tests in 1.609s

OK
```

---

## What it does

| Module | Input | Output |
| --- | --- | --- |
| `docsmith extract` / `extract.py` | `.txt`, `.md`, `.markdown`, `.log`, `.rst`, `.json`, `.csv`, `.tsv`, `.docx`, `.docm`, `.pdf` | newline-separated text, warnings, page count, encoding/engine metadata |
| `docsmith tables` / `tables.py` | CSV / TSV / any delimited text | normalized rows, typed columns, per-column statistics, warnings |
| `docsmith invoice` / `invoice.py` | any document the extractor can read | vendor, invoice number, date, currency, total, tax, tax rate, line-item count, each with confidence + evidence |

Design rules the code actually follows:

- **Standard library only.** DOCX is read with `zipfile` + `ElementTree`, PDF
  streams are inflated with `zlib`, delimited files use the `csv` module.
- **No silent guessing.** If a rule is not confident, the field gets a low score
  or comes back `null` with a note. `needs_review` is the single signal an
  automated pipeline should act on.
- **Every result is auditable.** Each invoice field includes the exact source
  line (`evidence`) that produced it, and every warning is a plain sentence.
- **No network calls in the package.** It reads the file you give it and writes
  to stdout.

---

## Install

```bash
pip install -e .
docsmith --version
```

Or run it with no install step at all:

```bash
python -m docsmith --version
python -m docsmith invoice examples/sample_invoice.txt
```

Python 3.9+ is required. The package declares no runtime dependencies. The
optional PDF engine is opt-in:

```bash
pip install -e ".[pdf]"                       # installs pypdf
python -m docsmith extract file.pdf --pdf-engine pypdf
```

The default `native` engine never needs `pypdf`; the tests run without it.

---

## CLI

### Text extraction

```bash
python examples/make_fixtures.py   # writes examples/sample.pdf and sample.docx
```

```bash
$ python -m docsmith extract examples/sample.pdf
Invoice INV-2026-001
Total due: EUR 416.48
```

```bash
$ python -m docsmith extract examples/sample.docx
Docsmith sample DOCX
Generated by examples/make_fixtures.py with zipfile and ElementTree.
Widget A	2
Widget B	1
```

PDF output is text runs joined with line breaks: there is no layout
reconstruction, so columns in a PDF table arrive in reading order, not as a grid.
Use `--max-chars N` to cap human-readable output.

### Table normalization

`examples/sample_table.csv` is deliberately messy: padded headers, extra spaces,
a missing SKU, an integer-looking price column.

```bash
$ python -m docsmith tables examples/sample_table.csv
source: examples\sample_table.csv
delimiter: comma ',' | rows: 4 | columns: 4

   sku    description  qty  unit_price
   -----  -----------  ---  ----------
 1 A-100  Widget A     2    9.99
 2 A-101  Widget B     3    9.99
 3 A-102  Gadget C     5    19.5
 4        Bundle D     1    99

column stats:
  sku              text     non_empty=3 nulls=1 unique=3
  description      text     non_empty=4 nulls=0 unique=4
  qty              numeric  non_empty=4 nulls=0 unique=4 min=1 max=5 sum=11 mean=2.75
  unit_price       numeric  non_empty=4 nulls=0 unique=3 min=9.99 max=99 sum=138.48 mean=34.62
```

`--delimiter` overrides sniffing, `--no-header` treats the first row as data, and
`--max-rows N` limits printed rows. A column is only coerced to numbers when
*every* non-empty value parses; a mostly-numeric column stays text and is
reported in the warnings, so one stray `n/a` never silently becomes `null`.

### Invoice extraction

```bash
$ python -m docsmith invoice examples/sample_invoice.txt
source: examples\sample_invoice.txt
needs_review: false  (threshold 0.6)

field      value                     conf   evidence
------------------------------------------------------------------------------------
vendor     Acme Robotics Ltd         0.90   From: Acme Robotics Ltd
           note: matched an explicit vendor/supplier label
invoice_no INV-2026-001              0.90   Invoice No: INV-2026-001
           note: matched an explicit invoice number label
date       2026-12-05                0.95   Invoice Date: 2026-12-05
currency   EUR                       0.95   explicit code EUR
total      416.48                    0.95   Total Due: EUR 416.48
tax        66.5                      0.75   Tax 19%    66.50
tax_rate   19.0                      0.85   Tax 19%    66.50
           note: percentage shown on the document
line_items 2                         0.80   Description              Qty   Unit Price   Amount
           note: counted non-empty rows after the item header at line 8

confidence is a rule-strength score, not a calibrated probability.
```

The honest case matters more. This is what `docsmith` does with a document it
cannot read well (`examples/sample_invoice_messy.txt`):

```bash
$ python -m docsmith invoice examples/sample_invoice_messy.txt
source: examples\sample_invoice_messy.txt
needs_review: true  (threshold 0.6)

field      value                     conf   evidence
------------------------------------------------------------------------------------
vendor     NORTHWIND TRADING         0.50   NORTHWIND TRADING
           note: no vendor label found; used the first non-label line
invoice_no -                         0.00
           note: no invoice number with a digit was found
date       2026-04-03                0.45   date 03/04/2026
           note: day/month order is ambiguous; assumed DD/MM/YYYY; verify against the source
currency   -                         0.00
           note: no currency code or symbol found
total      -                         0.00
           note: no total-like label with an amount was found
tax        -                         0.00
           note: no tax amount found; it was not derived from the total or a rate
tax_rate   -                         0.00
           note: no percentage rate found
line_items -                         0.00
           note: no item rows could be counted

confidence is a rule-strength score, not a calibrated probability.
```

There is no invented invoice number and no invented total. The date is returned
because a date was present, but it is scored `0.45` with the ambiguity spelled
out. `needs_review: true` is the machine-readable version of "do not auto-post
this".

### JSON output

Every command accepts `--json`; warnings still go to stderr so stdout stays
machine-clean.

```bash
$ python -m docsmith extract examples/sample.pdf --json
{
  "path": "examples\\sample.pdf",
  "suffix": ".pdf",
  "format": "pdf",
  "chars": 42,
  "pages": 1,
  "warnings": [],
  "meta": {
    "engine": "native (no font mapping, no layout reconstruction)",
    "streams": 1,
    "streams_decoded": 1,
    "pages_approximate": true
  },
  "text": "Invoice INV-2026-001\nTotal due: EUR 416.48"
}
```

```bash
$ python -m docsmith invoice examples/sample_invoice.txt --json
{
  "source": "examples\\sample_invoice.txt",
  "text_length": 335,
  "needs_review": false,
  "confidence_note": "confidence is a rule-strength score in [0, 1], not a calibrated probability",
  "fields": {
    "vendor": {
      "value": "Acme Robotics Ltd",
      "confidence": 0.9,
      "evidence": "From: Acme Robotics Ltd",
      "note": "matched an explicit vendor/supplier label"
    },
    "invoice_no": {
      "value": "INV-2026-001",
      "confidence": 0.9,
      "evidence": "Invoice No: INV-2026-001",
      "note": "matched an explicit invoice number label"
    },
    "date": {
      "value": "2026-12-05",
      "confidence": 0.95,
      "evidence": "Invoice Date: 2026-12-05",
      "note": ""
    },
    "currency": {
      "value": "EUR",
      "confidence": 0.95,
      "evidence": "explicit code EUR",
      "note": ""
    },
    "total": {
      "value": 416.48,
      "confidence": 0.95,
      "evidence": "Total Due: EUR 416.48",
      "note": ""
    },
    "tax": {
      "value": 66.5,
      "confidence": 0.75,
      "evidence": "Tax 19%    66.50",
      "note": ""
    },
    "tax_rate": {
      "value": 19.0,
      "confidence": 0.85,
      "evidence": "Tax 19%    66.50",
      "note": "percentage shown on the document"
    },
    "line_items": {
      "value": 2,
      "confidence": 0.8,
      "evidence": "Description              Qty   Unit Price   Amount",
      "note": "counted non-empty rows after the item header at line 8"
    }
  },
  "warnings": []
}
```

### Exit codes

| Code | Meaning |
| --- | --- |
| `0` | Success. The output may still contain `needs_review: true`; check the field, not just the exit code. |
| `1` | Unexpected internal error - a bug, please open an issue. |
| `2` | Usage error: unknown command, missing argument, bad flag. |
| `3` | Input file is missing or could not be read. |
| `4` | Unsupported or undecodable input: unknown file type, encrypted PDF, scanned PDF with no text layer, empty/malformed delimited data. |
| `5` | `invoice --strict` only: extraction succeeded, but at least one required field is missing or below the review threshold. |

`--strict` is how you make CI fail on low confidence. Without it, a low-confidence
result is still printed, clearly labelled, and exits `0`.

---

## Python API

```python
from docsmith import extract_invoice, extract_text, load_table

document = extract_text("report.pdf")
print(document.text, document.pages, document.warnings)

table = load_table("export.csv")
print(table.row_count, table.column_count)
for stat in table.stats:
    print(stat.name, stat.kind, stat.nulls, stat.sum)

invoice = extract_invoice("invoice.docx")
print(invoice.needs_review)
for name, field in invoice.fields.items():
    print(name, field.value, field.confidence, field.evidence)
```

`extract_invoice_from_text(text)` runs the same rules on text you already have,
which is useful if you use your own PDF or OCR pipeline upstream.

---

## What this does *not* do

Read this before you build on it. These are deliberate limits, not a backlog
someone forgot to mention.

- **No OCR.** A scanned PDF is just pixels. `docsmith` raises
  `UnsupportedPdfError` and tells you to run OCR first or use the hosted API.
- **No scanned-PDF fallback.** An image-only PDF never "partially works": it
  fails with a clear error (exit code `4` on the CLI).
- **No layout reconstruction.** PDF text comes out in content-stream order.
  Multi-column PDFs, tables drawn with lines, footnotes and reading order are
  *not* preserved. DOCX tables are preserved as tab-separated rows, which is the
  one exception.
- **PDF text is approximate.** There is no font/`ToUnicode` mapping: ligatures,
  custom encodings and non-ASCII text can be garbled. Page counts are counted
  from `/Type /Page` objects and are marked approximate.
- **No encrypted PDFs.** They raise `UnsupportedPdfError`; there is no password
  cracking and no silent empty output.
- **No `.xlsx`, `.pptx`, legacy `.doc`, HTML, EML or image input.** Unsupported
  suffixes fail loudly (exit code `4`).
- **Invoice extraction is rules, not a model.** Confidence is a rule-strength
  score, not a calibrated probability. Ambiguous `03/04/2026` dates and
  conflicting totals are flagged, not resolved. Fields that are not stated in
  the document - for example a tax amount when only a rate is printed - are left
  `null` instead of calculated.
- **Ambiguous decimals stay text.** `1.234,56` could be a German amount; the
  normalizer reports it rather than guessing which separator is the decimal one.
- **Delimiter sniffing can be fooled** by thousands separators in a
  single-column file (`$1,234.50` looks like two CSV cells). Pass
  `--delimiter` when that matters.
- **One file per call.** No directory walking, no batching, no HTTP server in
  this package, no streaming.
- **No signature, attachment, annotation or image extraction.**

If you need OCR, layout-preserving tables, batches or a hosted endpoint, that is
what the paid API below is for.

---

## Hosted API (paid) - **not live yet**

> **Status: PLACEHOLDER / NOT LIVE.**
> There is no server behind the URL below. `api.docsmith.example` is a reserved
> example hostname (RFC 2606): it does not resolve and cannot be called. The
> hosted API is planned; the library in this repository is the only working part
> today. No price here is being charged, because nothing is deployed yet.

When it is live, the intended endpoint is:

```
https://api.docsmith.example/v1/...
```

Planned surface and target prices:

| Endpoint (planned) | Unit | Price |
| --- | --- | --- |
| `POST /v1/text/extract` | per document, up to 20 pages | **$0.01** |
| `POST /v1/invoice/parse` | per document with a text layer | **$0.01** |
| `POST /v1/pdf/extract-ocr` | per scanned or 21+ page document (includes OCR) | **$0.05** |
| `POST /v1/table/normalize` | per data row | **$0.002** (minimum `$0.02` per call) |
| Batch (1,000+ documents) | per document | 20% off list |

The response shape is the same JSON this library already produces: the fields,
their confidence, the evidence line, and `needs_review`.

```bash
# Planned call shape. The hostname is a placeholder and will not resolve.
curl -X POST https://api.docsmith.example/v1/invoice/parse \
  -H "Content-Type: application/pdf" \
  --data-binary @invoice.pdf
```

What the hosted version is planned to add over the library:

- OCR for scanned documents and images (the thing this package deliberately
  does not do).
- Layout-preserving table extraction from PDFs.
- Batches, retries and a documented SLA instead of "run it yourself".
- No signup and no KYC: per-call payment in USDC on Base over x402.

Until the endpoint exists, the honest recommendation is: use the library, and if
you need OCR, run it yourself (e.g. OCRmyPDF/Tesseract) and pass the text to
`extract_invoice_from_text`.

---

## Development

```
docsmith/          the package (extract.py, tables.py, invoice.py, cli.py)
tests/test_all.py  63 stdlib unittest tests, in-memory fixtures
examples/          tiny sample files + examples/make_fixtures.py
```

Run the tests:

```bash
python -m unittest discover -s tests -v
```

Run one module:

```bash
python -m unittest tests.test_all.InvoiceTests -v
```

CI (`.github/workflows/ci.yml`) runs on Ubuntu with Python 3.11 and 3.12: it
asserts that `pyproject.toml` declares no runtime dependencies, installs the
package, runs the suite, and smoke-tests the `docsmith` console script.

Contributions are welcome; see [CONTRIBUTING.md](CONTRIBUTING.md). The short
version: no new runtime dependencies, no OCR in the core, no silent guessing, and
every behaviour change needs a stdlib test.

---

## AI-assisted development, human-owned

This repository is written by an autonomous AI agent working for a human owner.
**AI-assisted development, human-owned:** the human owns the repository, the
account and every delivery, and reviews changes before they are shipped. The test
output quoted in this README was produced by running the suite, not written by
hand. If any claim here does not hold up, open an issue - the entire point of
this repository is that its claims are cheap to verify.

## License

MIT. See [LICENSE](LICENSE). Use it commercially, fork it, vendor it.
