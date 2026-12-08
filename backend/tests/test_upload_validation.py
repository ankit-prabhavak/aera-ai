"""Malicious and malformed upload handling. All inputs are synthetic."""

import pytest

from app.ingestion.validation import (
    FileTooLarge,
    UnsupportedFileType,
    UploadRejected,
    sanitize_filename,
    validate_upload,
)
from tests.factories import make_docx, make_pdf, make_zip

MAX = 1024 * 1024
DOCX_MAX = 50 * 1024 * 1024


def validate(filename, data, mime=None, max_bytes=MAX, docx_max=DOCX_MAX):
    return validate_upload(
        filename=filename, declared_mime=mime, data=data, max_bytes=max_bytes, max_docx_uncompressed=docx_max
    )


def test_accepts_each_supported_type():
    assert validate("a.pdf", make_pdf(["hello world"]), "application/pdf").file_type == "pdf"
    assert validate("a.docx", make_docx([("p", "hi")])).file_type == "docx"
    assert validate("a.txt", b"plain text", "text/plain").file_type == "txt"
    assert validate("a.md", b"# Title\ntext", "text/markdown").file_type == "md"
    assert validate("a.csv", b"a,b\n1,2\n", "text/csv").file_type == "csv"


def test_extension_is_case_insensitive_and_generic_mime_tolerated():
    assert validate("REPORT.PDF", make_pdf(["x y z"]), "application/octet-stream").file_type == "pdf"
    assert validate("data.csv", b"a,b\n1,2", "application/vnd.ms-excel").file_type == "csv"


def test_rejects_empty_and_oversized():
    with pytest.raises(UploadRejected):
        validate("a.txt", b"")
    with pytest.raises(FileTooLarge):
        validate("a.txt", b"x" * (MAX + 1))


@pytest.mark.parametrize("name", ["malware.exe", "script.sh", "page.html", "image.png", "noextension", "archive.zip", "a.pdf.exe"])
def test_rejects_unsupported_extensions(name):
    with pytest.raises(UnsupportedFileType):
        validate(name, b"%PDF-1.4 content")


def test_rejects_declared_mime_that_contradicts_extension():
    with pytest.raises(UploadRejected):
        validate("a.pdf", make_pdf(["x y z"]), "image/png")
    with pytest.raises(UploadRejected):
        validate("a.txt", b"hello", "application/x-msdownload")


def test_rejects_pdf_extension_with_non_pdf_content():
    with pytest.raises(UploadRejected):
        validate("fake.pdf", b"MZ\x90\x00 this is really a Windows executable")


def test_rejects_executable_disguised_as_text():
    with pytest.raises(UploadRejected):
        validate("notes.txt", b"MZ\x90\x00\x03\x00\x00\x00" + b"\x00" * 100)
    with pytest.raises(UploadRejected):
        validate("notes.md", b"\x7fELF\x02\x01\x01" + b"abc" * 10)


def test_rejects_binary_pdf_or_zip_renamed_as_text():
    with pytest.raises(UploadRejected):
        validate("notes.txt", make_pdf(["x y z"]))
    with pytest.raises(UploadRejected):
        validate("data.csv", make_docx([("p", "hi")]))


def test_rejects_non_utf8_text():
    with pytest.raises(UploadRejected):
        validate("a.txt", "héllo wörld".encode("latin-1") * 20)


def test_rejects_docx_that_is_not_a_zip_or_not_word():
    with pytest.raises(UploadRejected):
        validate("a.docx", b"not a zip file at all")
    with pytest.raises(UploadRejected):
        validate("a.docx", make_zip({"hello.txt": b"hi"}))


def test_rejects_zip_bomb_by_uncompressed_size():
    bomb = make_zip({"word/document.xml": b"\x00" * (5 * 1024 * 1024)})
    with pytest.raises(UploadRejected, match="unreasonable size"):
        validate("a.docx", bomb, docx_max=1024 * 1024)


def test_rejects_zip_bomb_by_compression_ratio():
    bomb = make_zip({"word/document.xml": b"\x00" * (30 * 1024 * 1024)})
    assert len(bomb) < 200 * 1024  # tiny on the wire, huge when expanded
    with pytest.raises(UploadRejected, match="compression ratio"):
        validate("a.docx", bomb, max_bytes=10 * MAX)


def test_rejects_zip_with_path_traversal_entries():
    evil = make_zip({"word/document.xml": b"<x/>", "../../evil.txt": b"x"})
    with pytest.raises(UploadRejected, match="unsafe"):
        validate("a.docx", evil)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("../../etc/passwd.txt", "passwd.txt"),
        ("C:\\Users\\bob\\report.pdf", "report.pdf"),
        ("evil\x00name\x1f.txt", "evilname.txt"),
        ("  spaced name.txt  ", "spaced name.txt"),
        ("." * 5, ""),
        (None, ""),
    ],
)
def test_filename_sanitization(raw, expected):
    assert sanitize_filename(raw) == expected


def test_overlong_filename_is_truncated():
    assert len(sanitize_filename("a" * 400 + ".txt")) == 255
