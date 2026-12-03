"""Quarantined media validation, EXIF/metadata stripping, and local UUID storage."""

import re
import struct
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from app.core.config import Settings, get_settings
from app.core.exceptions import AppError, NotFoundError

_ALLOWED_MIME_BY_EXT: dict[str, str] = {
    "jpg": "image/jpeg",
    "png": "image/png",
    "webp": "image/webp",
}
_SAFE_FILE_ID_RE = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}\.(jpg|png|webp)$"
)
_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_PNG_STRIP_CHUNKS = frozenset({b"eXIf", b"tEXt", b"zTXt", b"iTXt", b"tIME"})


class MediaValidationError(AppError):
    """Raised when an uploaded media file fails size, magic-byte, or integrity checks."""

    def __init__(
        self,
        detail: str,
        error_code: str = "MEDIA_INVALID_FILE",
        status_code: int = 400,
    ) -> None:
        super().__init__(detail=detail, error_code=error_code, status_code=status_code)


@dataclass(frozen=True, slots=True)
class StoredMedia:
    """Metadata returned after storing a validated, EXIF-stripped media file."""

    file_id: str
    content_type: str
    size_bytes: int


def detect_image_format(data: bytes) -> str:
    """Detect image format strictly from magic bytes, returning 'jpg', 'png', or 'webp'."""
    if len(data) < 12:
        raise MediaValidationError(
            "Uploaded file is too small to be a valid image.",
            error_code="MEDIA_INVALID_IMAGE",
        )
    if data[:3] == b"\xff\xd8\xff":
        return "jpg"
    if data[:8] == _PNG_SIGNATURE:
        return "png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    raise MediaValidationError(
        "Unsupported image format; only JPEG, PNG, and WebP are allowed.",
        error_code="MEDIA_UNSUPPORTED_TYPE",
    )


def _strip_jpeg_metadata(data: bytes) -> bytes:
    """Strip EXIF/XMP/APP1-15 and COM metadata segments from a JPEG byte stream."""
    if len(data) < 4 or data[:2] != b"\xff\xd8":
        raise MediaValidationError("Corrupt JPEG header.", error_code="MEDIA_CORRUPT_IMAGE")

    out = bytearray(b"\xff\xd8")
    pos = 2
    length = len(data)
    saw_sos = False

    while pos < length:
        if data[pos] != 0xFF:
            raise MediaValidationError("Corrupt JPEG marker.", error_code="MEDIA_CORRUPT_IMAGE")
        while pos < length and data[pos] == 0xFF:
            pos += 1
        if pos >= length:
            break
        marker = data[pos]
        pos += 1

        # Standalone markers (EOI, RST0-RST7, TEM)
        if marker == 0xD9:  # EOI
            out.extend(b"\xff\xd9")
            return bytes(out)
        if marker == 0x01 or 0xD0 <= marker <= 0xD7:
            out.extend((0xFF, marker))
            continue

        if pos + 2 > length:
            raise MediaValidationError("Truncated JPEG segment.", error_code="MEDIA_CORRUPT_IMAGE")
        seg_len = struct.unpack(">H", data[pos : pos + 2])[0]
        if seg_len < 2 or pos + seg_len > length:
            raise MediaValidationError(
                "Invalid JPEG segment length.", error_code="MEDIA_CORRUPT_IMAGE"
            )

        segment = data[pos : pos + seg_len]
        pos += seg_len

        if marker == 0xDA:  # SOS: copy header + remaining entropy-coded stream
            out.extend((0xFF, marker))
            out.extend(segment)
            out.extend(data[pos:])
            saw_sos = True
            break

        # Strip APP1..APP15 (0xE1..0xEF, includes EXIF/XMP/ICC) and COM (0xFE); keep APP0 (JFIF)
        if (0xE1 <= marker <= 0xEF) or marker == 0xFE:
            continue

        out.extend((0xFF, marker))
        out.extend(segment)

    if not saw_sos:
        raise MediaValidationError(
            "Corrupt JPEG missing image scan.", error_code="MEDIA_CORRUPT_IMAGE"
        )
    return bytes(out)


def _strip_png_metadata(data: bytes) -> bytes:
    """Strip eXIf, tEXt, zTXt, iTXt, and tIME chunks from a PNG byte stream."""
    if not data.startswith(_PNG_SIGNATURE):
        raise MediaValidationError("Corrupt PNG signature.", error_code="MEDIA_CORRUPT_IMAGE")

    out = bytearray(_PNG_SIGNATURE)
    pos = len(_PNG_SIGNATURE)
    length = len(data)
    saw_ihdr = False
    saw_iend = False

    while pos < length:
        if pos + 12 > length:
            raise MediaValidationError("Truncated PNG chunk.", error_code="MEDIA_CORRUPT_IMAGE")
        chunk_len = struct.unpack(">I", data[pos : pos + 4])[0]
        chunk_type = data[pos + 4 : pos + 8]
        chunk_end = pos + 12 + chunk_len
        if chunk_end > length:
            raise MediaValidationError(
                "Invalid PNG chunk length.", error_code="MEDIA_CORRUPT_IMAGE"
            )

        if chunk_type == b"IHDR":
            saw_ihdr = True
        if chunk_type == b"IEND":
            out.extend(data[pos:chunk_end])
            saw_iend = True
            break

        if chunk_type not in _PNG_STRIP_CHUNKS:
            out.extend(data[pos:chunk_end])
        pos = chunk_end

    if not saw_ihdr or not saw_iend:
        raise MediaValidationError("Incomplete PNG image.", error_code="MEDIA_CORRUPT_IMAGE")
    return bytes(out)


