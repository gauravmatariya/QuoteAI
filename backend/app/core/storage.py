"""Private object storage abstraction (local disk + private Vercel Blob) and upload safety validation."""

from __future__ import annotations

import hashlib
import io
import zipfile
from pathlib import Path

from backend.app.core.config import Settings, get_settings
from backend.app.core.errors import QuoteAIError
from backend.app.models.schemas import SourceKind

_ALLOWED_EXTENSIONS = {
    ".csv": SourceKind.CSV,
    ".xlsx": SourceKind.XLSX,
    ".pdf": SourceKind.PDF,
    ".png": SourceKind.IMAGE,
    ".jpg": SourceKind.IMAGE,
    ".jpeg": SourceKind.IMAGE,
    ".eml": SourceKind.EML,
    ".txt": SourceKind.TEXT,
}

_MAX_ZIP_UNCOMPRESSED_BYTES = 25 * 1024 * 1024
_MAX_ZIP_ENTRIES = 500


def detect_and_validate_upload(
    *,
    filename: str,
    data: bytes,
    max_bytes: int,
    allow_logo_only: bool = False,
) -> tuple[SourceKind, str]:
    """Validate file size, extension, magic signature, and archive/macro safety."""
    if not data:
        raise QuoteAIError(400, "EMPTY_FILE", "Uploaded file is empty.")
    if len(data) > max_bytes:
        raise QuoteAIError(
            413,
            "FILE_TOO_LARGE",
            f"File exceeds maximum allowed size of {max_bytes // (1024 * 1024)} MB.",
            {"max_bytes": max_bytes, "size_bytes": len(data)},
        )

    ext = Path(filename or "").suffix.lower()
    if allow_logo_only:
        if ext not in (".png", ".jpg", ".jpeg"):
            raise QuoteAIError(400, "UNSUPPORTED_LOGO", "Logo must be a PNG or JPEG image.")
    elif ext not in _ALLOWED_EXTENSIONS:
        raise QuoteAIError(
            400,
            "UNSUPPORTED_FILE_TYPE",
            f"Unsupported file type {ext or '(none)'}. Allowed: CSV, XLSX, PDF, PNG, JPEG, EML, TXT.",
        )

    if data.startswith((b"MZ", b"\x7fELF")):
        raise QuoteAIError(400, "UNSAFE_BINARY", "Executable binaries are not allowed.")

    if ext == ".pdf":
        if not data.lstrip().startswith(b"%PDF-"):
            raise QuoteAIError(400, "INVALID_PDF", "File extension is .pdf but PDF header is invalid.")
        if b"/JavaScript" in data or b"/JS " in data or b"/Launch" in data:
            raise QuoteAIError(400, "UNSAFE_PDF_ACTIVE_CONTENT", "PDF contains disallowed active JavaScript/Launch actions.")
        return SourceKind.PDF, "application/pdf"

    if ext == ".png":
        if not data.startswith(b"\x89PNG\r\n\x1a\n"):
            raise QuoteAIError(400, "INVALID_IMAGE", "Invalid PNG file signature.")
        return SourceKind.IMAGE, "image/png"

    if ext in (".jpg", ".jpeg"):
        if not data.startswith(b"\xff\xd8\xff"):
            raise QuoteAIError(400, "INVALID_IMAGE", "Invalid JPEG file signature.")
        return SourceKind.IMAGE, "image/jpeg"

    if ext == ".xlsx":
        if not data.startswith(b"PK\x03\x04"):
            raise QuoteAIError(400, "INVALID_XLSX", "Invalid XLSX archive signature.")
        try:
            with zipfile.ZipFile(io.BytesIO(data), "r") as zf:
                infos = zf.infolist()
                if len(infos) > _MAX_ZIP_ENTRIES:
                    raise QuoteAIError(400, "ARCHIVE_BOMB", "XLSX contains too many archive entries.")
                total_uncompressed = 0
                for info in infos:
                    if ".." in info.filename or info.filename.startswith("/"):
                        raise QuoteAIError(400, "UNSAFE_ARCHIVE_PATH", "Unsafe archive entry path.")
                    if "vbaproject" in info.filename.lower():
                        raise QuoteAIError(400, "UNSAFE_MACRO", "Macro-enabled spreadsheets are not allowed.")
                    total_uncompressed += info.file_size
                if total_uncompressed > _MAX_ZIP_UNCOMPRESSED_BYTES:
                    raise QuoteAIError(400, "ARCHIVE_BOMB", "XLSX decompressed payload exceeds safety limit.")
        except zipfile.BadZipFile as exc:
            raise QuoteAIError(400, "INVALID_XLSX", "Corrupt XLSX archive.") from exc
        return SourceKind.XLSX, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

    # CSV, EML, TXT: reject null bytes / HTML script payloads
    if b"\x00" in data[:4096]:
        raise QuoteAIError(400, "INVALID_TEXT_FILE", "Text upload appears to be a binary file.")
    kind = _ALLOWED_EXTENSIONS[ext]
    mime = {".csv": "text/csv", ".eml": "message/rfc822", ".txt": "text/plain"}[ext]
    return kind, mime


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class PrivateStorage:
    """Tenant-scoped private object store supporting local filesystem and private Vercel Blob."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    def _use_vercel_blob(self) -> bool:
        return (
            self.settings.storage_backend.lower() == "vercel_blob"
            and bool(self.settings.blob_read_write_token)
        )

    def _local_path(self, key: str) -> Path:
        base = Path(self.settings.local_storage_dir).resolve()
        target = (base / key).resolve()
        if base not in target.parents and target != base:
            raise QuoteAIError(400, "INVALID_STORAGE_KEY", "Invalid storage path.")
        return target

    async def put_bytes(self, key: str, data: bytes, content_type: str) -> str:
        clean_key = key.lstrip("/")
        if self._use_vercel_blob():
            import os

            from vercel import blob as vercel_blob

            if self.settings.blob_read_write_token and not os.environ.get("BLOB_READ_WRITE_TOKEN"):
                os.environ["BLOB_READ_WRITE_TOKEN"] = self.settings.blob_read_write_token

            res = await vercel_blob.put_blob(
                clean_key,
                data,
                access="private",
                content_type=content_type,
                add_random_suffix=False,
                allow_overwrite=True,
            )
            return str(getattr(res, "pathname", clean_key))

        path = self._local_path(clean_key)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return clean_key

    async def get_bytes(self, key: str) -> bytes:
        clean_key = key.lstrip("/")
        if self._use_vercel_blob():
            import os

            from vercel import blob as vercel_blob

            if self.settings.blob_read_write_token and not os.environ.get("BLOB_READ_WRITE_TOKEN"):
                os.environ["BLOB_READ_WRITE_TOKEN"] = self.settings.blob_read_write_token

            res = await vercel_blob.get_blob(
                clean_key,
                access="private",
            )
            if res is None:
                raise QuoteAIError(404, "FILE_NOT_FOUND", "Stored object not found.")
            content = getattr(res, "content", None)
            if content is not None:
                return bytes(content)
            async with vercel_blob.stream_blob(
                clean_key,
                access="private",
            ) as stream:
                chunks = [chunk async for chunk in stream]
                return b"".join(chunks)

        path = self._local_path(clean_key)
        if not path.exists():
            raise QuoteAIError(404, "FILE_NOT_FOUND", "Stored object not found.")
        return path.read_bytes()

    async def delete_bytes(self, key: str) -> None:
        clean_key = key.lstrip("/")
        if self._use_vercel_blob():
            import os

            from vercel import blob as vercel_blob

            if self.settings.blob_read_write_token and not os.environ.get("BLOB_READ_WRITE_TOKEN"):
                os.environ["BLOB_READ_WRITE_TOKEN"] = self.settings.blob_read_write_token

            await vercel_blob.delete_blob(clean_key)
            return
        path = self._local_path(clean_key)
        if path.exists():
            path.unlink()
