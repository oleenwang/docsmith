"""docsmith - dependency-free text, table and invoice extraction.

Quick start::

    from docsmith import extract_text, load_table, extract_invoice

    print(extract_text("invoice.pdf").text)
    table = load_table("export.csv")
    print(table.row_count, table.stats[0].kind)
    result = extract_invoice("invoice.docx")
    if result.needs_review:
        ...

The core package imports only the Python standard library. There is no OCR and
there is no scanned-PDF support; see ``README.md`` for the exact limits.
"""

from __future__ import annotations

from .extract import (
    Extraction,
    ExtractionError,
    UnsupportedFormatError,
    UnsupportedPdfError,
    extract_bytes,
    extract_text,
)
from .invoice import (
    CONFIDENCE_NOTE,
    Invoice,
    InvoiceField,
    extract_invoice,
    extract_invoice_from_text,
)
from .tables import ColumnStats, Table, load_table, normalize, parse_table, sniff_delimiter

__version__ = "0.2.0"

__all__ = [
    "CONFIDENCE_NOTE",
    "ColumnStats",
    "Extraction",
    "ExtractionError",
    "Invoice",
    "InvoiceField",
    "Table",
    "UnsupportedFormatError",
    "UnsupportedPdfError",
    "__version__",
    "extract_bytes",
    "extract_invoice",
    "extract_invoice_from_text",
    "extract_text",
    "load_table",
    "normalize",
    "parse_table",
    "sniff_delimiter",
]
