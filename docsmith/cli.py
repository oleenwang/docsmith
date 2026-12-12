"""Command line interface: ``python -m docsmith`` or the ``docsmith`` script.

Exit codes
----------
====  =======================================================================
0     Success. Something may still be flagged for review in the output.
1     Unexpected internal error (a bug - please open an issue).
2     Usage error: unknown command, missing argument, bad flag.
3     Input file is missing or could not be read.
4     Input is unsupported or undecodable: unknown file type, encrypted PDF,
      scanned PDF without a text layer, empty or malformed delimited data.
5     ``invoice --strict`` only: the extraction succeeded but at least one
      required field is missing or below the review threshold.
====  =======================================================================

Human-readable results go to stdout. Warnings go to stderr so that piping
stdout stays clean. ``--json`` always emits one JSON document on stdout.
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any, Optional, Sequence

from . import __version__
from .extract import (
    ExtractionError,
    UnsupportedFormatError,
    UnsupportedPdfError,
    extract_text,
)
from .invoice import REVIEW_THRESHOLD, Invoice, extract_invoice
from .tables import Table, load_table

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_USAGE = 2
EXIT_NOT_FOUND = 3
EXIT_UNSUPPORTED = 4
EXIT_NEEDS_REVIEW = 5

EXIT_CODE_HELP = """\
exit codes:
  0  success (output may still say needs_review: true)
  1  unexpected internal error
  2  usage error
  3  input file missing or unreadable
  4  unsupported or undecodable input
  5  invoice --strict: result needs human review
