"""Delimited-table parsing, normalization and column statistics.

What "normalize" means here, exactly:

* sniff the delimiter (``,``, tab, ``;`` or ``|``) unless one is given;
* strip a UTF-8 BOM, trim every cell and collapse internal whitespace runs;
* turn empty cells into ``None``;
* deduplicate header names (``name``, ``name_2``, ``name_3``) and replace empty
  headers with ``column_1``, ``column_2``, ...;
* pad or truncate ragged rows to the header width and record a warning;
* drop columns that are completely empty;
* coerce a column to numbers when all of its non-empty values parse; a column
  that is *mostly* numeric is kept as text and reported instead of silently
  dropping the odd cell;
* report per-column statistics (kind, nulls, unique values, min/max/sum/mean).

Ambiguous decimal formats are left as text on purpose: ``1.234,56`` could mean
one-thousand-two-hundred-thirty-four in ``de_DE`` but is not valid in ``en_US``,
and guessing would silently corrupt financial data. Those cells stay strings and
the column is reported as ``mixed``.
"""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

__all__ = [
    "ColumnStats",
    "Table",
    "infer_header_width",
    "load_table",
    "normalize",
    "parse_number",
    "parse_table",
    "sniff_delimiter",
]

CANDIDATE_DELIMITERS: Tuple[str, ...] = (",", "\t", ";", "|")
_WHITESPACE_RUN = re.compile(r"\s+")
_CURRENCY_SYMBOLS = "$€£₩¥"
_NUMBER = re.compile(r"^[+-]?(?:\d+(?:\.\d*)?|\.\d+)$")


@dataclass
class ColumnStats:
    """What the normalizer learned about one column."""

    name: str
    kind: str  # "numeric", "text", "mixed" or "empty"
    non_empty: int
    nulls: int
    unique: int
    min: Optional[float] = None
    max: Optional[float] = None
    sum: Optional[float] = None
    mean: Optional[float] = None
    unparsed: int = 0
    sample: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "kind": self.kind,
            "non_empty": self.non_empty,
            "nulls": self.nulls,
            "unique": self.unique,
            "min": self.min,
            "max": self.max,
            "sum": self.sum,
            "mean": self.mean,
            "unparsed": self.unparsed,
            "sample": list(self.sample),
        }


@dataclass
class Table:
    """A normalized table: header, rows and per-column statistics."""

    header: List[str]
    rows: List[List[Any]]
    stats: List[ColumnStats]
    delimiter: str
    warnings: List[str] = field(default_factory=list)
    source: str = ""

    @property
    def row_count(self) -> int:
        return len(self.rows)

    @property
    def column_count(self) -> int:
        return len(self.header)

    def to_dicts(self) -> List[Dict[str, Any]]:
        """Rows as dictionaries, one per data row."""
        return [dict(zip(self.header, row)) for row in self.rows]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "source": self.source,
            "delimiter": self.delimiter,
            "row_count": self.row_count,
            "column_count": self.column_count,
            "header": list(self.header),
            "rows": self.rows,
            "stats": [stat.to_dict() for stat in self.stats],
            "warnings": list(self.warnings),
        }


# --------------------------------------------------------------------------- #
# Public API
# --------------------------------------------------------------------------- #


def load_table(path: Any, delimiter: Optional[str] = None, has_header: bool = True) -> Table:
    """Read ``path`` as a delimited text file and normalize it."""
    text = Path(path).read_text(encoding="utf-8-sig", errors="replace")
    table = parse_table(text, delimiter=delimiter, has_header=has_header)
    table.source = str(path)
    return table


def parse_table(text: str, delimiter: Optional[str] = None, has_header: bool = True) -> Table:
    """Parse delimited ``text`` and normalize it."""
    text = text.lstrip("\ufeff")
    if not text.strip():
        raise ValueError("The input is empty; nothing to parse.")
    chosen = delimiter if delimiter is not None else sniff_delimiter(text)
    reader = csv.reader(io.StringIO(text), delimiter=chosen)
    try:
        raw_rows = [row for row in reader]
    except csv.Error as exc:
        raise ValueError(f"Could not parse the delimited text: {exc}") from exc

    raw_rows = [row for row in raw_rows if any(cell.strip() for cell in row)]
    if not raw_rows:
        raise ValueError("The input has no rows with content.")

    if has_header:
        header = list(raw_rows[0])
        data_rows = raw_rows[1:]
    else:
        width = infer_header_width(raw_rows)
        header = [f"column_{index + 1}" for index in range(width)]
        data_rows = raw_rows

    return normalize(header, data_rows, delimiter=chosen)


