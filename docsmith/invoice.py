"""Rule-based invoice field extraction with per-field confidence.

This module does not use a language model. It looks for labelled lines, validates
what it finds, and reports how strong the evidence was for each field.

Reading the output
------------------
Every field carries a ``confidence`` in ``[0.0, 1.0]`` and an ``evidence`` string
(the line or rule that produced it). Confidence is a **rule-strength score, not a
calibrated probability**: ``0.9`` means "an explicit ``Total due:`` label matched a
single amount on the same line", not "90% of documents like this are correct".

The extractor is deliberately allowed to return ``value=None``. If the tax amount
is not stated, or the day/month order is ambiguous, the field is left empty or
flagged instead of guessed. :attr:`Invoice.needs_review` is ``True`` whenever a
required field (vendor, invoice number, date, total) is missing or scored below
:data:`REVIEW_THRESHOLD`, which is the signal an automated pipeline should act on.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date as date_class
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .extract import extract_text
from .tables import parse_number

__all__ = [
    "CONFIDENCE_NOTE",
    "Invoice",
    "InvoiceField",
    "REQUIRED_FIELDS",
    "REVIEW_THRESHOLD",
    "extract_invoice",
    "extract_invoice_from_text",
]

REVIEW_THRESHOLD = 0.6
REQUIRED_FIELDS: Tuple[str, ...] = ("vendor", "invoice_no", "date", "total")
CONFIDENCE_NOTE = (
    "confidence is a rule-strength score in [0, 1], not a calibrated probability"
)


@dataclass
class InvoiceField:
    """One extracted field with its evidence and rule-strength score."""

    name: str
    value: Any
    confidence: float
    evidence: str = ""
    note: str = ""

    @property
    def ok(self) -> bool:
        return self.value is not None and self.confidence >= REVIEW_THRESHOLD

    def to_dict(self) -> Dict[str, Any]:
        return {
            "value": self.value,
            "confidence": round(self.confidence, 2),
            "evidence": self.evidence,
            "note": self.note,
        }


@dataclass
class Invoice:
    """Extracted invoice fields plus an explicit review flag."""

    fields: Dict[str, InvoiceField]
    warnings: List[str] = field(default_factory=list)
    text_length: int = 0
    source: str = ""

    @property
    def needs_review(self) -> bool:
        """True when a required field is missing or scored below the threshold."""
        for name in REQUIRED_FIELDS:
            item = self.fields.get(name)
            if item is None or item.value is None or item.confidence < REVIEW_THRESHOLD:
                return True
        return False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "source": self.source,
            "text_length": self.text_length,
            "needs_review": self.needs_review,
            "confidence_note": CONFIDENCE_NOTE,
            "fields": {name: item.to_dict() for name, item in self.fields.items()},
            "warnings": list(self.warnings),
        }


# --------------------------------------------------------------------------- #
# Public API
# --------------------------------------------------------------------------- #


def extract_invoice(path: Any, pdf_engine: str = "native") -> Invoice:
    """Extract text from ``path`` and run the invoice rules over it."""
    extraction = extract_text(path, pdf_engine=pdf_engine)
    invoice = extract_invoice_from_text(extraction.text)
    invoice.source = str(path)
    invoice.warnings.extend(extraction.warnings)
    return invoice


def extract_invoice_from_text(text: str) -> Invoice:
    """Run the invoice rules over already-extracted ``text``."""
    lines = _join_split_label_amounts(text.splitlines())
    warnings: List[str] = []

    fields: Dict[str, InvoiceField] = {
        "vendor": _vendor(lines),
        "invoice_no": _invoice_number(lines),
        "date": _document_date(lines),
        "currency": _currency(lines, warnings),
        "total": _total(lines, warnings),
    }
    tax_field, rate_field = _tax(lines)
    fields["tax"] = tax_field
    fields["tax_rate"] = rate_field
    fields["line_items"] = _line_items(lines)

    if fields["vendor"].value is not None and not fields["vendor"].note:
        fields["vendor"].note = "vendor names are heuristic; check the source document"
    if tax_field.value is None and rate_field.value is not None:
        warnings.append(
            "A tax rate was found but no tax amount; the amount was not calculated "
            "because the taxable base is unknown."
        )
    if (
        tax_field.value is not None
        and fields["total"].value is not None
        and tax_field.value > fields["total"].value
    ):
        warnings.append(
            "The tax amount is larger than the total; one of them is probably wrong."
        )

    return Invoice(fields=fields, warnings=warnings, text_length=len(text))


# --------------------------------------------------------------------------- #
# Shared helpers
# --------------------------------------------------------------------------- #

_DATE_LIKE = re.compile(r"\d{4}[-/.]\d{1,2}[-/.]\d{1,2}|\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4}")
_AMOUNT_TOKEN = re.compile(
    r"(?:[$€£₹¥]\s*)?\(?-?(?:\d[\d,\u00a0]*(?:\.\d+)?|\.\d+)\)?"
)
_RATE = re.compile(r"(\d{1,2}(?:\.\d+)?)\s*%")
_MONTHS = {
    "jan": 1,
    "feb": 2,
    "mar": 3,
    "apr": 4,
    "may": 5,
    "jun": 6,
    "jul": 7,
    "aug": 8,
    "sep": 9,
    "sept": 9,
    "oct": 10,
    "nov": 11,
    "dec": 12,
}
_MONTH_PATTERN = (
    r"(jan|feb|mar|apr|may|jun|jul|aug|sept|sep|oct|nov|dec)[a-z]*\.?,?"
)


def _amount_matches(line: str) -> List[Tuple[float, int]]:
    """Amounts on ``line`` as ``(value, start_index)``, dates and rates removed."""
    cleaned = _DATE_LIKE.sub(lambda match: " " * len(match.group(0)), line)
    matches: List[Tuple[float, int]] = []
    for match in _AMOUNT_TOKEN.finditer(cleaned):
        if cleaned.startswith("%", match.end()):
            continue  # a rate, handled separately
        value = parse_number(match.group(0))
        if value is not None:
            matches.append((value, match.start()))
    return matches


def _first_number_after(line: str, position: int) -> Optional[float]:
    """First amount that starts at or after ``position`` on ``line``."""
    matches = _amount_matches(line)
    for value, start in matches:
        if start >= position:
            return value
    return None


_SPLIT_LABEL_RE = re.compile(
    r"^\s*(?:"
    r"(?:grand\s+|invoice\s+|sales\s+|sub\s*-?\s*)?total(?:\s+amount(?:\s+due)?)?"
    r"|amount\s+due|balance\s+due|sub\s*-?\s*total"
    r"|(?:sales\s+|tax\s+)?amount"
    r"|sales\s+tax|tax|vat|gst"
    r")\s*(?:\(?\s*\d{1,2}(?:\.\d+)?\s*%\s*\)?)?\s*[:.\-]?\s*$",
    re.I,
)


def _looks_like_amount_line(line: str) -> bool:
    """True when ``line`` is only one amount, optionally with a currency marker."""
    if len(_amount_matches(line)) != 1:
        return False
    rest = re.sub(
        r"\b(?:" + "|".join(_CURRENCY_CODES) + r")\b", " ", line.strip(), flags=re.I
    )
    rest = rest.strip(" \t:;.")
    return bool(re.fullmatch(r"[\(\-]?[$€£₹¥]?\s*-?\d[\d,.\u00a0]*\)?", rest))


_SPLIT_HEADER_LABEL_RE = re.compile(
    r"^\s*(?P<label>"
    r"invoice(?:\s*(?:no\.?|num(?:ber)?|#))?"
    r"|inv\s*(?:no\.?|num(?:ber)?|#)?"
    r"|from|invoiced\s+by|bill(?:ed)?\s+from"
    r")\s*[:.\-]?\s*$",
    re.I,
)
_HEADER_INVOICE_VALUE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/\-]{2,29}$")
_RECIPIENT_HEADING_RE = re.compile(
    r"^\s*(?:bill(?:ed)?\s*-?\s*to|ship(?:ped)?\s*-?\s*to|sold\s*-?\s*to|"
    r"deliver(?:y)?\s*-?\s*to|invoice\s*-?\s*to|remit\s*-?\s*to|"
    r"recipient|buyer|client|customer)\s*:?\s*$",
    re.I,
)


def _header_value_ok(label: str, value: str) -> bool:
    """Whether the line after a standalone header label is its value."""
    value = value.strip()
    if not value:
        return False
    is_invoice_label = label.lower().startswith(("invoice", "inv"))
    if is_invoice_label:
        # An invoice identifier: a compact token that contains a digit
        # ("HS-2026-0417", "INV-2041"); never the next label.
        return bool(_HEADER_INVOICE_VALUE_RE.match(value)) and any(ch.isdigit() for ch in value)
    return (
        any(ch.isalpha() for ch in value)
        and not _SPLIT_HEADER_LABEL_RE.match(value)
        and not _SPLIT_LABEL_RE.match(value)
        and not _amount_matches(value)
        # A recipient heading ("BILL TO", "SHIP TO") after a bare FROM is
        # not the supplier's name; a "Label: value" line is a different field.
        and not _RECIPIENT_HEADING_RE.match(value)
        and not value.endswith(":")
        and not re.match(r"^[A-Za-z][A-Za-z /#.&()\-]{1,28}:\s*\S", value)
    )


def _join_split_label_amounts(lines: Sequence[str]) -> List[str]:
    """Re-join label lines and amount lines split by column-style PDF text.

    Some PDF extractors emit a table row as two separate lines: the label (e.g.
    ``Tax (10%)``) and then its right-aligned amount (``EUR 10.60``).  Only a
    line that is *exactly* a total/tax label (with no amount of its own) is
    joined, and only to the next non-empty line when that line is *only* an
    amount with an optional currency marker.  A following ``TOTAL EUR 116.60``
    is not amount-only, so a removed tax amount never borrows the total.
    """
    out: List[str] = []
    index = 0
    total = len(lines)
    while index < total:
        line = lines[index]
        header = _SPLIT_HEADER_LABEL_RE.match(line)
        if header and not _amount_matches(line):
            probe = index + 1
            while probe < total and not lines[probe].strip():
                probe += 1
            if probe < total and _header_value_ok(header.group("label"), lines[probe]):
                # Header labels may rely on a colon for a confident match
                # ("FROM: Harbour Supplies Ltd" -> 0.90 rather than 0.50).
                out.append(line.rstrip().rstrip(":.- ") + ": " + lines[probe].strip())
                index = probe + 1
                continue
        if _SPLIT_LABEL_RE.match(line) and not _amount_matches(line):
            probe = index + 1
            while probe < total and not lines[probe].strip():
                probe += 1
            if probe < total and _looks_like_amount_line(lines[probe]):
                out.append(line.rstrip() + " " + lines[probe].strip())
                index = probe + 1
                continue
        out.append(line)
        index += 1
    return out


def _clean(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip(" \t:;,-#")


def _missing(name: str, note: str = "") -> InvoiceField:
    return InvoiceField(name=name, value=None, confidence=0.0, evidence="", note=note)


# --------------------------------------------------------------------------- #
# Vendor
# --------------------------------------------------------------------------- #

_VENDOR_LABEL = re.compile(
    r"^(?:bill(?:ed)?\s*from|invoiced?\s*by|issued\s*by|from|supplier|vendor|seller|company)"
    r"\s*[:\-]\s*(?P<rest>.*)$",
    re.IGNORECASE,
)
# Native-PDF text sometimes keeps a fully upper-case vendor label and its value
# on one line with only a space: "FROM Harbour Supplies Ltd".  Restrict this
# branch to upper-case labels (so ordinary prose "From January..." is not
# treated as a label) and re-use the same value checks as split header labels.
_VENDOR_LABEL_SPACE = re.compile(
    r"^(?P<label>BILL(?:ED)?\s+FROM|INVOICED?\s+BY|ISSUED\s+BY|FROM|SUPPLIER|VENDOR|SELLER|COMPANY)"
    r"\s+(?P<rest>\S.*)$"
)
_NOT_VENDOR_LINE = re.compile(
    r"invoice|inv[ -]?no|date|total|amount|tax|vat|gst|subtotal|due|bill\s*to|ship\s*to|"
    r"customer|client|phone|fax|email|www\.|https?:|@",
    re.IGNORECASE,
)


def _vendor(lines: Sequence[str]) -> InvoiceField:
    non_empty = [(index, line.strip()) for index, line in enumerate(lines) if line.strip()]

    for position, (_, line) in enumerate(non_empty[:40]):
        match = _VENDOR_LABEL.match(line)
        if match is None:
            spaced = _VENDOR_LABEL_SPACE.match(line)
            if spaced is not None:
                rest = _clean(spaced.group("rest"))
                if (
                    rest
                    and _header_value_ok(spaced.group("label"), rest)
                    and not _NOT_VENDOR_LINE.search(rest)
                ):
                    return InvoiceField(
                        name="vendor",
                        value=rest,
                        confidence=0.9,
                        evidence=line,
                        note="matched an explicit vendor/supplier label (colon omitted)",
                    )
            continue
        rest = _clean(match.group("rest"))
        if rest:
            return InvoiceField(
                name="vendor",
                value=rest,
                confidence=0.9,
                evidence=line,
                note="matched an explicit vendor/supplier label",
            )
        if position + 1 < len(non_empty):
            following = _clean(non_empty[position + 1][1])
            if following and not _NOT_VENDOR_LINE.search(following):
                return InvoiceField(
                    name="vendor",
                    value=following,
                    confidence=0.8,
                    evidence=f"{line} / {following}",
                    note="label was on its own line; used the next line",
                )

    for _, line in non_empty[:5]:
        candidate = _clean(line)
        if not candidate or _NOT_VENDOR_LINE.search(candidate):
            continue
        if len(candidate) < 2 or len(candidate) > 80:
            continue
        digits = sum(character.isdigit() for character in candidate)
        confidence = 0.5
        note = "no vendor label found; used the first non-label line"
        if digits > len(candidate) / 3:
            confidence = 0.35
            note = "no vendor label found and the first line looks like an address or ID"
        return InvoiceField(
            name="vendor",
            value=candidate,
            confidence=confidence,
            evidence=line,
            note=note,
        )

    return _missing("vendor", "no vendor-like line found in the first lines")


# --------------------------------------------------------------------------- #
# Invoice number
# --------------------------------------------------------------------------- #

_INVOICE_LABELLED = re.compile(
    r"\b(?:invoice|inv)\s*(?:no\.?|number|num|nr\.?|#|id)?\s*[:#\-]?\s*"
    r"([A-Za-z0-9][A-Za-z0-9._/\-]{1,29})",
    re.IGNORECASE,
)
_INVOICE_PREFIXED = re.compile(r"\b(?:inv|invoice)[-_. ]?[A-Z0-9][A-Z0-9._/\-]{2,29}\b", re.IGNORECASE)
_INVOICE_LOOSE = re.compile(r"\binvoice\b\s*[:#\-]?\s*([A-Za-z0-9][A-Za-z0-9._/\-]{2,29})", re.IGNORECASE)
_REJECTED_NUMBERS = {
    "date",
    "no",
    "number",
    "num",
    "nr",
    "id",
    "total",
    "amount",
    "due",
    "to",
    "from",
    "for",
    "ref",
    "page",
    "status",
}


def _looks_like_invoice_number(value: str) -> bool:
    value = value.strip(" .,:;#-")
    if not value or len(value) > 30:
        return False
    if not any(character.isdigit() for character in value):
        return False
    if value.lower().strip(".") in _REJECTED_NUMBERS:
        return False
    if _DATE_LIKE.fullmatch(value):
        return False
    return True


def _invoice_number(lines: Sequence[str]) -> InvoiceField:
    for line in lines:
        match = _INVOICE_LABELLED.search(line)
        if match is None:
            continue
        value = match.group(1)
        start = match.start(1)
        if start > 0 and line[start - 1] in "-_/.":
            # The label pattern matched the tail of an identifier such as
            # "INV-2026-001"; take the whole token instead of "2026-001".
            token_start = start
            while token_start > 0 and not line[token_start - 1].isspace():
                token_start -= 1
            value = line[token_start:start] + value
        if _looks_like_invoice_number(value):
            return InvoiceField(
                name="invoice_no",
                value=value.strip(" .,:;#-"),
                confidence=0.9,
                evidence=line.strip(),
                note="matched an explicit invoice number label",
            )

    for line in lines:
        match = _INVOICE_PREFIXED.search(line)
        if match is not None and _looks_like_invoice_number(match.group(0)):
            return InvoiceField(
                name="invoice_no",
                value=match.group(0).strip(" .,:;#-"),
                confidence=0.8,
                evidence=line.strip(),
                note="found an INV-... style identifier",
            )

    for line in lines:
        match = _INVOICE_LOOSE.search(line)
        if match is not None and _looks_like_invoice_number(match.group(1)):
            return InvoiceField(
                name="invoice_no",
                value=match.group(1).strip(" .,:;#-"),
                confidence=0.55,
                evidence=line.strip(),
                note="only a loose 'invoice ...' match; verify this value",
            )

    return _missing("invoice_no", "no invoice number with a digit was found")


# --------------------------------------------------------------------------- #
# Date
# --------------------------------------------------------------------------- #


def _make_date(year: int, month: int, day: int) -> Optional[str]:
    if year < 100:
        year += 2000
    try:
        return date_class(year, month, day).isoformat()
    except ValueError:
        return None


def _date_candidates(lines: Sequence[str]) -> List[Tuple[float, str, str, str]]:
    """All date candidates as ``(score, iso_date, evidence, note)``."""
    candidates: List[Tuple[float, str, str, str]] = []

    for line in lines:
        stripped = line.strip()
        if not stripped:
            continue
        low = stripped.lower()
        is_date_line = "date" in low
        due_only = "due date" in low and "invoice date" not in low

        for match in re.finditer(r"\b(20\d{2})[-/.](\d{1,2})[-/.](\d{1,2})\b", stripped):
            iso = _make_date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
            if iso:
                candidates.append((_date_score(0.9, is_date_line, due_only), iso, stripped, ""))

        for match in re.finditer(
            r"\b(\d{1,2})[ \t]+" + _MONTH_PATTERN + r"[ \t]+(\d{4})\b", stripped, re.IGNORECASE
        ):
            iso = _make_date(int(match.group(3)), _MONTHS[match.group(2).lower()], int(match.group(1)))
            if iso:
                candidates.append((_date_score(0.9, is_date_line, due_only), iso, stripped, ""))

        for match in re.finditer(
            r"\b" + _MONTH_PATTERN + r"[ \t]+(\d{1,2}),?[ \t]+(\d{4})\b", stripped, re.IGNORECASE
        ):
            iso = _make_date(int(match.group(3)), _MONTHS[match.group(1).lower()], int(match.group(2)))
            if iso:
                candidates.append((_date_score(0.9, is_date_line, due_only), iso, stripped, ""))

        for match in re.finditer(r"\b(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{2,4})\b", stripped):
            first, second, year_raw = (int(match.group(1)), int(match.group(2)), int(match.group(3)))
            year = year_raw + 2000 if year_raw < 100 else year_raw
            if first > 12 and second <= 12:
                iso = _make_date(year, second, first)
                note = ""
                confidence = 0.85
            elif second > 12 and first <= 12:
                iso = _make_date(year, first, second)
                note = ""
                confidence = 0.85
            elif first <= 12 and second <= 12:
                iso = _make_date(year, second, first)
                note = "day/month order is ambiguous; assumed DD/MM/YYYY"
                confidence = 0.4
            else:
                continue
            if iso:
                candidates.append((_date_score(confidence, is_date_line, due_only), iso, stripped, note))

    return candidates


def _date_score(confidence: float, is_date_line: bool, due_only: bool) -> float:
    score = confidence
    if is_date_line:
        score = min(0.97, score + 0.05)
    if due_only:
        score -= 0.15
    return score


def _document_date(lines: Sequence[str]) -> InvoiceField:
    candidates = _date_candidates(lines)
    if not candidates:
        return _missing("date", "no recognisable date found")
    best = max(candidates, key=lambda item: item[0])
    score, iso, evidence, note = best
    if note:
        note += "; verify against the source"
    confidence = min(0.95, score)
    return InvoiceField(
        name="date",
        value=iso,
        confidence=confidence,
        evidence=evidence,
        note=note,
    )


# --------------------------------------------------------------------------- #
# Currency
# --------------------------------------------------------------------------- #

_CURRENCY_CODES = (
    "USDC",
    "USDT",
    "USD",
    "EUR",
    "GBP",
    "INR",
    "JPY",
    "CAD",
    "AUD",
    "CNY",
    "RMB",
    "SGD",
    "CHF",
    "HKD",
    "NZD",
    "ZAR",
    "BRL",
    "MXN",
    "AED",
)
_CURRENCY_CODE_RE = re.compile(r"\b(" + "|".join(_CURRENCY_CODES) + r")\b")
_SYMBOL_CURRENCY = {
    "$": ("USD", 0.55, "the $ symbol is used by USD, CAD and AUD"),
    "€": ("EUR", 0.85, ""),
    "£": ("GBP", 0.85, ""),
    "₹": ("INR", 0.85, ""),
    "¥": ("JPY", 0.5, "the ¥ symbol is used by JPY and CNY"),
}


def _currency(lines: Sequence[str], warnings: List[str]) -> InvoiceField:
    counts: Dict[str, int] = {}
    symbol_counts: Dict[str, int] = {}
    currency_lines: List[str] = []
    for line in lines:
        for match in _CURRENCY_CODE_RE.finditer(line.upper()):
            code = match.group(1)
            if code == "RMB":
                code = "CNY"
            counts[code] = counts.get(code, 0) + 1
            if line.strip() not in currency_lines:
                currency_lines.append(line.strip())
        for symbol in _SYMBOL_CURRENCY:
            if symbol in line:
                symbol_counts[symbol] = symbol_counts.get(symbol, 0) + 1

    if counts:
        code = max(counts, key=lambda key: counts[key])
        conflict = None
        for symbol in symbol_counts:
            symbol_code = _SYMBOL_CURRENCY[symbol][0]
            if symbol_code != code:
                conflict = symbol
        if conflict:
            warnings.append(
                f"Currency conflict: the code {code} appears, but so does the symbol "
                f"{conflict}; the explicit code was used."
            )
        return InvoiceField(
            name="currency",
            value=code,
            confidence=0.95,
            evidence=f"explicit code {code}",
            note="",
        )

    if symbol_counts:
        symbol = max(symbol_counts, key=lambda key: symbol_counts[key])
        code, confidence, note = _SYMBOL_CURRENCY[symbol]
        evidence = f"symbol {symbol} appears {symbol_counts[symbol]} time(s)"
        if confidence < REVIEW_THRESHOLD:
            note = f"{note}; verify the currency before charging anything"
        return InvoiceField(
            name="currency",
            value=code,
            confidence=confidence,
            evidence=evidence,
            note=note,
        )

    return _missing("currency", "no currency code or symbol found")


# --------------------------------------------------------------------------- #
# Total and tax
# --------------------------------------------------------------------------- #

_TOTAL_LABELS: Sequence[Tuple[str, float]] = (
    ("amount due", 0.95),
    ("total due", 0.95),
    ("balance due", 0.9),
    ("grand total", 0.92),
    ("invoice total", 0.92),
    ("total amount", 0.9),
    ("total", 0.75),
)


def _total_label_hits(line: str) -> List[Tuple[int, float, str, int]]:
    """``(priority, confidence, label, position)`` for total-like labels."""
    low = line.lower()
    hits: List[Tuple[int, float, str, int]] = []
    for priority, (label, confidence) in enumerate(_TOTAL_LABELS):
        start = 0
        while True:
            position = low.find(label, start)
            if position == -1:
                break
            start = position + 1
            if not _is_word(low, position, len(label)):
                continue
            if label == "total":
                before = low[:position].rstrip()
                after = low[position + len(label):].lstrip()
                if before.endswith("sub") or before.endswith("sub-"):
                    continue
                if after.startswith(("tax", "vat", "gst", "discount")):
                    continue
            hits.append((priority, confidence, label, position))
    return hits


def _is_word(text: str, position: int, length: int) -> bool:
    before_ok = position == 0 or not text[position - 1].isalnum()
    after_ok = position + length >= len(text) or not text[position + length].isalnum()
    return before_ok and after_ok


def _total(lines: Sequence[str], warnings: List[str]) -> InvoiceField:
    candidates: List[Tuple[int, float, float, str, str]] = []
    for line in lines:
        hits = _total_label_hits(line)
        if not hits:
            continue
        hits.sort(key=lambda item: item[0])
        priority, confidence, label, position = hits[0]
        value = _first_number_after(line, position)
        note = ""
        if value is None:
            amounts = _amount_matches(line)
            if not amounts:
                continue
            value = amounts[-1][0]
            confidence -= 0.2
            note = "the amount appears before the label; verify the row layout"
        candidates.append((priority, confidence, value, line.strip(), note))

    if not candidates:
        return _missing("total", "no total-like label with an amount was found")

    best_priority = min(candidate[0] for candidate in candidates)
    best = [candidate for candidate in candidates if candidate[0] == best_priority]
    chosen = best[0]
    priority, confidence, value, evidence, note = chosen

    distinct = {round(candidate[2], 2) for candidate in best}
    if len(best) > 1 and len(distinct) > 1:
        alternatives = ", ".join(
            f"{candidate[2]:,.2f} ({candidate[3]})" for candidate in best
        )
        note = (
            f"conflicting {_TOTAL_LABELS[priority][0]!r} lines: {alternatives}; "
            "used the first one"
        )
        confidence = 0.45
        warnings.append(
            "Multiple conflicting totals were found; the total is not safe to auto-post."
        )

    return InvoiceField(
        name="total",
        value=round(value, 2),
        confidence=confidence,
        evidence=evidence,
        note=note,
    )


_TAX_LABELS: Sequence[Tuple[str, float]] = (
    ("sales tax", 0.9),
    ("tax amount", 0.9),
    ("vat", 0.85),
    ("gst", 0.85),
    ("tax", 0.7),
)

#: A tax/VAT/GST label followed by one of these tokens is an identifier (a
#: registration or tax number), not an amount.  E.g. "VAT ID: DEMO000042" or
#: "Tax No: 12345" must never be read as tax = 42.00 / 12345.00.
_TAX_IDENTIFIER_SUFFIX = re.compile(
    r"^[\s\-_.:#/]*(?:id|ident(?:ifier)?|no\b|no\.|number|num\b|num\.|"
    r"reg\b|reg\.|registration|reg(?:istration)?\s*(?:no\.?|num(?:ber)?|id)|"
    r"code|in\b)",
    re.I,
)


def _is_tax_identifier(low: str, start: int, length: int) -> bool:
    """True when the matched tax/VAT/GST label introduces an identifier."""
    tail = low[start + length:start + length + 40]
    return bool(_TAX_IDENTIFIER_SUFFIX.match(tail))


def _tax(lines: Sequence[str]) -> Tuple[InvoiceField, InvoiceField]:
    amount_field: Optional[InvoiceField] = None
    rate_field: Optional[InvoiceField] = None
    for line in lines:
        low = line.lower()
        position = -1
        label_confidence = 0.0
        for label, confidence in _TAX_LABELS:
            found = low.find(label)
            if found != -1 and _is_word(low, found, len(label)):
                if _is_tax_identifier(low, found, len(label)):
                    # "VAT ID: ...", "Tax No: ...", "GST registration ...":
                    # the matched word names an identifier, not a tax amount.
                    continue
                position = found
                label_confidence = confidence
                break
        if position == -1:
            continue
        amount = _first_number_after(line, position)
        if amount is not None and amount_field is None:
            amount_field = InvoiceField(
                name="tax",
                value=round(amount, 2),
                confidence=min(0.9, label_confidence + 0.05),
                evidence=line.strip(),
                note="",
            )
        rate_match = _RATE.search(line, position)
        if rate_match is not None and rate_field is None:
            rate = parse_number(rate_match.group(1))
            if rate is not None:
                rate_field = InvoiceField(
                    name="tax_rate",
                    value=rate,
                    confidence=0.85,
                    evidence=line.strip(),
                    note="percentage shown on the document",
                )
        if amount_field is not None and rate_field is not None:
            break

    if amount_field is None:
        amount_field = _missing(
            "tax",
            "no tax amount found; it was not derived from the total or a rate",
        )
    if rate_field is None:
        rate_field = _missing("tax_rate", "no percentage rate found")
    return amount_field, rate_field


# --------------------------------------------------------------------------- #
# Line items
# --------------------------------------------------------------------------- #

_ITEM_HEADER_HINTS = (
    "description",
    "item",
    "product",
    "service",
    "qty",
    "quantity",
    "unit price",
    "unit cost",
    "price",
    "amount",
    "hours",
)
_STOP_HINTS = (
    "subtotal",
    "sub-total",
    "sub total",
    "total",
    "tax",
    "vat",
    "gst",
    "amount due",
    "balance due",
    "discount",
)
_SKIP_ROW_HINTS = _STOP_HINTS + ("invoice", "date", "ref", "number")

# A native-PDF table can expose every column heading as its own text line
# (``DESCRIPTION`` / ``QTY`` / ``UNIT`` / ``AMOUNT``).  Those lines are not a
# single table header line, so the single-line rule above cannot see them.
_COLUMN_HEADER_ROLES = {
    "description": "description",
    "item": "description",
    "item description": "description",
    "product": "description",
    "service": "description",
    "particulars": "description",
    "qty": "qty",
    "quantity": "qty",
    "hours": "qty",
    "unit": "unit",
    "unit price": "unit",
    "unit cost": "unit",
    "price": "unit",
    "rate": "unit",
    "amount": "amount",
    "line amount": "amount",
    "line total": "amount",
}
_PLAIN_QUANTITY_RE = re.compile(r"^\d+(?:\.\d+)?$")
_ROW_RECONCILIATION_TOLERANCE = 0.011


def _column_header_role(line: str) -> Optional[str]:
    """Role of a pure column-heading line, or ``None`` for data lines."""
    label = re.sub(r"\s+", " ", line.strip().lower()).strip(".:")
    return _COLUMN_HEADER_ROLES.get(label)


def _split_column_header(
    lines: Sequence[str], start: int
) -> Optional[Tuple[int, List[str]]]:
    """Find three column labels after a standalone description heading.

    Preconditions: ``lines[start]`` is the description heading.  Postconditions:
    the returned index is the last heading line and the returned roles are
    exactly ``qty``, ``unit`` and ``amount`` in the order printed, or ``None``
    when the lines do not form such a header.
    """
    if _column_header_role(lines[start]) != "description":
        return None
    roles: List[str] = []
    index = start + 1
    last = start
    while index < len(lines) and len(roles) < 3:
        if not lines[index].strip():
            index += 1
            continue
        role = _column_header_role(lines[index])
        if role is None or role == "description":
            return None
        roles.append(role)
        last = index
        index += 1
    if sorted(roles) != ["amount", "qty", "unit"]:
        return None
    return last, roles


def _validated_split_rows(
    lines: Sequence[str], header_end: int, roles: Sequence[str]
) -> Optional[Tuple[int, bool]]:
    """Count rows whose quantity x unit price reconciles with the row amount.

    Preconditions: the lines after ``header_end`` are data cells in ``roles``
    order until a totals label.  Postconditions: returns ``(count, matched
    subtotal)`` only when *every* row group is complete, each row's arithmetic
    reconciles within one cent, and (when a single printed subtotal exists) the
    row amounts sum to it.  Any missing or inconsistent cell returns ``None``:
    the caller must then leave the count unknown instead of guessing.
    """
    body: List[str] = []
    for following in lines[header_end + 1:]:
        if not following.strip():
            continue
        if any(stop in following.lower() for stop in _STOP_HINTS):
            break
        body.append(following.strip())
    if not body or len(body) % 4 != 0:
        return None

    count = 0
    total = 0.0
    for offset in range(0, len(body), 4):
        description = body[offset]
        cells = body[offset + 1:offset + 4]
        if (
            not re.search(r"[A-Za-z]", description)
            or _looks_like_amount_line(description)
            or _column_header_role(description) is not None
        ):
            return None
        row: Dict[str, float] = {}
        for role, raw in zip(roles, cells):
            if role == "qty":
                if not _PLAIN_QUANTITY_RE.match(raw):
                    return None
                row["qty"] = float(raw)
                continue
            if not _looks_like_amount_line(raw):
                return None
            matches = _amount_matches(raw)
            if len(matches) != 1:
                return None
            row[role] = matches[0][0]
        if abs(row["qty"] * row["unit"] - row["amount"]) > _ROW_RECONCILIATION_TOLERANCE:
            return None
        total += row["amount"]
        count += 1

    subtotal: Optional[float] = None
    for line in lines[header_end + 1:]:
        low = line.lower()
        if "subtotal" in low or "sub total" in low or "sub-total" in low:
            matches = _amount_matches(line)
            if len(matches) == 1:
                subtotal = matches[0][0]
            break
    matched_subtotal = subtotal is not None and abs(total - subtotal) <= _ROW_RECONCILIATION_TOLERANCE
    if subtotal is not None and not matched_subtotal:
        return None
    return count, matched_subtotal


def _line_items(lines: Sequence[str]) -> InvoiceField:
    for index, line in enumerate(lines):
        low = line.lower()
        header_hits = sum(1 for hint in _ITEM_HEADER_HINTS if hint in low)
        if header_hits < 2:
            continue
        count = 0
        for following in lines[index + 1:]:
            following_low = following.lower()
            if not following.strip():
                continue
            if any(stop in following_low for stop in _STOP_HINTS):
                break
            if not re.search(r"[A-Za-z]", following):
                continue
            if len(_amount_matches(following)) >= 1:
                count += 1
        return InvoiceField(
            name="line_items",
            value=count,
            confidence=0.8,
            evidence=line.strip(),
            note=f"counted non-empty rows after the item header at line {index + 1}",
        )

    for index, line in enumerate(lines):
        if _column_header_role(line) != "description":
            continue
        header = _split_column_header(lines, index)
        if header is None:
            continue
        header_end, roles = header
        parsed = _validated_split_rows(lines, header_end, roles)
        if parsed is None:
            return _missing(
                "line_items",
                "split column header found but the item rows could not be validated",
            )
        count, matched_subtotal = parsed
        heading = " | ".join(
            item.strip() for item in lines[index:header_end + 1] if item.strip()
        )
        note = "counted rows whose quantity x unit price reconciled with the row amount"
        if matched_subtotal:
            note += " and with the printed subtotal"
        return InvoiceField(
            name="line_items",
            value=count,
            confidence=0.85 if matched_subtotal else 0.75,
            evidence=heading,
            note=note,
        )

    fallback = 0
    for line in lines:
        low = line.lower()
        if any(stop in low for stop in _SKIP_ROW_HINTS):
            continue
        if not re.search(r"[A-Za-z]", line):
            continue
        if len(_amount_matches(line)) >= 2:
            fallback += 1
    if fallback:
        return InvoiceField(
            name="line_items",
            value=fallback,
            confidence=0.35,
            evidence="counted lines with a label and at least two amounts",
            note="no item table header was found; this count is a rough estimate",
        )
    return _missing("line_items", "no item rows could be counted")
