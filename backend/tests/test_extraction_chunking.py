import pytest

from app.core.config import get_settings
from app.ingestion.chunking import chunk_segments
from app.ingestion.extractors import (
    PermanentIngestionError,
    Segment,
    extract,
    extract_csv,
    extract_docx,
    extract_markdown,
    normalize_text,
)
from tests.factories import make_blank_pdf, make_docx, make_encrypted_pdf, make_pdf

settings = get_settings()


# ---- PDF -----------------------------------------------------------------


def test_pdf_pages_keep_page_numbers():
    data = make_pdf(["First page about onboarding.", "Second page about leave policy.", "Third page about benefits."])
    segments, pages = extract("pdf", data, settings)
    assert pages == 3
    assert [s.page_number for s in segments] == [1, 2, 3]
    assert "leave policy" in segments[1].text


def test_pdf_outline_becomes_section_name():
    data = make_pdf(["Intro text here.", "Leave text here.", "More leave text."], toc=[[1, "Introduction", 1], [1, "Leave Policy", 2]])
    segments, _ = extract("pdf", data, settings)
    assert [s.section_name for s in segments] == ["Introduction", "Leave Policy", "Leave Policy"]


def test_pdf_without_outline_has_no_section():
    segments, _ = extract("pdf", make_pdf(["Just some text."]), settings)
    assert segments[0].section_name is None


def test_corrupt_pdf_is_a_permanent_error():
    with pytest.raises(PermanentIngestionError):
        extract("pdf", b"%PDF-1.7\nthis is not a real pdf body", settings)


def test_encrypted_pdf_is_a_permanent_error():
    with pytest.raises(PermanentIngestionError, match="password"):
        extract("pdf", make_encrypted_pdf(), settings)


def test_scanned_pdf_without_text_is_a_permanent_error():
    with pytest.raises(PermanentIngestionError, match="OCR"):
        extract("pdf", make_blank_pdf(), settings)


def test_pdf_page_limit_enforced():
    limited = settings.model_copy(update={"max_pdf_pages": 2})
    with pytest.raises(PermanentIngestionError, match="more than 2 pages"):
        extract("pdf", make_pdf(["one one", "two two", "three three"]), limited)


# ---- DOCX ----------------------------------------------------------------


def test_docx_headings_become_sections_and_tables_are_included():
    data = make_docx(
        [
            ("h1", "Leave Policy"),
            ("p", "Employees receive 20 days of annual leave."),
            ("h2", "Carry Over"),
            ("p", "Up to 5 days carry over."),
            ("table", [["Type", "Days"], ["Annual", "20"]]),
        ]
    )
    segments = extract_docx(data)
    assert [s.section_name for s in segments] == ["Leave Policy", "Carry Over"]
    assert "20 days of annual leave" in segments[0].text
    assert "Annual | 20" in segments[1].text
    assert all(s.page_number is None for s in segments)


def test_corrupt_docx_is_a_permanent_error():
    with pytest.raises(PermanentIngestionError):
        extract_docx(b"PK\x03\x04 garbage")


# ---- Markdown / text / CSV -----------------------------------------------


def test_markdown_sections_and_code_fences():
    md = b"# Deploy\nRun the script.\n\n```bash\n# not a heading\nmake deploy\n```\n\n## Rollback\nUse the previous tag.\n"
    segments = extract_markdown(md)
    assert [s.section_name for s in segments] == ["Deploy", "Rollback"]
    assert "# not a heading" in segments[0].text


def test_plain_text_single_segment_and_empty_rejected():
    segments, _ = extract("txt", b"Some policy text.\n\nSecond paragraph.", settings)
    assert len(segments) == 1 and segments[0].page_number is None
    with pytest.raises(PermanentIngestionError):
        extract("txt", b"   \n\n  ", settings)


def test_csv_rows_are_self_describing():
    segments = extract_csv(b"supplier,lead_time_days,region\nAcme,14,EU\nGlobex,30,US\n")
    assert len(segments) == 1
    assert "supplier: Acme; lead_time_days: 14; region: EU" in segments[0].text
    assert segments[0].section_name == "rows 1-2"


def test_csv_semicolon_delimiter_and_grouping():
    rows = "\n".join(f"item{i};{i}" for i in range(60))
    segments = extract_csv(("name;qty\n" + rows).encode())
    assert len(segments) == 3
    assert "name: item0; qty: 0" in segments[0].text
    assert segments[2].section_name == "rows 51-60"


def test_csv_header_only_and_empty():
    assert extract_csv(b"a,b,c\n")[0].section_name == "header"
    with pytest.raises(PermanentIngestionError):
        extract_csv(b"\n\n")


# ---- Normalization --------------------------------------------------------


def test_normalize_text():
    assert normalize_text("infra-\nstructure plan") == "infrastructure plan"
    assert normalize_text("a\x00b\x07c") == "abc"
    assert normalize_text("x\r\n\r\n\r\n\r\ny") == "x\n\ny"
    assert normalize_text("too    many     spaces") == "too many spaces"
    assert normalize_text("Real-time\nupdates") == "Real-time\nupdates"  # capitalised: not a line-break hyphen


# ---- Chunking ---------------------------------------------------------------


def test_chunks_respect_size_and_overlap():
    text = " ".join(f"Sentence number {i} is here." for i in range(200))
    chunks = chunk_segments([Segment(text=text)], chunk_size=300, chunk_overlap=60)
    assert len(chunks) > 5
    assert all(len(c.content) <= 300 for c in chunks)
    for a, b in zip(chunks, chunks[1:], strict=False):
        assert set(a.content.split()[-3:]) & set(b.content.split()[:12])  # consecutive chunks overlap


def test_chunks_never_cross_page_or_section_boundaries():
    segments = [
        Segment(text="Alpha " * 100, page_number=1, section_name="One"),
        Segment(text="Beta " * 100, page_number=2, section_name="Two"),
    ]
    chunks = chunk_segments(segments, chunk_size=200, chunk_overlap=20)
    for c in chunks:
        word = c.content.split()[0]
        assert (word, c.page_number, c.section_name) in {("Alpha", 1, "One"), ("Beta", 2, "Two")}
        assert len(set(c.content.split())) == 1  # no chunk mixes pages


def test_chunk_indexes_are_sequential_and_empty_chunks_dropped():
    segments = [Segment(text="Real content here."), Segment(text="---"), Segment(text="More real content.")]
    chunks = chunk_segments(segments, chunk_size=500, chunk_overlap=50)
    assert [c.chunk_index for c in chunks] == [0, 1]


def test_overlap_must_be_smaller_than_size():
    with pytest.raises(ValueError):
        chunk_segments([Segment(text="x y z")], chunk_size=100, chunk_overlap=100)


def test_embedding_text_includes_section_title():
    chunk = chunk_segments([Segment(text="Body text.", section_name="Leave Policy")], chunk_size=200, chunk_overlap=10)[0]
    assert chunk.embedding_text.startswith("Leave Policy\n")
    assert chunk.content == "Body text."
