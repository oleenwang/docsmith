"""Tests for docsmith. Standard library only: run with ``python -m unittest -v``.

The fixtures are built in memory on purpose: a hand-written DOCX (a real ZIP with
``word/document.xml``) and a hand-written PDF with a Flate-compressed content
stream. That means the tests run anywhere Python runs, with no binary files in
the repository and no network access.
"""

from __future__ import annotations

import io
import importlib.util
import json
import os
import subprocess
import sys
import unittest
import uuid
import zipfile
import zlib
from contextlib import contextmanager, redirect_stderr, redirect_stdout
from pathlib import Path
from xml.sax.saxutils import escape

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

SCRATCH_ROOT = REPO_ROOT / "tests" / "_scratch"


@contextmanager
def scratch_dir():
    """A small temporary directory inside the repository.

    ``tempfile.TemporaryDirectory`` is avoided because its 0o700 directory mode
    can be rejected by restricted Windows sandboxes, and this test suite has to
    run on the machine that ships the repository. The directory is removed again
    in the ``finally`` block; ``tests/_scratch/`` is git-ignored.
    """
    SCRATCH_ROOT.mkdir(parents=True, exist_ok=True)
    directory = SCRATCH_ROOT / uuid.uuid4().hex
    directory.mkdir()
    try:
        yield directory
    finally:
        for child in directory.iterdir():
            child.unlink()
        try:
            directory.rmdir()
            SCRATCH_ROOT.rmdir()
        except OSError:
            pass


import docsmith  # noqa: E402
from docsmith.cli import main as cli_main  # noqa: E402
from docsmith.extract import (  # noqa: E402
    ExtractionError,
    UnsupportedFormatError,
    UnsupportedPdfError,
    extract_bytes,
    extract_text,
)
from docsmith.invoice import REVIEW_THRESHOLD, extract_invoice, extract_invoice_from_text  # noqa: E402
from docsmith.tables import (  # noqa: E402
    load_table,
    parse_number,
    parse_table,
    sniff_delimiter,
)

WORD_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
CORE_NS = (
    'xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
    'xmlns:dc="http://purl.org/dc/elements/1.1/"'
)


# --------------------------------------------------------------------------- #
# Fixture builders
# --------------------------------------------------------------------------- #


def build_docx(paragraphs, table_rows=None, title="Test document") -> bytes:
    """Build a minimal but structurally valid DOCX in memory."""

    def paragraph(text: str) -> str:
        return f'<w:p><w:r><w:t xml:space="preserve">{escape(str(text))}</w:t></w:r></w:p>'

    parts = [paragraph(text) for text in paragraphs]
    if table_rows:
        rows = []
        for row in table_rows:
            cells = "".join(
                f"<w:tc>{paragraph(cell)}</w:tc>" for cell in row
            )
            rows.append(f"<w:tr>{cells}</w:tr>")
        parts.append("<w:tbl>" + "".join(rows) + "</w:tbl>")

    document = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:document xmlns:w="{WORD_NS}"><w:body>{"".join(parts)}</w:body></w:document>'
    )
    core = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f"<cp:coreProperties {CORE_NS}>"
        f"<dc:title>{escape(title)}</dc:title><dc:creator>docsmith tests</dc:creator>"
        "</cp:coreProperties>"
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>')
        archive.writestr("word/document.xml", document)
        archive.writestr("docProps/core.xml", core)
    return buffer.getvalue()


def build_pdf(page_contents, compress: bool = False, encrypt: bool = False) -> bytes:
    """Build a minimal PDF with one content stream per entry of ``page_contents``.

    Args:
        page_contents: Raw PDF content-stream bytes, one per page.
        compress: Wrap each stream in ``FlateDecode`` when True.
        encrypt: Add an ``/Encrypt`` dictionary reference to the trailer.
    """
    if isinstance(page_contents, (bytes, str)):
        page_contents = [page_contents]
    pages = [content.encode("latin-1") if isinstance(content, str) else content for content in page_contents]

    object_bodies = []
    objects = {}

    page_ids = [4 + index * 2 for index in range(len(pages))]
    objects[1] = b"<< /Type /Catalog /Pages 2 0 R >>"
    kids = " ".join(f"{page_id} 0 R" for page_id in page_ids)
    objects[2] = f"<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>".encode("latin-1")
    objects[3] = b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"

    for index, content in enumerate(pages):
        page_id = 4 + index * 2
        content_id = page_id + 1
        payload = zlib.compress(content) if compress else content
        filter_entry = b" /Filter /FlateDecode" if compress else b""
        objects[page_id] = (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 3 0 R >> >> /Contents {content_id} 0 R >>"
        ).encode("latin-1")
        objects[content_id] = (
            b"<< /Length " + str(len(payload)).encode("ascii") + filter_entry + b" >>\nstream\n"
            + payload
            + b"\nendstream"
        )

    output = bytearray(b"%PDF-1.4\n")
    offsets = {}
    for object_id in sorted(objects):
        offsets[object_id] = len(output)
        output += f"{object_id} 0 obj\n".encode("ascii") + objects[object_id] + b"\nendobj\n"

    xref_position = len(output)
    size = max(objects) + 1
    output += f"xref\n0 {size}\n".encode("ascii")
    output += b"0000000000 65535 f \n"
    for object_id in range(1, size):
        offset = offsets.get(object_id, 0)
        output += f"{offset:010d} 00000 n \n".encode("ascii")
    encrypt_entry = b" /Encrypt 99 0 R" if encrypt else b""
    output += (
        f"trailer\n<< /Size {size} /Root 1 0 R".encode("ascii")
        + encrypt_entry
        + b" >>\nstartxref\n"
        + str(xref_position).encode("ascii")
        + b"\n%%EOF\n"
    )
    return bytes(output)


