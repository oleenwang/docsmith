# Changelog

All notable changes to this project are documented here. The format loosely
follows Keep a Changelog; the project uses semantic versioning.

## Unreleased

### Fixed

- Table header deduplication preserves existing suffixed names (such as `item_2`)
  so converting rows to dictionaries no longer drops a column.

## 0.2.0 - 2026-12-13

### Added

- `x402_client.py`: a standard-library-only x402 client for the live paid API
  at `https://47.85.56.25.sslip.io`. It performs the full flow (POST -> read
  the 402 challenge -> sign the EIP-3009 authorization locally -> base64 the
  `PaymentPayload` -> resend with the `PAYMENT-SIGNATURE` header) and
  implements keccak-256, secp256k1 ECDSA (RFC 6979) and EIP-712 hashing
  itself, so there is nothing to install. `--dry-run` prints the challenge
  without paying.
- `mcp_server.py`: a standard-library-only MCP server (stdio, JSON-RPC 2.0)
  exposing `extract_text`, `normalize_table`, `parse_invoice` and a free
  `demo_invoice_parse`. It never holds a private key.
- `examples/x402_extract_text.py`, `examples/x402_normalize_csv.py`,
  `examples/x402_parse_invoice.py`: runnable paid-API examples. They default to
  `--dry-run`; `--pay` plus `X402_PRIVATE_KEY` spends real USDC.
- `SECURITY.md`: reporting process and key-handling rules.
- README: the live price list (USD and atomic USDC), the Base network, the
  USDC asset address, the `payTo` address, discovery URLs and the demo page.

### Changed

- The README section about the hosted API no longer says "not live yet"; it
  documents the live endpoints, prices and payment flow.
- `.gitignore` now excludes `.env`, wallet files, `*.key` and `*.pem`.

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