def sniff_delimiter(sample: str) -> str:
    """Pick the most likely delimiter from the first few non-empty lines.

    Args:
        sample: The raw text (only the first ~30 lines are inspected).

    Returns:
        One of ``","``, ``"\t"``, ``";"`` or ``"|"``. Defaults to ``","`` when
        no candidate appears at all.
    """
    lines = [line for line in sample.splitlines() if line.strip()][:30]
    if not lines:
        return ","

    best = ","
    best_score = -1.0
    for candidate in CANDIDATE_DELIMITERS:
        counts = [line.count(candidate) for line in lines]
        nonzero = [count for count in counts if count > 0]
        if not nonzero:
            continue
        mode = max(set(nonzero), key=nonzero.count)
        coverage = len(nonzero) / len(lines)
        consistency = nonzero.count(mode) / len(nonzero)
        score = coverage * consistency + min(mode, 8) * 0.01
        if score > best_score:
            best_score = score
            best = candidate
    return best


def infer_header_width(rows: Iterable[Sequence[str]]) -> int:
    """Width of the widest row; used when there is no header row."""
    return max((len(row) for row in rows), default=0)


def normalize(
    header: Sequence[Any],
    rows: Sequence[Sequence[str]],
    delimiter: str = ",",
) -> Table:
    """Normalize already-split ``header``/``rows`` into a :class:`Table`."""
    warnings: List[str] = []
    names = _unique_headers(header)
    width = len(names)

    cleaned_rows: List[List[Optional[str]]] = []
    ragged = 0
    for row in rows:
        cells = [_normalize_cell(cell) for cell in row]
        if len(cells) < width:
            ragged += 1
            cells.extend([None] * (width - len(cells)))
        elif len(cells) > width:
            ragged += 1
            cells = cells[:width]
        if any(cell is not None for cell in cells):
            cleaned_rows.append(cells)

    if ragged:
        warnings.append(f"{ragged} row(s) did not match the header width; padded or truncated.")

    names, cleaned_rows = _drop_empty_columns(names, cleaned_rows, warnings)
    if not names:
        raise ValueError("Every column is empty; nothing to normalize.")

    stats: List[ColumnStats] = []
    final_rows: List[List[Any]] = [[] for _ in cleaned_rows]
    for column_index, name in enumerate(names):
        values = [row[column_index] for row in cleaned_rows]
        coerced, stat, note = _coerce_column(name, values)
        if note:
            warnings.append(note)
        stats.append(stat)
        for row_index, value in enumerate(coerced):
            final_rows[row_index].append(value)

    return Table(
        header=names,
        rows=final_rows,
        stats=stats,
        delimiter=delimiter,
        warnings=warnings,
    )


# --------------------------------------------------------------------------- #
# Normalization helpers
# --------------------------------------------------------------------------- #


def _normalize_cell(cell: Any) -> Optional[str]:
    if cell is None:
        return None
    text = _WHITESPACE_RUN.sub(" ", str(cell)).strip()
    return text or None


def _unique_headers(header: Sequence[Any]) -> List[str]:
    bases = [
        _WHITESPACE_RUN.sub(" ", str(raw or "")).strip() or f"column_{index + 1}"
        for index, raw in enumerate(header)
    ]
    # A generated suffix must not claim an existing column's name, even later in the file.
    reserved = {base.lower() for base in bases}
    names: List[str] = []
    seen: Dict[str, int] = {}
    for base in bases:
        key = base.lower()
        suffix = seen.get(key, 0) + 1
        if suffix > 1:
            while f"{key}_{suffix}" in reserved:
                suffix += 1
        seen[key] = suffix
        names.append(base if suffix == 1 else f"{base}_{suffix}")
    return names