def clean_invoice_text() -> str:
    return "\n".join(
        [
            "From: Acme Robotics Ltd",
            "42 Example Street, Berlin",
            "",
            "Invoice No: INV-2026-001",
            "Invoice Date: 2026-12-05",
            "Currency: EUR",
            "",
            "Description              Qty   Unit Price   Amount",
            "Widget A                   2        49.99    99.98",
            "Widget B                   1       250.00   250.00",
            "",
            "Subtotal   349.98",
            "Tax 19%    66.50",
            "Total Due: EUR 416.48",
        ]
    )


def messy_invoice_text() -> str:
    """An invoice-like document where honest extraction must refuse to guess."""
    return "\n".join(
        [
            "NORTHWIND TRADING",
            "receipt for services",
            "date 03/04/2026",
            "amount paid 1,200.00",
            "thanks!",
        ]
    )


# --------------------------------------------------------------------------- #
# extract: plain text, JSON, delimited
# --------------------------------------------------------------------------- #


class ExtractTextTests(unittest.TestCase):
    def test_txt_is_decoded_and_trailing_space_stripped(self):
        result = extract_bytes(b"First line  \r\nSecond line\r\n", ".txt")
        self.assertEqual(result.text, "First line\nSecond line")
        self.assertEqual(result.format, "txt")
        self.assertEqual(result.meta["encoding"], "utf-8")

    def test_utf8_bom_is_removed(self):
        result = extract_bytes("\ufeffHello".encode("utf-8"), ".md")
        self.assertEqual(result.text, "Hello")
        self.assertEqual(result.suffix, ".md")

    def test_cp1252_fallback_warns(self):
        result = extract_bytes("Caf\xe9 \xa3 5".encode("cp1252"), ".txt")
        self.assertIn("Caf\xe9", result.text)
        self.assertEqual(result.meta["encoding"], "cp1252")
        self.assertTrue(any("cp1252" in warning for warning in result.warnings))

    def test_markdown_keeps_suffix(self):
        result = extract_bytes(b"# Title\n\nbody", ".markdown")
        self.assertEqual(result.suffix, ".markdown")
        self.assertEqual(result.format, "markdown")

    def test_json_is_flattened(self):
        payload = json.dumps({"invoice": {"no": "A-1", "lines": [{"qty": 2}]}, "paid": True})
        result = extract_bytes(payload.encode("utf-8"), ".json")
        self.assertIn("invoice.no = A-1", result.text)
        self.assertIn("invoice.lines[0].qty = 2", result.text)
        self.assertIn("paid = true", result.text)

    def test_invalid_json_raises(self):
        with self.assertRaises(ExtractionError):
            extract_bytes(b"{not json}", ".json")

    def test_csv_returns_raw_text_and_points_at_tables(self):
        result = extract_bytes(b"a,b\n1,2\n", ".csv")
        self.assertEqual(result.text, "a,b\n1,2")
        self.assertTrue(any("docsmith tables" in warning for warning in result.warnings))

    def test_unknown_suffix_raises_unsupported(self):
        with self.assertRaises(UnsupportedFormatError) as raised:
            extract_bytes(b"whatever", ".xlsx")
        self.assertIn("Unsupported file type", str(raised.exception))

    def test_pdf_content_is_sniffed_when_suffix_is_unknown(self):
        result = extract_bytes(build_pdf(b"BT (Sniffed) Tj ET"), ".bin")
        self.assertEqual(result.format, "pdf")
        self.assertEqual(result.text, "Sniffed")
        self.assertTrue(any("sniffed" in warning for warning in result.warnings))

    def test_missing_file_raises_filenotfound(self):
        with self.assertRaises(FileNotFoundError):
            extract_text(REPO_ROOT / "does-not-exist.txt")


# --------------------------------------------------------------------------- #
# extract: DOCX
# --------------------------------------------------------------------------- #


class ExtractDocxTests(unittest.TestCase):
    def test_paragraphs_and_table_are_extracted(self):
        result = extract_bytes(
            build_docx(["Docsmith demo", "Second paragraph"], [["Widget", "2"], ["Gadget", "3"]]),
            ".docx",
        )
        self.assertEqual(
            result.text,
            "Docsmith demo\nSecond paragraph\nWidget\t2\nGadget\t3",
        )
        self.assertEqual(result.meta["tables"], 1)
        self.assertEqual(result.meta["title"], "Test document")
        self.assertIsNone(result.pages)

    def test_zip_without_word_xml_is_unsupported(self):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("hello.txt", "not a docx")
        with self.assertRaises(UnsupportedFormatError):
            extract_bytes(buffer.getvalue(), ".docx")

    def test_not_a_zip_raises_extraction_error(self):
        with self.assertRaises(ExtractionError):
            extract_bytes(b"this is not a zip", ".docx")

    def test_empty_docx_warns(self):
        result = extract_bytes(build_docx([""]), ".docx")
        self.assertEqual(result.text, "")
        self.assertTrue(result.warnings)


