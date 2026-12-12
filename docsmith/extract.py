"""Dependency-free text extraction.

Supported inputs
----------------
==============================  ===============================================
Suffix                          How it is read
==============================  ===============================================
``.txt .text .md .markdown``    plain text; UTF-8/UTF-16, cp1252 as a fallback
``.log``                        plain text
``.json``                       flattened to ``path.to.value = value`` lines
``.csv .tsv``                   raw text (use :mod:`docsmith.tables` for rows)
``.docx .docm``                 WordprocessingML via ``zipfile`` + ``ElementTree``
``.pdf``                        best-effort: Flate-compressed streams and simple
                                text-showing operators, no font mapping
==============================  ===============================================

Anything else raises :class:`UnsupportedFormatError`. PDFs that contain no text
layer (scanned images, text drawn as outlines, encrypted files) raise
:class:`UnsupportedPdfError`. There is **no OCR** anywhere in this package.

The PDF reader is deliberately small. It decompresses ``FlateDecode`` streams
with :mod:`zlib`, walks the content stream for literal/hex strings shown by
``Tj``, ``TJ``, ``'`` and ``"``, and joins them with line breaks on text-position
operators. It does not parse fonts, ``/ToUnicode`` maps, or page geometry, so
output is approximate: ligatures, non-ASCII text and column order may be wrong.
That limitation is stated in the README and advertised in the error messages.
"""

from __future__ import annotations

import io
import json
import re
import zipfile
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from xml.etree import ElementTree

__all__ = [
    "Extraction",
    "ExtractionError",
    "UnsupportedFormatError",
    "UnsupportedPdfError",
    "extract_text",
    "extract_bytes",
]


class ExtractionError(Exception):
    """Base class for every recoverable extraction failure."""


class UnsupportedFormatError(ExtractionError):
    """The file type is not supported (or the file is not what it claims to be)."""


class UnsupportedPdfError(ExtractionError):
    """The PDF cannot be turned into text by this package.

    Raised for encrypted PDFs, for PDFs with no content streams, and for PDFs
    whose text layer is missing (the usual case for scanned documents).
    """


PLAIN_SUFFIXES = frozenset({".txt", ".text", ".md", ".markdown", ".log", ".rst"})


@dataclass
class Extraction:
    """The result of :func:`extract_text`.

    Attributes:
        path: The file that was read (empty string when bytes were passed).
        suffix: Normalised lower-case suffix, e.g. ``".docx"``.
        format: Human-readable format name, e.g. ``"docx"``.
        text: Extracted text, newline separated.
        pages: Page count for PDFs, ``None`` when the format has no fixed pages.
        warnings: Plain-English caveats the caller should surface.
        meta: Extra facts about the read (encoding, stream counts, ...).
    """

    path: str
    suffix: str
    format: str
    text: str
    pages: Optional[int] = None
    warnings: List[str] = field(default_factory=list)
    meta: Dict[str, Any] = field(default_factory=dict)

    @property
    def char_count(self) -> int:
        return len(self.text)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "path": self.path,
            "suffix": self.suffix,
            "format": self.format,
            "chars": self.char_count,
            "pages": self.pages,
            "warnings": list(self.warnings),
            "meta": dict(self.meta),
            "text": self.text,
        }


# --------------------------------------------------------------------------- #
# Public API
# --------------------------------------------------------------------------- #


def extract_text(path: Any, pdf_engine: str = "native") -> Extraction:
    """Extract text from ``path``.

    Args:
        path: File to read.
        pdf_engine: ``"native"`` (default, stdlib only) or ``"pypdf"`` (requires
            ``pip install 'docsmith[pdf]'``).

    Raises:
        FileNotFoundError: the path does not exist.
        IsADirectoryError: the path is a directory.
        UnsupportedFormatError: the file type is not supported.
        UnsupportedPdfError: the PDF has no usable text layer.
        ExtractionError: the file is corrupt (bad JSON, bad DOCX container, ...).
    """
    target = Path(path)
    data = target.read_bytes()
    result = extract_bytes(data, target.suffix, pdf_engine=pdf_engine)
    result.path = str(target)
    return result