def _strip_webp_metadata(data: bytes) -> bytes:
    """Strip EXIF and XMP chunks from a WebP RIFF container."""
    if len(data) < 12 or data[:4] != b"RIFF" or data[8:12] != b"WEBP":
        raise MediaValidationError("Corrupt WebP header.", error_code="MEDIA_CORRUPT_IMAGE")

    chunks = bytearray()
    pos = 12
    length = len(data)
    saw_image_chunk = False

    while pos < length:
        if pos + 8 > length:
            raise MediaValidationError("Truncated WebP chunk.", error_code="MEDIA_CORRUPT_IMAGE")
        fourcc = data[pos : pos + 4]
        chunk_size = struct.unpack("<I", data[pos + 4 : pos + 8])[0]
        padded_size = chunk_size + (chunk_size & 1)
        payload_start = pos + 8
        payload_end = payload_start + chunk_size
        next_pos = payload_start + padded_size
        if payload_end > length or next_pos > length:
            raise MediaValidationError("Invalid WebP chunk size.", error_code="MEDIA_CORRUPT_IMAGE")

        if fourcc in (b"VP8 ", b"VP8L"):
            saw_image_chunk = True

        if fourcc in (b"EXIF", b"XMP "):
            pos = next_pos
            continue

        payload = bytearray(data[payload_start:payload_end])
        if fourcc == b"VP8X" and len(payload) >= 1:
            # Clear EXIF (0x08) and XMP (0x04) feature flags.
            payload[0] &= ~0x0C

        chunks.extend(fourcc)
        chunks.extend(struct.pack("<I", len(payload)))
        chunks.extend(payload)
        if len(payload) & 1:
            chunks.append(0)
        pos = next_pos

    if not saw_image_chunk and len(chunks) == 0:
        raise MediaValidationError("Empty WebP image.", error_code="MEDIA_CORRUPT_IMAGE")

    riff_body = b"WEBP" + bytes(chunks)
    return b"RIFF" + struct.pack("<I", len(riff_body)) + riff_body


def strip_image_metadata(data: bytes, fmt: str) -> bytes:
    """Strip EXIF/XMP/comment metadata according to verified magic-byte format."""
    if fmt == "jpg":
        return _strip_jpeg_metadata(data)
    if fmt == "png":
        return _strip_png_metadata(data)
    if fmt == "webp":
        return _strip_webp_metadata(data)
    raise MediaValidationError("Unsupported image format.", error_code="MEDIA_UNSUPPORTED_TYPE")


class StorageBackend(Protocol):
    """Abstraction for quarantined media storage."""

    def save_image(self, raw_bytes: bytes) -> StoredMedia:
        """Validate, strip metadata, and persist an image under a UUID filename."""
        ...

    def read_image(self, file_id: str) -> tuple[bytes, str]:
        """Load image bytes and MIME content type for a validated `file_id`."""
        ...


class LocalStorageBackend:
    """Local filesystem storage backend writing UUIDv4 files inside `MEDIA_ROOT`."""

    def __init__(self, *, media_root: Path, max_upload_bytes: int) -> None:
        self._media_root = media_root.resolve()
        self._max_upload_bytes = max_upload_bytes

    def _resolve_safe_path(self, file_id: str) -> tuple[Path, str]:
        if not _SAFE_FILE_ID_RE.fullmatch(file_id):
            raise NotFoundError("Media file not found.", error_code="MEDIA_NOT_FOUND")
        ext = file_id.rsplit(".", 1)[1]
        content_type = _ALLOWED_MIME_BY_EXT[ext]
        candidate = (self._media_root / file_id).resolve()
        if candidate.parent != self._media_root:
            raise NotFoundError("Media file not found.", error_code="MEDIA_NOT_FOUND")
        return candidate, content_type

    def save_image(self, raw_bytes: bytes) -> StoredMedia:
        """Enforce <= max_upload_bytes, magic bytes, EXIF stripping, and UUID storage."""
        if not raw_bytes:
            raise MediaValidationError("Uploaded file is empty.", error_code="MEDIA_EMPTY_FILE")
        if len(raw_bytes) > self._max_upload_bytes:
            raise MediaValidationError(
                "Uploaded file exceeds maximum allowed size.",
                error_code="MEDIA_FILE_TOO_LARGE",
                status_code=413,
            )

        fmt = detect_image_format(raw_bytes)
        cleaned = strip_image_metadata(raw_bytes, fmt)
        file_id = f"{uuid.uuid4()}.{fmt}"

        self._media_root.mkdir(parents=True, exist_ok=True)
        target_path, content_type = self._resolve_safe_path(file_id)
        target_path.write_bytes(cleaned)

        return StoredMedia(
            file_id=file_id,
            content_type=content_type,
            size_bytes=len(cleaned),
        )

    def read_image(self, file_id: str) -> tuple[bytes, str]:
        """Read a stored image by UUID `file_id`, rejecting traversal or missing files."""
        target_path, content_type = self._resolve_safe_path(file_id)
        if not target_path.is_file():
            raise NotFoundError("Media file not found.", error_code="MEDIA_NOT_FOUND")
        return target_path.read_bytes(), content_type


def get_storage_backend(settings: Settings | None = None) -> LocalStorageBackend:
    """Construct the configured LocalStorageBackend from application settings."""
    cfg = settings if settings is not None else get_settings()
    return LocalStorageBackend(
        media_root=Path(cfg.media_root),
        max_upload_bytes=cfg.max_upload_mb * 1024 * 1024,
    )