# --------------------------------------------------------------------------- #
# extract: PDF
# --------------------------------------------------------------------------- #


class ExtractPdfTests(unittest.TestCase):
    CONTENT = b"BT /F1 12 Tf 72 720 Td (Hello from a PDF) Tj 0 -14 Td (Second line) Tj ET"

    def test_uncompressed_pdf_text(self):
        result = extract_bytes(build_pdf(self.CONTENT), ".pdf")
        self.assertEqual(result.text, "Hello from a PDF\nSecond line")
        self.assertEqual(result.pages, 1)

    def test_flate_compressed_pdf_text(self):
        result = extract_bytes(build_pdf(self.CONTENT, compress=True), ".pdf")
        self.assertEqual(result.text, "Hello from a PDF\nSecond line")

    def test_multiple_pages_are_counted(self):
        result = extract_bytes(
            build_pdf([b"BT (Page one) Tj ET", b"BT (Page two) Tj ET"]),
            ".pdf",
        )
        self.assertEqual(result.pages, 2)
        self.assertIn("Page one", result.text)
        self.assertIn("Page two", result.text)

    def test_image_only_pdf_raises_unsupported_pdf_with_ocr_hint(self):
        with self.assertRaises(UnsupportedPdfError) as raised:
            extract_bytes(build_pdf(b"q 100 0 0 100 72 72 cm /Im1 Do Q"), ".pdf")
        message = str(raised.exception)
        self.assertIn("no OCR", message)
        self.assertIn("hosted API", message)

    def test_encrypted_pdf_raises_unsupported_pdf(self):
        with self.assertRaises(UnsupportedPdfError) as raised:
            extract_bytes(build_pdf(self.CONTENT, encrypt=True), ".pdf")
        self.assertIn("encrypted", str(raised.exception))

    def test_tj_array_and_hex_strings(self):
        content = b"BT [(A) -20 (B)] TJ <4364> Tj ET"
        result = extract_bytes(build_pdf(content), ".pdf")
        self.assertIn("AB", result.text)
        self.assertIn("Cd", result.text)

    def test_non_pdf_with_pdf_suffix_raises(self):
        with self.assertRaises(UnsupportedFormatError):
            extract_bytes(b"hello", ".pdf")

    def test_pypdf_engine_reports_missing_optional_dependency(self):
        if importlib.util.find_spec("pypdf") is not None:
            self.skipTest("pypdf is installed, so the missing-dependency path is unreachable")
        with self.assertRaises(ExtractionError) as raised:
            extract_bytes(build_pdf(self.CONTENT), ".pdf", pdf_engine="pypdf")
        self.assertIn("docsmith[pdf]", str(raised.exception))

    def test_unknown_pdf_engine_is_rejected(self):
        with self.assertRaises(UnsupportedFormatError) as raised:
            extract_bytes(build_pdf(self.CONTENT), ".pdf", pdf_engine="magic")
        self.assertIn("pdf_engine", str(raised.exception))


# --------------------------------------------------------------------------- #
# tables
# --------------------------------------------------------------------------- #