def _drop_empty_columns(
    names: List[str],
    rows: List[List[Optional[str]]],
    warnings: List[str],
) -> Tuple[List[str], List[List[Optional[str]]]]:
    keep = [index for index in range(len(names)) if any(row[index] is not None for row in rows)]
    dropped = len(names) - len(keep)
    if dropped:
        warnings.append(f"Dropped {dropped} column(s) that were completely empty.")
    return [names[index] for index in keep], [[row[index] for index in keep] for row in rows]


def _coerce_column(
    name: str,
    values: Sequence[Optional[str]],
) -> Tuple[List[Any], ColumnStats, Optional[str]]:
    """Coerce one column to numbers when most of its values parse."""
    non_empty = [value for value in values if value is not None]
    sample = [str(value) for value in non_empty[:3]]
    unique = {str(value) for value in non_empty}

    if not non_empty:
        return (
            [None for _ in values],
            ColumnStats(name=name, kind="empty", non_empty=0, nulls=len(values), unique=0, sample=[]),
            None,
        )

    parsed = [(value, parse_number(value)) for value in non_empty]
    good = [(raw, number) for raw, number in parsed if number is not None]
    ratio = len(good) / len(non_empty)

    # Only coerce when every non-empty value parses. A column that is "mostly"
    # numeric is left as text and reported, because dropping the odd cell into
    # None would quietly destroy data.
    if ratio < 1.0:
        kind = "mixed" if ratio >= 0.5 else "text"
        note = None
        if ratio >= 0.9:
            note = (
                f"Column {name!r} is {ratio:.0%} numeric but "
                f"{len(non_empty) - len(good)} value(s) did not parse as numbers, "
                "so the column was kept as text."
            )
        elif ratio > 0.0:
            note = f"Column {name!r} is only {ratio:.0%} numeric; kept as text."
        stat = ColumnStats(
            name=name,
            kind=kind,
            non_empty=len(non_empty),
            nulls=len(values) - len(non_empty),
            unique=len(unique),
            unparsed=len(non_empty) - len(good),
            sample=sample,
        )
        return list(values), stat, note

    numbers = [number for _, number in good]
    mapping = {raw: number for raw, number in good}
    coerced: List[Any] = []
    for value in values:
        if value is None:
            coerced.append(None)
        else:
            number = mapping[value]
            coerced.append(int(number) if number.is_integer() else number)

    total = sum(numbers)
    stat = ColumnStats(
        name=name,
        kind="numeric",
        non_empty=len(non_empty),
        nulls=len(values) - len(non_empty),
        unique=len(unique),
        min=min(numbers),
        max=max(numbers),
        sum=total,
        mean=total / len(numbers),
        unparsed=len(non_empty) - len(good),
        sample=sample,
    )
    return coerced, stat, None


def parse_number(raw: str) -> Optional[float]:
    """Parse a cell as a number, or return ``None`` when honestly ambiguous.

    Handles ``$1,234.50``, ``(1,234.50)`` (negative), ``12%`` and a trailing
    minus. Returns ``None`` for ambiguous European decimals such as
    ``1.234,56`` instead of silently choosing one interpretation.
    """
    text = raw.strip()
    if not text:
        return None

    negative = False
    if text.startswith("(") and text.endswith(")"):
        negative = True
        text = text[1:-1].strip()

    if text.endswith("%"):
        text = text[:-1].strip()
    if text and text[0] in _CURRENCY_SYMBOLS:
        text = text[1:].strip()
    if text and text[-1] in _CURRENCY_SYMBOLS:
        text = text[:-1].strip()

    text = text.replace("\u00a0", " ").replace(" ", "")
    if not text:
        return None

    has_comma = "," in text
    has_dot = "." in text
    if has_comma and has_dot and text.rfind(",") > text.rfind("."):
        return None  # 1.234,56 - ambiguous, keep as text
    if has_dot and text.count(".") > 1:
        return None
    if has_comma:
        text = text.replace(",", "")
    if text.endswith("-"):
        negative = True
        text = text[:-1]
    if not _NUMBER.match(text):
        return None

    value = float(text)
    return -value if negative else value