def extract_bytes(data: bytes, suffix: str, pdf_engine: str = "native") -> Extraction:
    """Extract text from in-memory ``data`` as if it had ``suffix``.

    When ``suffix`` is unknown the first bytes are sniffed so a wrongly named
    PDF or DOCX is still handled.
    """
    normalised = suffix.lower() if suffix else ""
    if normalised not in _DISPATCH:
        normalised = _sniff_suffix(data)
        if normalised is None:
            supported = ", ".join(sorted(_DISPATCH))
            raise UnsupportedFormatError(
                f"Unsupported file type {suffix!r}. Supported suffixes: {supported}. "
                "Convert the file to text first, or use the hosted API for other formats."
            )
        result = _dispatch(normalised, data, pdf_engine)
        result.warnings.insert(0, f"Unknown suffix {suffix!r}; sniffed content as {normalised}.")
        result.suffix = normalised
        return result
    return _dispatch(normalised, data, pdf_engine)


def _dispatch(normalised: str, data: bytes, pdf_engine: str) -> Extraction:
    if normalised == ".pdf" and pdf_engine == "pypdf":
        return _extract_pdf_with_pypdf(data)
    if normalised == ".pdf" and pdf_engine != "native":
        raise UnsupportedFormatError(
            f"Unknown pdf_engine {pdf_engine!r}; use 'native' or 'pypdf'."
        )
    return _DISPATCH[normalised](data)


# --------------------------------------------------------------------------- #
# Dispatch
# --------------------------------------------------------------------------- #


def _extract_plain(data: bytes, suffix: str = ".txt") -> Extraction:
    text, encoding, warnings = _decode_text(data)
    return Extraction(
        path="",
        suffix=suffix,
        format=suffix.lstrip("."),
        text=_clean_text(text),
        warnings=warnings,
        meta={"encoding": encoding},
    )


def _extract_delimited(data: bytes, suffix: str) -> Extraction:
    text, encoding, warnings = _decode_text(data)
    warnings = list(warnings)
    warnings.append(
        "Delimited files are returned as raw text here; use `docsmith tables` "
        "for normalized rows and column statistics."
    )
    return Extraction(
        path="",
        suffix=suffix,
        format="delimited",
        text=_clean_text(text),
        warnings=warnings,
        meta={"encoding": encoding},
    )


def _extract_json(data: bytes) -> Extraction:
    text, encoding, warnings = _decode_text(data)
    try:
        value = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ExtractionError(f"Not valid JSON: {exc.msg} (line {exc.lineno}, column {exc.colno})") from exc
    lines: List[str] = []
    _flatten_json(value, "", lines)
    warnings = list(warnings)
    if not lines:
        warnings.append("JSON document is empty; no values to extract.")
    return Extraction(
        path="",
        suffix=".json",
        format="json",
        text="\n".join(lines),
        warnings=warnings,
        meta={"encoding": encoding, "values": len(lines), "root_type": type(value).__name__},
    )


def _extract_docx(data: bytes, suffix: str = ".docx") -> Extraction:
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise ExtractionError("Not a valid DOCX container (expected a ZIP archive).") from exc

    names = set(archive.namelist())
    if "word/document.xml" not in names:
        raise UnsupportedFormatError(
            "ZIP archive has no word/document.xml, so it is not a DOCX file. "
            "Legacy .doc files are not supported and there is no OCR for pictures."
        )

    try:
        root = ElementTree.fromstring(archive.read("word/document.xml"))
    except ElementTree.ParseError as exc:
        raise ExtractionError(f"word/document.xml is not valid XML: {exc}") from exc

    lines: List[str] = []
    table_count = 0
    body = root.find(_w("body"))
    if body is not None:
        for block in body:
            if block.tag == _w("p"):
                lines.append(_paragraph_text(block))
            elif block.tag == _w("tbl"):
                table_count += 1
                for row in _table_rows(block):
                    lines.append("\t".join(row))
                lines.append("")

    text = _clean_text("\n".join(lines))
    warnings: List[str] = []
    meta: Dict[str, Any] = {"tables": table_count}
    meta.update(_docx_properties(archive))
    if not text:
        warnings.append("DOCX contains no paragraph text (it may contain only drawings or images).")
    return Extraction(
        path="",
        suffix=suffix,
        format="docx",
        text=text,
        warnings=warnings,
        meta=meta,
    )