class TableTests(unittest.TestCase):
    def test_sniff_delimiter(self):
        self.assertEqual(sniff_delimiter("a,b\n1,2\n3,4"), ",")
        self.assertEqual(sniff_delimiter("a\tb\n1\t2\n3\t4"), "\t")
        self.assertEqual(sniff_delimiter("a;b\n1;2\n3;4"), ";")
        self.assertEqual(sniff_delimiter("a|b\n1|2"), "|")
        self.assertEqual(sniff_delimiter("single column\nvalue\n"), ",")

    def test_quoted_value_with_delimiter(self):
        table = parse_table('name,note\nAcme,"hello, world"\n')
        self.assertEqual(table.rows, [["Acme", "hello, world"]])

    def test_cells_are_trimmed_and_whitespace_collapsed(self):
        table = parse_table("name ,  city\n  Widget   A  , New   York \n")
        self.assertEqual(table.header, ["name", "city"])
        self.assertEqual(table.rows, [["Widget A", "New York"]])

    def test_duplicate_and_empty_headers_are_fixed(self):
        table = parse_table("name,name,,Name\n1,2,3,4\n")
        self.assertEqual(table.header, ["name", "name_2", "column_3", "Name_3"])

    def test_duplicate_header_does_not_shadow_an_existing_suffix(self):
        for header, expected in [
            ("item,item,item_2", ["item", "item_3", "item_2"]),
            ("Item_2,item,Item", ["Item_2", "item", "Item_3"]),
        ]:
            with self.subTest(header=header):
                table = parse_table(header + "\nleft,middle,right\n")
                self.assertEqual(table.header, expected)
                self.assertEqual(table.to_dicts(), [dict(zip(expected, ["left", "middle", "right"]))])

    def test_numeric_columns_are_coerced_with_stats(self):
        table = parse_table("qty,price\n2,9.99\n3,12.50\n")
        self.assertEqual(table.rows, [[2, 9.99], [3, 12.5]])
        self.assertEqual(table.stats[0].kind, "numeric")
        self.assertEqual(table.stats[0].sum, 5)
        self.assertEqual(table.stats[1].min, 9.99)
        self.assertAlmostEqual(table.stats[1].mean, 11.245)

    def test_currency_parentheses_and_percent_are_numbers(self):
        # Tab-delimited on purpose: a comma inside 1,234.50 would confuse sniffing.
        table = parse_table("amount\n$1,234.50\n(200.00)\n12%\n", delimiter="\t")
        self.assertEqual(table.rows, [[1234.5], [-200.0], [12.0]])

    def test_ambiguous_european_decimal_is_left_as_text(self):
        table = parse_table("value\n1.234,56\n1.234,57\n", delimiter="\t")
        self.assertEqual(table.stats[0].kind, "text")
        self.assertEqual(table.stats[0].unparsed, 2)
        self.assertEqual(table.rows, [["1.234,56"], ["1.234,57"]])

    def test_mostly_numeric_column_is_reported_not_coerced(self):
        table = parse_table("value\n1\n2\nn/a\n")
        self.assertEqual(table.stats[0].kind, "mixed")
        self.assertEqual(table.rows, [["1"], ["2"], ["n/a"]])
        self.assertTrue(any("numeric" in warning for warning in table.warnings))

    def test_ragged_rows_are_padded(self):
        table = parse_table("a,b,c\n1,2\n3,4,5,6\n")
        self.assertEqual(table.rows, [[1, 2, None], [3, 4, 5]])
        self.assertTrue(any("header width" in warning for warning in table.warnings))

    def test_empty_column_is_dropped(self):
        table = parse_table("a,,c\n1,,3\n")
        self.assertEqual(table.header, ["a", "c"])
        self.assertTrue(any("completely empty" in warning for warning in table.warnings))

    def test_no_header_mode(self):
        table = parse_table("1,2\n3,4\n", has_header=False)
        self.assertEqual(table.header, ["column_1", "column_2"])
        self.assertEqual(table.rows, [[1, 2], [3, 4]])

    def test_bom_and_crlf(self):
        table = parse_table("\ufeffname,age\r\nAda,36\r\n")
        self.assertEqual(table.header, ["name", "age"])
        self.assertEqual(table.rows, [["Ada", 36]])

    def test_empty_input_raises_value_error(self):
        with self.assertRaises(ValueError):
            parse_table("   \n\n")

    def test_table_to_dicts(self):
        table = parse_table("name,qty\nWidget,2\n")
        self.assertEqual(table.to_dicts(), [{"name": "Widget", "qty": 2}])

    def test_parse_number_cases(self):
        self.assertEqual(parse_number("$1,234.50"), 1234.5)
        self.assertEqual(parse_number("(12.00)"), -12.0)
        self.assertEqual(parse_number("7%"), 7.0)
        self.assertIsNone(parse_number("1.234,56"))
        self.assertIsNone(parse_number("n/a"))
        self.assertIsNone(parse_number(""))

    def test_load_table_from_file(self):
        with scratch_dir() as directory:
            path = Path(directory) / "export.tsv"
            path.write_text("name\tqty\nWidget\t2\n", encoding="utf-8")
            table = load_table(path)
            self.assertEqual(table.delimiter, "\t")
            self.assertEqual(table.source, str(path))
            self.assertEqual(table.rows, [["Widget", 2]])


# --------------------------------------------------------------------------- #
# invoice
# --------------------------------------------------------------------------- #


