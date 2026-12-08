"""Upload validation. The client controls the filename, Content-Type and bytes, so none of
them is trusted: the file type is *detected* from content and must agree with the extension."""

import io
import re
import unicodedata
import zipfile
from dataclasses import dataclass

from app.core.errors import AppError

ALLOWED_TYPES = ("pdf", "docx", "txt", "md", "csv")

# Declared MIME types we accept per detected type. Browsers and OSes are inconsistent
# (e.g. Windows sends application/vnd.ms-excel for .csv), so generic types are tolerated;
# a clearly different type (image/png for a .pdf) is rejected.
_ACCEPTED_MIME: dict[str, set[str]] = {
    "pdf": {"application/pdf"},
    "docx": {"application/vnd.openxmlformats-officedocument.wordprocessingml.document"},
    "txt": {"text/plain"},
    "md": {"text/markdown", "text/x-markdown", "text/plain"},
    "csv": {"text/csv", "application/csv", "application/vnd.ms-excel", "text/plain"},
}
_GENERIC_MIME = {"", "application/octet-stream", "binary/octet-stream"}

_MAX_ZIP_RATIO = 100  # uncompressed/compressed; a higher ratio is a zip-bomb signal
_MAX_ZIP_ENTRIES = 2000


class UploadRejected(AppError):
    status_code = 422
    code = "upload_rejected"


class UnsupportedFileType(AppError):
    status_code = 415
    code = "unsupported_file_type"


class FileTooLarge(AppError):
    status_code = 413
    code = "file_too_large"


@dataclass(frozen=True)
class ValidatedUpload:
    filename: str
    file_type: str
    size_bytes: int


def sanitize_filename(raw: str | None) -> str:
    """Display-only name. The storage key never contains it."""
    name = (raw or "").replace("\\", "/").split("/")[-1]
    name = unicodedata.normalize("NFC", name)
    name = re.sub(r"[\x00-\x1f\x7f]", "", name).strip().strip(".")
    return name[:255]


def _extension(filename: str) -> str:
    return filename.rsplit(".", 1)[-1].lower() if "." in filename else ""


def check_zip_safety(data: bytes, max_uncompressed: int) -> zipfile.ZipFile:
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise UploadRejected("File is not a valid DOCX document") from exc
    infos = archive.infolist()
    if len(infos) > _MAX_ZIP_ENTRIES:
        raise UploadRejected("DOCX contains too many internal files")
    total = sum(i.file_size for i in infos)
    if total > max_uncompressed:
        raise UploadRejected("DOCX expands to an unreasonable size")
    compressed = max(sum(i.compress_size for i in infos), 1)
    if total / compressed > _MAX_ZIP_RATIO and total > 10 * 1024 * 1024:
        raise UploadRejected("DOCX has a suspicious compression ratio")
    for info in infos:
        if info.filename.startswith(("/", "..")) or ".." in info.filename.split("/"):
            raise UploadRejected("DOCX contains unsafe internal paths")
    return archive


def _is_text(data: bytes) -> bool:
    if b"\x00" in data[:8192]:
        return False
    try:
        data[: 1024 * 1024].decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        # A multi-byte character may be cut at the 1 MiB boundary; only reject earlier errors.
        return exc.start >= min(len(data), 1024 * 1024) - 4
    return True


def validate_upload(
    *,
    filename: str | None,
    declared_mime: str | None,
    data: bytes,
    max_bytes: int,
    max_docx_uncompressed: int,
) -> ValidatedUpload:
    safe_name = sanitize_filename(filename)
    if not safe_name:
        raise UploadRejected("A filename is required")
    if not data:
        raise UploadRejected("The file is empty")
    if len(data) > max_bytes:
        raise FileTooLarge(f"File exceeds the {max_bytes // (1024 * 1024)} MiB limit")

    ext = _extension(safe_name)
    if ext not in ALLOWED_TYPES:
        raise UnsupportedFileType(f"Unsupported file type. Allowed: {', '.join(ALLOWED_TYPES)}")

    mime = (declared_mime or "").split(";")[0].strip().lower()
    if mime not in _GENERIC_MIME and mime not in _ACCEPTED_MIME[ext]:
        raise UploadRejected("The declared content type does not match the file extension")

    # Signature checks: detect from content, then require agreement with the extension.
    if ext == "pdf":
        if b"%PDF-" not in data[:1024]:
            raise UploadRejected("File content is not a PDF")
    elif ext == "docx":
        if not data.startswith(b"PK\x03\x04"):
            raise UploadRejected("File content is not a DOCX document")
        archive = check_zip_safety(data, max_docx_uncompressed)
        if "word/document.xml" not in archive.namelist():
            raise UploadRejected("File content is not a Word document")
    else:  # txt, md, csv must be plain UTF-8 text, never a disguised binary
        if data.startswith((b"%PDF-", b"PK\x03\x04", b"\x7fELF", b"MZ")) or not _is_text(data):
            raise UploadRejected("File content is not valid UTF-8 text")

    return ValidatedUpload(filename=safe_name, file_type=ext, size_bytes=len(data))