def _extract_pdf(data: bytes) -> Extraction:
    if b"%PDF-" not in data[:1024]:
        raise UnsupportedFormatError("File does not start with a %PDF- header, so it is not a PDF.")

    if b"/Encrypt" in data:
        raise UnsupportedPdfError(
            "PDF is encrypted. This package does not decrypt or crack PDF passwords. "
            "Decrypt it first (qpdf --decrypt, or pypdf with the password), use a PDF "
            "library, or send it to the hosted API."
        )

    pages = len(re.findall(rb"/Type\s*/Page(?![A-Za-z])", data))
    chunks = _pdf_stream_chunks(data)
    if not chunks:
        raise UnsupportedPdfError(
            "PDF has no content streams, so there is no text to extract. "
            "Use the hosted API or a full PDF library."
        )

    warnings: List[str] = []
    skipped: List[str] = []
    texts: List[str] = []
    decoded = 0
    for header, payload in chunks:
        if _stream_is_not_text(header):
            continue
        decoded_bytes = _decode_pdf_stream(header, payload, skipped)
        if decoded_bytes is None:
            continue
        decoded += 1
        if not _looks_like_text_content(decoded_bytes):
            continue
        extracted = _content_stream_text(decoded_bytes)
        if extracted.strip():
            texts.append(extracted)

    if skipped:
        warnings.append(
            "Some PDF streams were skipped (unsupported encodings): "
            + "; ".join(sorted(set(skipped)))
            + "."
        )

    if not texts:
        raise UnsupportedPdfError(
            "PDF has no extractable text layer: no text-showing operators were found "
            "in any decoded content stream. This is typical for scanned/image-only "
            "PDFs and for text drawn as vector outlines. docsmith does no OCR. "
            "Options: run OCR yourself (e.g. OCRmyPDF/Tesseract) and pass the text, "
            "install pypdf, or use the hosted API."
        )

    text = _clean_text("\n".join(texts))
    return Extraction(
        path="",
        suffix=".pdf",
        format="pdf",
        text=text,
        pages=pages or None,
        warnings=warnings,
        meta={
            "engine": "native (no font mapping, no layout reconstruction)",
            "streams": len(chunks),
            "streams_decoded": decoded,
            "pages_approximate": True,
        },
    )


def _extract_pdf_with_pypdf(data: bytes) -> Extraction:
    """Optional PDF reader used only when ``pdf_engine="pypdf"`` is requested."""
    try:
        import pypdf
        from pypdf import PdfReader
    except ModuleNotFoundError as exc:
        raise ExtractionError(
            "pdf_engine='pypdf' needs the optional dependency pypdf. Install it with "
            "`pip install 'docsmith[pdf]'`, or use the default native engine."
        ) from exc

    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            try:
                unlocked = reader.decrypt("")
            except Exception:  # noqa: BLE001 - pypdf raises several exception types
                unlocked = 0
            if not unlocked:
                raise UnsupportedPdfError(
                    "PDF is encrypted and the empty password did not unlock it. "
                    "Decrypt it first, or use the hosted API."
                )
        texts = [page.extract_text() or "" for page in reader.pages]
        page_count = len(reader.pages)
    except UnsupportedPdfError:
        raise
    except Exception as exc:  # noqa: BLE001 - any parser failure is an extraction failure
        raise ExtractionError(f"pypdf could not read this PDF: {exc}") from exc

    text = _clean_text("\n".join(texts))
    if not text:
        raise UnsupportedPdfError(
            "PDF has no extractable text layer (pypdf found no text). docsmith does "
            "no OCR; run OCR first or use the hosted API."
        )

    version = getattr(pypdf, "__version__", "unknown")
    return Extraction(
        path="",
        suffix=".pdf",
        format="pdf",
        text=text,
        pages=page_count,
        warnings=["Text was read with pypdf; layout is still not reconstructed."],
        meta={"engine": f"pypdf {version}"},
    )