class InvoiceTests(unittest.TestCase):
    def test_clean_invoice_has_high_confidence_and_needs_no_review(self):
        invoice = extract_invoice_from_text(clean_invoice_text())
        values = {name: item.value for name, item in invoice.fields.items()}
        self.assertEqual(values["vendor"], "Acme Robotics Ltd")
        self.assertEqual(values["invoice_no"], "INV-2026-001")
        self.assertEqual(values["date"], "2026-12-05")
        self.assertEqual(values["currency"], "EUR")
        self.assertEqual(values["total"], 416.48)
        self.assertEqual(values["tax"], 66.5)
        self.assertEqual(values["tax_rate"], 19)
        self.assertEqual(values["line_items"], 2)
        self.assertFalse(invoice.needs_review)
        for name in ("vendor", "invoice_no", "date", "currency", "total", "tax"):
            self.assertGreaterEqual(invoice.fields[name].confidence, REVIEW_THRESHOLD)
            self.assertTrue(invoice.fields[name].evidence)

    def test_messy_invoice_is_flagged_and_does_not_guess(self):
        invoice = extract_invoice_from_text(messy_invoice_text())
        total = invoice.fields["total"]
        invoice_no = invoice.fields["invoice_no"]
        self.assertIsNone(total.value)
        self.assertEqual(total.confidence, 0.0)
        self.assertIsNone(invoice_no.value)
        self.assertTrue(invoice.needs_review)
        date = invoice.fields["date"]
        self.assertEqual(date.value, "2026-04-03")
        self.assertLess(date.confidence, REVIEW_THRESHOLD)
        self.assertIn("ambiguous", date.note)
        self.assertLess(invoice.fields["vendor"].confidence, REVIEW_THRESHOLD)

    def test_subtotal_is_not_taken_as_total(self):
        text = "\n".join(
            [
                "From: Example GmbH",
                "Invoice No: 9001",
                "Date: 2026-03-01",
                "Subtotal: 100.00",
                "VAT 20%: 20.00",
                "Total: 120.00",
            ]
        )
        invoice = extract_invoice_from_text(text)
        self.assertEqual(invoice.fields["total"].value, 120.0)
        self.assertEqual(invoice.fields["tax"].value, 20.0)
        self.assertEqual(invoice.fields["tax_rate"].value, 20)

    def test_conflicting_totals_are_flagged(self):
        text = "\n".join(
            [
                "From: Example GmbH",
                "Invoice No: 9002",
                "Date: 2026-03-02",
                "Total: 1,000.00",
                "Total: 900.00",
            ]
        )
        invoice = extract_invoice_from_text(text)
        self.assertEqual(invoice.fields["total"].value, 1000.0)
        self.assertLess(invoice.fields["total"].confidence, REVIEW_THRESHOLD)
        self.assertTrue(any("conflicting" in warning.lower() for warning in invoice.warnings))

    def test_tax_rate_without_amount_is_not_invented(self):
        text = "\n".join(
            [
                "From: Example GmbH",
                "Invoice No: 9003",
                "Date: 2026-03-03",
                "VAT 20%",
                "Total: 120.00",
            ]
        )
        invoice = extract_invoice_from_text(text)
        self.assertIsNone(invoice.fields["tax"].value)
        self.assertEqual(invoice.fields["tax_rate"].value, 20)
        self.assertTrue(any("tax amount" in warning for warning in invoice.warnings))

    def test_tax_registration_identifiers_are_not_tax_amounts(self):
        # Regression: "VAT ID: DEMO000042" used to make tax.value == 42.0
        # while the real tax line ("Tax (10%) EUR 10.60") was ignored.
        identifiers = (
            "VAT ID: DEMO000042",
            "VAT No: DEMO000042",
            "VAT Number: DEMO000042",
            "VAT registration number: DEMO000042",
            "GSTIN: DEMO000042",
            "Tax ID: DEMO000042",
            "Tax number: DEMO000042",
            "Tax reg. no: DEMO000042",
        )
        for identifier in identifiers:
            with self.subTest(identifier=identifier):
                text = "\n".join(
                    [
                        "Vendor: Example Supplies",
                        "Invoice No: INV-1234",
                        "Invoice Date: 2026-11-12",
                        identifier,
                        "Subtotal EUR 106.00",
                        "Tax (10%) EUR 10.60",
                        "TOTAL EUR 116.60",
                    ]
                )
                invoice = extract_invoice_from_text(text)
                self.assertEqual(invoice.fields["tax"].value, 10.6)
                self.assertEqual(invoice.fields["tax_rate"].value, 10)
                self.assertNotIn("DEMO000042", invoice.fields["tax"].evidence)

    def test_split_label_and_amount_lines_are_joined(self):
        # Regression from a native-PDF-text case reported on issue #2: a
        # right-aligned amount column can land on the line after its label.
        # NBSP normalisation alone is not enough; the label and its amount
        # have to be read as one row.
        for with_identifier in (True, False):
            lines = [
                "Vendor: Example Supplies",
                "Invoice No: INV-1234",
                "Invoice Date: 2026-11-12",
            ]
            if with_identifier:
                lines.append("VAT ID: DEMO000042")
            lines += [
                "Subtotal",
                "EUR 106.00",
                "Tax (10%)",
                "EUR\u00a010.60",
                "TOTAL",
                "EUR 116.60",
            ]
            with self.subTest(with_identifier=with_identifier):
                invoice = extract_invoice_from_text("\n".join(lines))
                self.assertEqual(invoice.fields["tax"].value, 10.6)
                self.assertEqual(invoice.fields["tax_rate"].value, 10)
                self.assertEqual(invoice.fields["total"].value, 116.6)
                self.assertIn("10.60", invoice.fields["tax"].evidence)
                self.assertNotIn("116.60", invoice.fields["tax"].evidence)

    def test_split_label_without_amount_does_not_take_the_following_total(self):
        # Negative lookahead case: the tax amount line is removed, only the
        # rate remains, and the next non-empty line is TOTAL + its amount.
        text = "\n".join(
            [
                "Vendor: Example Supplies",
                "Invoice No: INV-1234",
                "Invoice Date: 2026-11-12",
                "VAT ID: DEMO000042",
                "Subtotal",
                "EUR 106.00",
                "Tax (10%)",
                "TOTAL",
                "EUR 116.60",
            ]
        )
        invoice = extract_invoice_from_text(text)
        self.assertIsNone(invoice.fields["tax"].value)
        self.assertEqual(invoice.fields["tax_rate"].value, 10)
        self.assertEqual(invoice.fields["total"].value, 116.6)

    def test_split_header_invoice_and_from_lines(self):
        # PDFops' table on issue #2: native-PDF text has `INVOICE` on its own
        # line and `FROM` on its own line. Header labels were not joined, so
        # invoice_no stayed null and the FROM line got only heuristic vendor
        # confidence. Join `INVOICE` to the following identifier and `FROM` to
        # the following name with a colon (so the vendor match is confident).
        text = "\n".join(
            [
                "INVOICE",
                "HS-2026-0417",
                "Invoice Date: 2026-11-12",
                "FROM",
                "Harbour Supplies Ltd",
                "Subtotal",
                "EUR 106.00",
                "Tax (10%)",
                "EUR 10.60",
                "TOTAL",
                "EUR 116.60",
            ]
        )
        invoice = extract_invoice_from_text(text)
        f = invoice.fields
        self.assertEqual(f["invoice_no"].value, "HS-2026-0417")
        self.assertGreaterEqual(f["invoice_no"].confidence, 0.9)
        self.assertEqual(f["vendor"].value, "Harbour Supplies Ltd")
        self.assertGreaterEqual(f["vendor"].confidence, 0.9)
        self.assertEqual(f["tax"].value, 10.6)
        self.assertEqual(f["tax_rate"].value, 10)
        self.assertEqual(f["total"].value, 116.6)
        self.assertEqual(f["date"].value, "2026-11-12")
        self.assertFalse(invoice.needs_review)

    def test_split_header_label_does_not_take_a_label_as_value(self):
        # A bare `FROM` or `INVOICE` must not swallow the next label.
        text = "\n".join(["INVOICE", "SUMMARY", "FROM", "TOTAL EUR 116.60"])
        invoice = extract_invoice_from_text(text)
        self.assertIsNone(invoice.fields["invoice_no"].value)
        self.assertNotEqual(invoice.fields["vendor"].value, "TOTAL EUR 116.60")

    def test_split_header_from_does_not_take_recipient_heading(self):
        # PDFops' negative control: remove only the supplier name from the
        # split-header PDF text. `FROM` must not swallow the following
        # `BILL TO` heading as the vendor (which used to give 0.90 + exit 0).
        text = "\n".join(
            [
                "INVOICE",
                "HS-2026-0417",
                "Invoice Date: 2026-11-12",
                "FROM",
                "",
                "BILL TO",
                "",
                "Northwind Studio",
                "Subtotal",
                "EUR 106.00",
                "Tax (10%)",
                "EUR 10.60",
                "TOTAL",
                "EUR 116.60",
            ]
        )
        invoice = extract_invoice_from_text(text)
        f = invoice.fields
        self.assertEqual(f["invoice_no"].value, "HS-2026-0417")
        self.assertNotEqual(f["vendor"].value, "BILL TO")
        self.assertNotEqual(f["vendor"].value, "Northwind Studio")
        self.assertNotIn("BILL TO", f["vendor"].evidence)
        self.assertTrue(invoice.needs_review)
        self.assertLess(f["vendor"].confidence, 0.6)

    def _split_column_invoice_text(self, qty="4", amount="EUR\u00a074.00"):
        # PDFops' native-PDF text: the column headings and each cell are
        # separate text lines, separated by blank lines; currency uses NBSP.
        return "\n".join(
            [
                "INVOICE",
                "HS-2026-0417",
                "Invoice Date: 2026-11-12",
                "FROM",
                "Harbour Supplies Ltd",
                "DESCRIPTION",
                "",
                "QTY",
                "",
                "UNIT",
                "",
                "AMOUNT",
                "",
                "Packing tape, carton of 36",
                "",
                qty,
                "",
                "EUR\u00a018.50",
                "",
                amount,
                "",
                "Courier box, large",
                "",
                "10",
                "",
                "EUR\u00a03.20",
                "",
                "EUR\u00a032.00",
                "",
                "Subtotal",
                "EUR\u00a0106.00",
                "Tax (10%)",
                "EUR\u00a010.60",
                "TOTAL",
                "EUR\u00a0116.60",
            ]
        )

    def test_split_column_header_line_items_are_validated(self):
        # Regression from PDFops' PDF text on issue #2: with one column header
        # per line, no row had two amounts on a single line, so line_items was
        # null. Two rows reconcile with the printed subtotal: 4*18.50=74.00
        # and 10*3.20=32.00, and 74.00+32.00=106.00.
        invoice = extract_invoice_from_text(self._split_column_invoice_text())
        field = invoice.fields["line_items"]
        self.assertEqual(field.value, 2)
        self.assertGreaterEqual(field.confidence, REVIEW_THRESHOLD)
        self.assertEqual(invoice.fields["total"].value, 116.6)
        self.assertFalse(invoice.needs_review)

    def test_split_column_row_without_quantity_leaves_count_unknown(self):
        # PDFops' negative control: drop only the standalone "4". The first
        # row is now incomplete and no longer arithmetic-checkable, so the
        # row count must stay unknown rather than silently reporting one.
        text = self._split_column_invoice_text(qty="")
        text = text.replace("Packing tape, carton of 36\n\n\n", "Packing tape, carton of 36\n\n")
        invoice = extract_invoice_from_text(text)
        field = invoice.fields["line_items"]
        self.assertIsNone(field.value)
        self.assertEqual(field.confidence, 0.0)

    def test_split_column_row_with_inconsistent_arithmetic_is_not_counted(self):
        # 4 * 18.50 is 74.00, not 75.00; the printed subtotal (106.00) also
        # no longer equals the row amounts. Do not report a validated count.
        text = self._split_column_invoice_text(amount="EUR\u00a075.00")
        invoice = extract_invoice_from_text(text)
        field = invoice.fields["line_items"]
        self.assertIsNone(field.value)
        self.assertEqual(field.confidence, 0.0)

    def test_vendor_label_and_name_without_colon_on_one_line(self):
        # PDFops at 97fe3a6: three split-header text variants write the
        # supplier as "FROM Harbour Supplies Ltd" on one line, with no colon.
        # It fell through to the 0.50 heuristic, so --strict exited 5 although
        # the vendor name was explicitly labelled.
        text = "\n".join(
            [
                "INVOICE",
                "HS-2026-0417",
                "Invoice Date: 2026-11-12",
                "FROM Harbour Supplies Ltd",
                "Subtotal",
                "EUR\u00a0106.00",
                "Tax (10%)",
                "EUR\u00a010.60",
                "TOTAL",
                "EUR\u00a0116.60",
            ]
        )
        invoice = extract_invoice_from_text(text)
        f = invoice.fields
        self.assertEqual(f["vendor"].value, "Harbour Supplies Ltd")
        self.assertGreaterEqual(f["vendor"].confidence, 0.9)
        self.assertTrue(f["vendor"].evidence.startswith("FROM Harbour Supplies Ltd"))
        self.assertEqual(f["invoice_no"].value, "HS-2026-0417")
        self.assertEqual(f["total"].value, 116.6)
        self.assertFalse(invoice.needs_review)

    def test_uppercase_from_without_colon_does_not_take_another_label(self):
        # The colon-less branch must still reject a following heading or label.
        for bad in ("FROM BILL TO", "FROM Invoice No: 9001", "FROM TOTAL EUR 116.60"):
            with self.subTest(bad=bad):
                text = "\n".join(
                    [
                        "INVOICE HS-2026-0417",
                        "Invoice Date: 2026-11-12",
                        bad,
                        "TOTAL EUR 116.60",
                    ]
                )
                invoice = extract_invoice_from_text(text)
                self.assertLess(invoice.fields["vendor"].confidence, 0.6)
                self.assertNotIn(invoice.fields["vendor"].value, ("BILL TO", "TOTAL EUR 116.60"))

    def test_currency_symbol_is_low_confidence(self):
        text = "\n".join(
            [
                "From: Example Inc",
                "Invoice No: 9004",
                "Date: 2026-03-04",
                "Total due: $1,000.00",
            ]
        )
        invoice = extract_invoice_from_text(text)
        self.assertEqual(invoice.fields["currency"].value, "USD")
        self.assertLess(invoice.fields["currency"].confidence, REVIEW_THRESHOLD)
        self.assertIn("verify", invoice.fields["currency"].note)

    def test_dates_formats(self):
        cases = {
            "12 Dec 2026": "2026-12-12",
            "Dec 12, 2026": "2026-12-12",
            "2026-12-12": "2026-12-12",
            "25/12/2026": "2026-12-25",
            "12/25/2026": "2026-12-25",
        }
        for raw, expected in cases.items():
            with self.subTest(raw=raw):
                invoice = extract_invoice_from_text(f"From: A\nInvoice No: 1\nDate: {raw}\nTotal: 10.00")
                self.assertEqual(invoice.fields["date"].value, expected)

    def test_empty_text_is_flagged(self):
        invoice = extract_invoice_from_text("")
        self.assertTrue(invoice.needs_review)
        for name in ("vendor", "invoice_no", "date", "currency", "total", "tax"):
            self.assertIsNone(invoice.fields[name].value)

    def test_invoice_from_file_and_json_roundtrip(self):
        with scratch_dir() as directory:
            path = Path(directory) / "invoice.txt"
            path.write_text(clean_invoice_text(), encoding="utf-8")
            invoice = extract_invoice(path)
            payload = invoice.to_dict()
            self.assertEqual(payload["source"], str(path))
            self.assertFalse(payload["needs_review"])
            self.assertIn("confidence", payload["fields"]["total"])
            json.dumps(payload)  # must be JSON serialisable


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #


