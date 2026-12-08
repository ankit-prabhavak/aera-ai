"""Text extraction. Each extractor returns Segments that keep page and section metadata so
chunks (and later, citations) can point at where text came from.

Documents are untrusted input. Extraction raises PermanentIngestionError for files that
will never succeed (corrupt, encrypted, no text) so the worker does not retry them.
"""

import csv
import io
import re
import unicodedata
from dataclasses import dataclass

import pymupdf
from docx import Document as DocxDocument
from docx.table import Table
from docx.text.paragraph import Paragraph

from app.core.config import Settings


class PermanentIngestionError(Exception):
    """The file cannot be ingested no matter how often it is retried."""


@dataclass(frozen=True)
class Segment:
    text: str
    page_number: int | None = None
    section_name: str | None = None


_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def normalize_text(text: str) -> str:
    text = unicodedata.normalize("NFC", text)
    text = _CONTROL.sub("", text)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"(?<=[a-z])-\n(?=[a-z])", "", text)  # re-join words hyphenated across lines
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"[ \t]{2,}", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _decode(data: bytes) -> str:
    return data.decode("utf-8-sig", errors="replace")


# Latin Extended-B and IPA (U+0180-U+02AF). Real prose in Latin-script languages uses these for at most a few
# percent of its letters (Romanian ș/ț, Vietnamese ơ/ư), but PDFs whose fonts have no usable Unicode mapping
# often extract as every other letter coming from here.
_SCRAMBLED_RANGE = re.compile("[\u0180-\u02af]")
_SCRAMBLED_LETTER_RATIO = 0.25
_MIN_LETTERS_TO_JUDGE = 20


def looks_scrambled(text: str) -> bool:
    """True when extracted text is dominated by glyphs that real prose does not use (a font-encoding failure)."""
    letters = sum(1 for ch in text if ch.isalpha())
    if letters < _MIN_LETTERS_TO_JUDGE:
        return False
    return len(_SCRAMBLED_RANGE.findall(text)) / letters > _SCRAMBLED_LETTER_RATIO


def extract_pdf(data: bytes, settings: Settings) -> tuple[list[Segment], int]:
    try:
        doc = pymupdf.open(stream=data, filetype="pdf")
    except Exception as exc:
        raise PermanentIngestionError("The PDF is corrupt or unreadable") from exc
    with doc:
        if doc.needs_pass:
            raise PermanentIngestionError("The PDF is password protected")
        if doc.page_count > settings.max_pdf_pages:
            raise PermanentIngestionError(f"The PDF has more than {settings.max_pdf_pages} pages")
        # Map each page to the nearest preceding outline entry, when the PDF has one.
        toc = [(title, page) for _level, title, page in doc.get_toc() if page >= 1]
        segments: list[Segment] = []
        for index in range(doc.page_count):
            page_no = index + 1
            text = normalize_text(doc[index].get_text("text"))
            if not text:
                continue
            section = next((t for t, p in reversed(toc) if p <= page_no), None)
            segments.append(Segment(text=text, page_number=page_no, section_name=section))
        pages = doc.page_count
    if not segments:
        raise PermanentIngestionError(
            "The PDF has no extractable text (scanned PDFs require OCR, which is not supported)"
        )
    if looks_scrambled(" ".join(seg.text for seg in segments)):
        # Indexing this would make search and citations quote nonsense, so fail loudly instead.
        raise PermanentIngestionError(
            "The PDF's text is scrambled (its fonts use a custom encoding, so the extracted text is not readable). "
            "Re-save it with 'Print to PDF' or run OCR on it, then upload it again"
        )
    return segments, pages


def _iter_docx_blocks(doc):  # type: ignore[no-untyped-def]
    """Yield paragraphs and tables in document order."""
    from docx.oxml.ns import qn

    for child in doc.element.body.iterchildren():
        if child.tag == qn("w:p"):
            yield Paragraph(child, doc)
        elif child.tag == qn("w:tbl"):
            yield Table(child, doc)