_DISPATCH = {suffix: (lambda data, s=suffix: _extract_plain(data, s)) for suffix in PLAIN_SUFFIXES}
_DISPATCH.update(
    {
        ".json": _extract_json,
        ".csv": lambda data: _extract_delimited(data, ".csv"),
        ".tsv": lambda data: _extract_delimited(data, ".tsv"),
        ".docx": _extract_docx,
        ".docm": lambda data: _extract_docx(data, ".docm"),
        ".pdf": _extract_pdf,
    }
)


def _sniff_suffix(data: bytes) -> Optional[str]:
    if b"%PDF-" in data[:1024]:
        return ".pdf"
    if data[:2] == b"PK" and b"word/document.xml" in data[:4096]:
        return ".docx"
    return None


# --------------------------------------------------------------------------- #
# Shared helpers
# --------------------------------------------------------------------------- #


def _decode_text(data: bytes) -> Tuple[str, str, List[str]]:
    """Decode ``data`` and report the encoding that was used."""
    warnings: List[str] = []
    if data.startswith(b"\xff\xfe") or data.startswith(b"\xfe\xff"):
        text = data.decode("utf-16", errors="replace")
        return text, "utf-16", warnings
    try:
        return data.decode("utf-8-sig"), "utf-8", warnings
    except UnicodeDecodeError:
        pass
    text = data.decode("cp1252", errors="replace")
    warnings.append(
        "File is not valid UTF-8; decoded as cp1252, so some characters may be garbled."
    )
    return text, "cp1252", warnings


