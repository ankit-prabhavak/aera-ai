"""Builders for real PDF / DOCX / zip files used as test inputs (synthetic content only)."""

import io
import zipfile

import docx
import pymupdf


def make_pdf(pages: list[str], toc: list[list] | None = None) -> bytes:
    doc = pymupdf.open()
    for text in pages:
        page = doc.new_page()
        leftover = page.insert_textbox(pymupdf.Rect(60, 60, 540, 780), text, fontsize=10)
        assert leftover >= 0, "test text does not fit on the page"
    if toc:
        doc.set_toc(toc)
    return doc.tobytes()


def make_blank_pdf() -> bytes:
    doc = pymupdf.open()
    doc.new_page()
    return doc.tobytes()


def make_encrypted_pdf() -> bytes:
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 72), "secret")
    return doc.tobytes(encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="user-pw", owner_pw="owner-pw")


def make_docx(blocks: list[tuple[str, object]]) -> bytes:
    d = docx.Document()
    for kind, value in blocks:
        if kind == "h1":
            d.add_heading(str(value), level=1)
        elif kind == "h2":
            d.add_heading(str(value), level=2)
        elif kind == "p":
            d.add_paragraph(str(value))
        elif kind == "table":
            rows = value  # type: ignore[assignment]
            table = d.add_table(rows=len(rows), cols=len(rows[0]))  # type: ignore[arg-type]
            for r, row in enumerate(rows):  # type: ignore[arg-type]
                for c, cell in enumerate(row):
                    table.cell(r, c).text = cell
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def make_zip(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, content in files.items():
            z.writestr(name, content)
    return buf.getvalue()