def extract_docx(data: bytes) -> list[Segment]:
    try:
        doc = DocxDocument(io.BytesIO(data))
    except Exception as exc:
        raise PermanentIngestionError("The DOCX file is corrupt or unreadable") from exc

    segments: list[Segment] = []
    section: str | None = None
    buffer: list[str] = []

    def flush() -> None:
        text = normalize_text("\n".join(buffer))
        if text:
            segments.append(Segment(text=text, section_name=section))
        buffer.clear()

    for block in _iter_docx_blocks(doc):
        if isinstance(block, Paragraph):
            style = (block.style.name if block.style is not None else "") or ""
            text = block.text.strip()
            if style.lower().startswith(("heading", "title")) and text:
                flush()
                section = text[:500]
            elif text:
                buffer.append(text)
        else:
            for row in block.rows:
                cells = [c.text.strip() for c in row.cells]
                if any(cells):
                    buffer.append(" | ".join(cells))
    flush()
    if not segments:
        raise PermanentIngestionError("The document contains no extractable text")
    return segments


_FENCE = re.compile(r"^\s*(```|~~~)")
_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")


def extract_markdown(data: bytes) -> list[Segment]:
    segments: list[Segment] = []
    section: str | None = None
    buffer: list[str] = []
    in_fence = False

    def flush() -> None:
        text = normalize_text("\n".join(buffer))
        if text:
            segments.append(Segment(text=text, section_name=section))
        buffer.clear()

    for line in _decode(data).splitlines():
        if _FENCE.match(line):
            in_fence = not in_fence
        match = None if in_fence else _HEADING.match(line)
        if match:
            flush()
            section = match.group(2).strip()[:500]
            buffer.append(line)  # keep the heading text in the chunk so it is searchable
        else:
            buffer.append(line)
    flush()
    if not segments:
        raise PermanentIngestionError("The document contains no text")
    return segments


def extract_text(data: bytes) -> list[Segment]:
    text = normalize_text(_decode(data))
    if not text:
        raise PermanentIngestionError("The document contains no text")
    return [Segment(text=text)]


_CSV_MAX_ROWS = 100_000
_CSV_MAX_COLUMNS = 200
_CSV_ROWS_PER_SEGMENT = 25


def extract_csv(data: bytes) -> list[Segment]:
    """Render rows as 'header: value' lines so each row is self-describing when retrieved."""
    text = _decode(data)
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel  # type: ignore[assignment]
    csv.field_size_limit(1_000_000)
    try:
        rows = list(csv.reader(io.StringIO(text), dialect))
    except csv.Error as exc:
        raise PermanentIngestionError("The CSV file is malformed") from exc
    rows = [r for r in rows if any(cell.strip() for cell in r)]
    if len(rows) < 1:
        raise PermanentIngestionError("The CSV file contains no data")
    if len(rows) > _CSV_MAX_ROWS:
        raise PermanentIngestionError(f"The CSV has more than {_CSV_MAX_ROWS} rows")
    header = [h.strip() or f"column_{i + 1}" for i, h in enumerate(rows[0][:_CSV_MAX_COLUMNS])]
    body = rows[1:] or []
    if not body:
        return [Segment(text=normalize_text(", ".join(header)), section_name="header")]

    segments: list[Segment] = []
    for start in range(0, len(body), _CSV_ROWS_PER_SEGMENT):
        group = body[start : start + _CSV_ROWS_PER_SEGMENT]
        lines = []
        for offset, row in enumerate(group):
            pairs = [f"{header[i]}: {cell.strip()}" for i, cell in enumerate(row[: len(header)]) if cell.strip()]
            lines.append(f"Row {start + offset + 1}. " + "; ".join(pairs))
        segments.append(
            Segment(
                text=normalize_text("\n".join(lines)),
                section_name=f"rows {start + 1}-{start + len(group)}",
            )
        )
    return segments


def extract(file_type: str, data: bytes, settings: Settings) -> tuple[list[Segment], int | None]:
    """Return (segments, page_count). page_count is only known for PDFs."""
    if file_type == "pdf":
        return extract_pdf(data, settings)
    if file_type == "docx":
        return extract_docx(data), None
    if file_type == "md":
        return extract_markdown(data), None
    if file_type == "csv":
        return extract_csv(data), None
    if file_type == "txt":
        return extract_text(data), None
    raise PermanentIngestionError(f"Unsupported file type: {file_type}")