def run_cli(arguments):
    """Run ``cli_main`` and return ``(exit_code, stdout, stderr)``."""
    stdout, stderr = io.StringIO(), io.StringIO()
    with redirect_stdout(stdout), redirect_stderr(stderr):
        code = cli_main(arguments)
    return code, stdout.getvalue(), stderr.getvalue()


class ScratchDirTestCase(unittest.TestCase):
    """Base class with a real file directory for CLI tests."""

    def setUp(self):
        self._scratch = scratch_dir()
        self.directory = self._scratch.__enter__()

    def tearDown(self):
        self._scratch.__exit__(None, None, None)


class CliTests(ScratchDirTestCase):
    def _write(self, name: str, content: str, encoding: str = "utf-8") -> Path:
        path = self.directory / name
        path.write_text(content, encoding=encoding)
        return path

    def test_extract_json(self):
        path = self._write("note.txt", "hello\nworld\n")
        code, stdout, stderr = run_cli(["extract", str(path), "--json"])
        self.assertEqual(code, 0)
        payload = json.loads(stdout)
        self.assertEqual(payload["text"], "hello\nworld")
        self.assertEqual(payload["chars"], 11)
        self.assertEqual(stderr, "")

    def test_extract_human_output_and_max_chars(self):
        path = self._write("note.txt", "abcdefghij\n")
        code, stdout, _ = run_cli(["extract", str(path), "--max-chars", "4"])
        self.assertEqual(code, 0)
        self.assertTrue(stdout.startswith("abcd"))
        self.assertIn("truncated", stdout)

    def test_tables_json(self):
        path = self._write("data.csv", "name,qty\nWidget,2\nGadget,3\n")
        code, stdout, _ = run_cli(["tables", str(path), "--json"])
        self.assertEqual(code, 0)
        payload = json.loads(stdout)
        self.assertEqual(payload["row_count"], 2)
        self.assertEqual(payload["stats"][1]["kind"], "numeric")

    def test_tables_human_output(self):
        path = self._write("data.tsv", "name\tqty\nWidget\t2\n")
        code, stdout, _ = run_cli(["tables", str(path)])
        self.assertEqual(code, 0)
        self.assertIn("delimiter: tab", stdout)
        self.assertIn("column stats:", stdout)

    def test_invoice_json_without_strict_succeeds_for_messy_input(self):
        path = self._write("messy.txt", messy_invoice_text())
        code, stdout, _ = run_cli(["invoice", str(path), "--json"])
        self.assertEqual(code, 0)
        payload = json.loads(stdout)
        self.assertTrue(payload["needs_review"])
        self.assertIsNone(payload["fields"]["total"]["value"])

    def test_invoice_strict_exits_5_when_review_needed(self):
        path = self._write("messy.txt", messy_invoice_text())
        code, _, stderr = run_cli(["invoice", str(path), "--strict"])
        self.assertEqual(code, 5)
        self.assertIn("--strict", stderr)

    def test_invoice_strict_exits_0_for_clean_input(self):
        path = self._write("clean.txt", clean_invoice_text())
        code, stdout, _ = run_cli(["invoice", str(path), "--strict"])
        self.assertEqual(code, 0)
        self.assertIn("needs_review: false", stdout)

    def test_missing_file_exits_3(self):
        code, _, stderr = run_cli(["extract", str(self.directory / "nope.txt")])
        self.assertEqual(code, 3)
        self.assertIn("file not found", stderr)

    def test_unsupported_format_exits_4(self):
        path = self._write("data.xlsx", "not really xlsx")
        code, _, stderr = run_cli(["extract", str(path)])
        self.assertEqual(code, 4)
        self.assertIn("Unsupported", stderr)

    def test_scanned_pdf_exits_4(self):
        path = self.directory / "scan.pdf"
        path.write_bytes(build_pdf(b"q 100 0 0 100 72 72 cm /Im1 Do Q"))
        code, _, stderr = run_cli(["extract", str(path)])
        self.assertEqual(code, 4)
        self.assertIn("no OCR", stderr)

    def test_no_command_is_usage_error(self):
        with self.assertRaises(SystemExit) as raised:
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                cli_main([])
        self.assertEqual(raised.exception.code, 2)

    def test_python_dash_m_docsmith_version(self):
        result = subprocess.run(
            [sys.executable, "-m", "docsmith", "--version"],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(docsmith.__version__, result.stdout)

    def test_python_dash_m_docsmith_invoice_roundtrip(self):
        path = self._write("invoice.txt", clean_invoice_text())
        result = subprocess.run(
            [sys.executable, "-m", "docsmith", "invoice", str(path), "--json"],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)
        self.assertEqual(payload["fields"]["total"]["value"], 416.48)


# --------------------------------------------------------------------------- #
# packaging
# --------------------------------------------------------------------------- #


class PackagingTests(unittest.TestCase):
    def test_pyproject_declares_no_runtime_dependencies(self):
        try:
            import tomllib
        except ModuleNotFoundError:  # pragma: no cover - Python 3.10 and older
            self.skipTest("tomllib requires Python 3.11+")
        pyproject = REPO_ROOT / "pyproject.toml"
        self.assertTrue(pyproject.is_file())
        data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
        self.assertEqual(data["project"]["name"], "docsmith")
        self.assertEqual(data["project"]["dependencies"], [])
        self.assertIn("docsmith", data["project"]["scripts"])

    def test_license_and_readme_exist(self):
        self.assertTrue((REPO_ROOT / "LICENSE").is_file())
        readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
        lowered = readme.lower()
        self.assertIn("no ocr", lowered)
        self.assertIn("hosted api", lowered)
        # The hosted API is live since 0.2.0: the README must state the real
        # price list, the network, the asset and the payTo address, and must
        # not still point at the reserved placeholder hostname.
        self.assertIn("hosted api (paid) - **live**", lowered)
        self.assertIn("payto", lowered)
        self.assertIn("eip155:8453", lowered)
        self.assertIn("0x7d3142475b7f1e59908f44990267ba06abeb7b8d", lowered)
        self.assertNotIn("api.docsmith.example", lowered)


if __name__ == "__main__":
    unittest.main(verbosity=2)