"""


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="docsmith",
        description=(
            "Dependency-free text, table and invoice extraction. "
            "No OCR, no network calls, no accounts."
        ),
        epilog=EXIT_CODE_HELP,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--version", action="version", version=f"docsmith {__version__}")
    subparsers = parser.add_subparsers(dest="command", required=True, metavar="command")

    extract_parser = subparsers.add_parser(
        "extract",
        help="extract plain text from a document",
        description="Extract plain text from .txt/.md/.json/.csv/.tsv/.docx/.pdf.",
    )
    extract_parser.add_argument("path", help="file to read")
    extract_parser.add_argument("--json", action="store_true", help="emit JSON instead of text")
    extract_parser.add_argument(
        "--pdf-engine",
        choices=("native", "pypdf"),
        default="native",
        help="PDF reader: 'native' (stdlib, default) or 'pypdf' (optional dependency)",
    )
    extract_parser.add_argument(
        "--max-chars",
        type=int,
        default=None,
        metavar="N",
        help="print at most N characters of text (human output only)",
    )

    tables_parser = subparsers.add_parser(
        "tables",
        help="normalize a CSV/TSV file and report column statistics",
        description="Sniff the delimiter, trim cells, dedupe the header, coerce numeric columns.",
    )
    tables_parser.add_argument("path", help="file to read")
    tables_parser.add_argument("--json", action="store_true", help="emit JSON instead of a table")
    tables_parser.add_argument(
        "--delimiter",
        default=None,
        help="override delimiter sniffing (for example ',' or $'\\t')",
    )
    tables_parser.add_argument(
        "--no-header",
        action="store_true",
        help="treat the first row as data and name columns column_1, column_2, ...",
    )
    tables_parser.add_argument(
        "--max-rows",
        type=int,
        default=20,
        metavar="N",
        help="print at most N data rows (default: 20)",
    )

    invoice_parser = subparsers.add_parser(
        "invoice",
        help="extract invoice fields with per-field confidence",
        description="Rule-based vendor, invoice number, date, currency, total and tax extraction.",
    )
    invoice_parser.add_argument("path", help="file to read")
    invoice_parser.add_argument("--json", action="store_true", help="emit JSON instead of a table")
    invoice_parser.add_argument(
        "--pdf-engine",
        choices=("native", "pypdf"),
        default="native",
        help="PDF reader for PDF inputs: 'native' (stdlib) or 'pypdf'",
    )
    invoice_parser.add_argument(
        "--strict",
        action="store_true",
        help=f"exit {EXIT_NEEDS_REVIEW} when a required field is below {REVIEW_THRESHOLD}",
    )

    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Run the CLI and return a process exit code."""
    _configure_streams()
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        if args.command == "extract":
            return _run_extract(args)
        if args.command == "tables":
            return _run_tables(args)
        if args.command == "invoice":
            return _run_invoice(args)
    except FileNotFoundError as exc:
        print(f"error: file not found: {exc.filename}", file=sys.stderr)
        return EXIT_NOT_FOUND
    except IsADirectoryError as exc:
        print(f"error: not a file: {exc.filename}", file=sys.stderr)
        return EXIT_NOT_FOUND
    except PermissionError as exc:
        print(f"error: permission denied: {exc.filename}", file=sys.stderr)
        return EXIT_NOT_FOUND
    except (UnsupportedPdfError, UnsupportedFormatError, ExtractionError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_UNSUPPORTED
    except ValueError as exc:
        print(f"error: bad input: {exc}", file=sys.stderr)
        return EXIT_UNSUPPORTED
    except BrokenPipeError:
        return EXIT_OK
    except Exception as exc:  # noqa: BLE001 - last-resort reporting for a CLI
        print(f"internal error: {type(exc).__name__}: {exc}", file=sys.stderr)
        return EXIT_ERROR

    parser.print_help(sys.stderr)
    return EXIT_USAGE


# --------------------------------------------------------------------------- #
# Commands
# --------------------------------------------------------------------------- #


def _run_extract(args: argparse.Namespace) -> int:
    extraction = extract_text(args.path, pdf_engine=args.pdf_engine)
    if args.json:
        print(json.dumps(extraction.to_dict(), indent=2, ensure_ascii=False))
    else:
        text = extraction.text
        if args.max_chars is not None and len(text) > args.max_chars:
            text = text[: args.max_chars] + "\n[... truncated by --max-chars ...]"
        if text:
            sys.stdout.write(text if text.endswith("\n") else text + "\n")
        if not extraction.text:
            print("(no text found)", file=sys.stderr)
    _print_warnings(extraction.warnings)
    return EXIT_OK


def _run_tables(args: argparse.Namespace) -> int:
    table = load_table(args.path, delimiter=args.delimiter, has_header=not args.no_header)
    if args.json:
        print(json.dumps(table.to_dict(), indent=2, ensure_ascii=False))
    else:
        _print_table(table, max_rows=max(0, args.max_rows))
    _print_warnings(table.warnings)
    return EXIT_OK


def _run_invoice(args: argparse.Namespace) -> int:
    invoice = extract_invoice(args.path, pdf_engine=args.pdf_engine)
    if args.json:
        print(json.dumps(invoice.to_dict(), indent=2, ensure_ascii=False))
    else:
        _print_invoice(invoice)
    _print_warnings(invoice.warnings)
    if args.strict and invoice.needs_review:
        print(
            "error: --strict: result needs human review before it is used",
            file=sys.stderr,
        )
        return EXIT_NEEDS_REVIEW
    return EXIT_OK


# --------------------------------------------------------------------------- #
# Rendering
# --------------------------------------------------------------------------- #


def _print_table(table: Table, max_rows: int) -> None:
    widths = [len(name) for name in table.header]
    shown = table.rows[:max_rows]
    for row in shown:
        for index, value in enumerate(row):
            widths[index] = max(widths[index], len(_cell_text(value)))
    widths = [min(width, 40) for width in widths]

    print(f"source: {table.source or '<text>'}")
    print(
        f"delimiter: {_delimiter_name(table.delimiter)} | rows: {table.row_count} "
        f"| columns: {table.column_count}"
    )
    print()
    print("   " + "  ".join(name.ljust(widths[index]) for index, name in enumerate(table.header)))
    print("   " + "  ".join("-" * widths[index] for index in range(len(table.header))))
    for position, row in enumerate(shown, start=1):
        cells = [_cell_text(value)[: widths[index]] for index, value in enumerate(row)]
        print(f"{position:>2} " + "  ".join(cells[index].ljust(widths[index]) for index in range(len(cells))))
    if table.row_count > len(shown):
        print(f"   ... {table.row_count - len(shown)} more row(s) not printed (--max-rows)")
    print()
    print("column stats:")
    for stat in table.stats:
        extra = ""
        if stat.kind == "numeric":
            extra = (
                f" min={_cell_text(stat.min)} max={_cell_text(stat.max)}"
                f" sum={_cell_text(stat.sum)} mean={_cell_text(stat.mean)}"
            )
        print(
            f"  {stat.name:<16} {stat.kind:<8} non_empty={stat.non_empty}"
            f" nulls={stat.nulls} unique={stat.unique}{extra}"
        )


def _print_invoice(invoice: Invoice) -> None:
    print(f"source: {invoice.source or '<text>'}")
    print(f"needs_review: {str(invoice.needs_review).lower()}  (threshold {REVIEW_THRESHOLD})")
    print()
    header = ("field", "value", "conf", "evidence")
    print(f"{header[0]:<11}{header[1]:<26}{header[2]:<7}{header[3]}")
    print(f"{'-' * 11}{'-' * 26}{'-' * 7}{'-' * 40}")
    for name, item in invoice.fields.items():
        value = "-" if item.value is None else str(item.value)
        evidence = item.evidence.replace("\t", " ")[:60]
        print(f"{name:<11}{value[:25]:<26}{item.confidence:<7.2f}{evidence}")
        if item.note:
            print(f"{'':<11}note: {item.note}")
    print()
    print("confidence is a rule-strength score, not a calibrated probability.")


def _cell_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, float):
        if value.is_integer():
            return str(int(value))
        return f"{value:.4f}".rstrip("0").rstrip(".")
    return str(value)


def _delimiter_name(delimiter: str) -> str:
    names = {",": "comma", "\t": "tab", ";": "semicolon", "|": "pipe"}
    return f"{names.get(delimiter, 'custom')} {delimiter!r}"


def _print_warnings(warnings: Sequence[str]) -> None:
    for warning in warnings:
        print(f"warning: {warning}", file=sys.stderr)


def _configure_streams() -> None:
    """Use UTF-8 for stdout/stderr so currency symbols do not crash the CLI."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (ValueError, OSError):
            pass


if __name__ == "__main__":  # pragma: no cover - `python -m docsmith.cli`
    sys.exit(main())