def _clean_text(text: str) -> str:
    """Normalise newlines, strip trailing spaces, collapse 3+ blank lines."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = [line.rstrip() for line in text.split("\n")]
    output: List[str] = []
    blank_run = 0
    for line in lines:
        if not line.strip():
            blank_run += 1
            if blank_run > 1:
                continue
        else:
            blank_run = 0
        output.append(line)
    return "\n".join(output).strip("\n")


# --------------------------------------------------------------------------- #
# JSON flattening
# --------------------------------------------------------------------------- #


def _flatten_json(value: Any, prefix: str, out: List[str]) -> None:
    if isinstance(value, dict):
        for key, child in value.items():
            path = f"{prefix}.{key}" if prefix else str(key)
            _flatten_json(child, path, out)
    elif isinstance(value, list):
        for index, child in enumerate(value):
            _flatten_json(child, f"{prefix}[{index}]", out)
    elif value is None:
        out.append(f"{prefix} = null")
    elif isinstance(value, bool):
        out.append(f"{prefix} = {'true' if value else 'false'}")
    else:
        out.append(f"{prefix} = {value}")


# --------------------------------------------------------------------------- #
# DOCX helpers
# --------------------------------------------------------------------------- #

_WORD_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_CORE_NS = {
    "cp": "http://schemas.openxmlformats.org/package/2006/metadata/core-properties",
    "dc": "http://purl.org/dc/elements/1.1/",
}


def _w(tag: str) -> str:
    return f"{{{_WORD_NS}}}{tag}"


def _paragraph_text(paragraph: ElementTree.Element) -> str:
    parts: List[str] = []
    for node in paragraph.iter():
        if node.tag == _w("t"):
            if node.text:
                parts.append(node.text)
        elif node.tag == _w("tab"):
            parts.append("\t")
        elif node.tag in (_w("br"), _w("cr")):
            parts.append("\n")
    return "".join(parts)


def _table_rows(table: ElementTree.Element) -> List[List[str]]:
    rows: List[List[str]] = []
    for row in table.findall(_w("tr")):
        cells: List[str] = []
        for cell in row.findall(_w("tc")):
            paragraphs = [_paragraph_text(p) for p in cell.findall(_w("p"))]
            cells.append(" ".join(part for part in paragraphs if part).strip())
        rows.append(cells)
    return rows


def _docx_properties(archive: zipfile.ZipFile) -> Dict[str, Any]:
    meta: Dict[str, Any] = {}
    if "docProps/core.xml" not in archive.namelist():
        return meta
    try:
        root = ElementTree.fromstring(archive.read("docProps/core.xml"))
    except (ElementTree.ParseError, KeyError):
        return meta
    for key, tag in (("title", "dc:title"), ("author", "dc:creator")):
        node = root.find(tag, _CORE_NS)
        if node is not None and node.text:
            meta[key] = node.text
    return meta


# --------------------------------------------------------------------------- #
# PDF helpers
# --------------------------------------------------------------------------- #

_STREAM_START = re.compile(rb"(?<!end)stream\r?\n")
_PDF_LENGTH = re.compile(rb"/Length\s+(\d+)\b")
_PDF_WHITESPACE = re.compile(rb"\s+")
_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_HEX_STRING = re.compile(r"^[0-9A-Fa-f]+$")

_NON_TEXT_MARKERS = (
    b"/Subtype/Image",
    b"/Subtype/XML",
    b"/Subtype/Link",
    b"/Type/ObjStm",
    b"/Type/XRef",
    b"/Type/Metadata",
    b"/Type/Font",
    b"/Type/FontDescriptor",
    b"/DCTDecode",
    b"/JPXDecode",
    b"/CCITTFaxDecode",
    b"/JBIG2Decode",
)


def _pdf_stream_chunks(data: bytes) -> List[Tuple[bytes, bytes]]:
    """Return ``(dictionary_bytes_of_this_object, stream_payload)`` pairs."""
    chunks: List[Tuple[bytes, bytes]] = []
    position = 0
    while True:
        match = _STREAM_START.search(data, position)
        if match is None:
            break
        window_start = max(0, match.start() - 2000)
        object_start = data.rfind(b" obj", window_start, match.start())
        header = data[object_start + 4: match.start()] if object_start != -1 else data[window_start: match.start()]
        payload_start = match.end()
        length_match = _PDF_LENGTH.search(header)
        if length_match is not None:
            length = int(length_match.group(1))
            if length > 0 and payload_start + length <= len(data):
                chunks.append((header, data[payload_start: payload_start + length]))
                position = payload_start + length
                continue
        end = data.find(b"endstream", payload_start)
        if end == -1:
            chunks.append((header, data[payload_start:]))
            break
        payload = data[payload_start:end]
        chunks.append((header, payload.rstrip(b"\r\n")))
        position = end + len(b"endstream")
    return chunks


def _stream_is_not_text(header: bytes) -> bool:
    compact = _PDF_WHITESPACE.sub(b"", header)
    return any(marker in compact for marker in _NON_TEXT_MARKERS)


def _decode_pdf_stream(header: bytes, payload: bytes, skipped: List[str]) -> Optional[bytes]:
    compact = _PDF_WHITESPACE.sub(b"", header)
    if b"/FlateDecode" in compact:
        inflated = _inflate(payload)
        if inflated is None:
            skipped.append("FlateDecode stream failed to decompress")
            return None
        return inflated
    if b"/Filter" in compact:
        skipped.append("stream uses an unsupported filter")
        return None
    return payload


def _inflate(payload: bytes) -> Optional[bytes]:
    """Decompress zlib data, tolerating truncated or trailing bytes."""
    for candidate in (payload, payload.rstrip(b"\r\n")):
        if not candidate:
            continue
        try:
            return zlib.decompress(candidate)
        except zlib.error:
            pass
        try:
            decompressor = zlib.decompressobj()
            output = decompressor.decompress(candidate) + decompressor.flush()
        except zlib.error:
            continue
        if output:
            return output
    return None


def _looks_like_text_content(content: bytes) -> bool:
    """Cheap filter: only content streams that can show text are parsed."""
    return b"BT" in content or b"Tj" in content or b"TJ" in content


def _content_stream_text(content: bytes) -> str:
    """Pull literal and hex strings out of a PDF content stream."""
    text = content.decode("latin-1", errors="replace")
    parts: List[str] = []
    index = 0
    size = len(text)
    while index < size:
        char = text[index]
        if char == "(":
            value, index = _read_literal_string(text, index)
            parts.append(value)
        elif char == "[":
            end = _find_array_end(text, index)
            if end == -1:
                break
            parts.append(_array_strings(text[index + 1: end]))
            index = end + 1
        elif char == "<" and text[index: index + 2] != "<<":
            end = text.find(">", index + 1)
            if end == -1:
                break
            parts.append(_hex_string(text[index + 1: end]))
            index = end + 1
        elif char == "%":
            newline = text.find("\n", index)
            index = size if newline == -1 else newline + 1
        elif char.isalpha() or char in "*'\"":
            match = re.match(r"[A-Za-z*'\"]+", text[index:])
            if match is None:
                index += 1
                continue
            token = match.group(0)
            index += len(token)
            if token in ("Td", "TD", "T*", "ET", '"', "'"):
                parts.append("\n")
        else:
            index += 1
    return _clean_pdf_text("".join(parts))


def _read_literal_string(text: str, start: int) -> Tuple[str, int]:
    """Read a PDF literal string ``(...)`` starting at ``start``."""
    output: List[str] = []
    depth = 1
    index = start + 1
    simple_escapes = {
        "n": "\n",
        "r": "\r",
        "t": "\t",
        "b": "\b",
        "f": "\f",
        "(": "(",
        ")": ")",
        "\\": "\\",
    }
    while index < len(text):
        char = text[index]
        if char == "\\":
            index += 1
            if index >= len(text):
                break
            escaped = text[index]
            if escaped in simple_escapes:
                output.append(simple_escapes[escaped])
                index += 1
            elif escaped in "01234567":
                digits = ""
                while index < len(text) and text[index] in "01234567" and len(digits) < 3:
                    digits += text[index]
                    index += 1
                output.append(chr(int(digits, 8)))
            elif escaped in "\r\n":
                if escaped == "\r" and index + 1 < len(text) and text[index + 1] == "\n":
                    index += 1
                index += 1
            else:
                output.append(escaped)
                index += 1
        elif char == "(":
            depth += 1
            output.append(char)
            index += 1
        elif char == ")":
            depth -= 1
            if depth == 0:
                return "".join(output), index + 1
            output.append(char)
            index += 1
        else:
            output.append(char)
            index += 1
    return "".join(output), index


def _find_array_end(text: str, start: int) -> int:
    depth = 1
    index = start + 1
    while index < len(text):
        char = text[index]
        if char == "(":
            _, index = _read_literal_string(text, index)
            continue
        if char == "[":
            depth += 1
        elif char == "]":
            depth -= 1
            if depth == 0:
                return index
        index += 1
    return -1


def _array_strings(array: str) -> str:
    parts: List[str] = []
    index = 0
    while index < len(array):
        if array[index] == "(":
            value, index = _read_literal_string(array, index)
            parts.append(value)
        else:
            index += 1
    return "".join(parts)


def _hex_string(raw: str) -> str:
    digits = re.sub(r"\s+", "", raw)
    if not digits or len(digits) % 2 or not _HEX_STRING.match(digits):
        return ""
    return bytes.fromhex(digits).decode("latin-1", errors="replace")


def _clean_pdf_text(raw: str) -> str:
    raw = _CONTROL_CHARS.sub("", raw)
    lines = [line.strip() for line in raw.replace("\r\n", "\n").replace("\r", "\n").split("\n")]
    output: List[str] = []
    blank_run = 0
    for line in lines:
        if not line:
            blank_run += 1
            if blank_run > 1:
                continue
        else:
            blank_run = 0
        output.append(line)
    return "\n".join(output).strip()
