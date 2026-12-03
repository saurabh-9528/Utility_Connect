"""Unit tests for quarantined media validation, EXIF stripping, and LocalStorageBackend."""

import struct
import uuid
from pathlib import Path

import pytest

from app.core.exceptions import NotFoundError
from app.modules.ocr.storage import LocalStorageBackend, MediaValidationError


def _make_jpeg_with_exif(exif_payload: bytes = b"Exif\x00\x00SECRET_GPS") -> bytes:
    app1 = b"\xff\xe1" + struct.pack(">H", len(exif_payload) + 2) + exif_payload
    com = b"\xff\xfe" + struct.pack(">H", 9) + b"COMMENT"
    sof0 = b"\xff\xc0\x00\x0b\x08\x00\x01\x00\x01\x01\x01\x11\x00"
    sos = b"\xff\xda\x00\x08\x01\x01\x00\x00\x3f\x00\x00"
    return b"\xff\xd8" + app1 + com + sof0 + sos + b"\xff\xd9"


def _png_chunk(chunk_type: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + chunk_type + data + b"\x00\x00\x00\x00"


def _make_png_with_metadata() -> bytes:
    sig = b"\x89PNG\r\n\x1a\n"
    ihdr = _png_chunk(b"IHDR", b"\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00")
    exif = _png_chunk(b"eXIf", b"SECRET_EXIF_DATA")
    text = _png_chunk(b"tEXt", b"Author\x00PrivateUser")
    idat = _png_chunk(b"IDAT", b"\x78\x9c\x63\x00\x00\x00\x02\x00\x01")
    iend = _png_chunk(b"IEND", b"")
    return sig + ihdr + exif + text + idat + iend


def _make_webp_with_exif() -> bytes:
    vp8x_payload = bytearray(10)
    vp8x_payload[0] = 0x0C  # EXIF (0x08) + XMP (0x04)
    vp8x = b"VP8X" + struct.pack("<I", 10) + bytes(vp8x_payload)
    exif_data = b"SECRET_WEBP_EXIF"
    exif = b"EXIF" + struct.pack("<I", len(exif_data)) + exif_data
    xmp_data = b"<x:xmpmeta/>"
    xmp = b"XMP " + struct.pack("<I", len(xmp_data)) + xmp_data
    vp8_payload = b"\x00\x00\x00\x00"
    vp8 = b"VP8 " + struct.pack("<I", len(vp8_payload)) + vp8_payload
    body = b"WEBP" + vp8x + exif + xmp + vp8
    return b"RIFF" + struct.pack("<I", len(body)) + body


def test_storage_strips_exif_from_jpeg_png_and_webp(tmp_path: Path) -> None:
    storage = LocalStorageBackend(media_root=tmp_path, max_upload_bytes=5 * 1024 * 1024)

    stored_jpg = storage.save_image(_make_jpeg_with_exif())
    assert stored_jpg.file_id.endswith(".jpg")
    assert stored_jpg.content_type == "image/jpeg"
    jpg_bytes, jpg_mime = storage.read_image(stored_jpg.file_id)
    assert jpg_mime == "image/jpeg"
    assert b"SECRET_GPS" not in jpg_bytes
    assert b"COMMENT" not in jpg_bytes
    assert jpg_bytes.startswith(b"\xff\xd8")

    stored_png = storage.save_image(_make_png_with_metadata())
    assert stored_png.file_id.endswith(".png")
    png_bytes, png_mime = storage.read_image(stored_png.file_id)
    assert png_mime == "image/png"
    assert b"SECRET_EXIF_DATA" not in png_bytes
    assert b"PrivateUser" not in png_bytes
    assert b"IHDR" in png_bytes and b"IDAT" in png_bytes

    stored_webp = storage.save_image(_make_webp_with_exif())
    assert stored_webp.file_id.endswith(".webp")
    webp_bytes, webp_mime = storage.read_image(stored_webp.file_id)
    assert webp_mime == "image/webp"
    assert b"SECRET_WEBP_EXIF" not in webp_bytes
    assert b"xmpmeta" not in webp_bytes
    assert webp_bytes.startswith(b"RIFF") and webp_bytes[8:12] == b"WEBP"


def test_storage_rejects_oversize_empty_and_unsupported_files(tmp_path: Path) -> None:
    storage = LocalStorageBackend(media_root=tmp_path, max_upload_bytes=1024)

    with pytest.raises(MediaValidationError) as exc_empty:
        storage.save_image(b"")
    assert exc_empty.value.error_code == "MEDIA_EMPTY_FILE"

    with pytest.raises(MediaValidationError) as exc_large:
        storage.save_image(b"\xff\xd8\xff" + b"a" * 1025)
    assert exc_large.value.error_code == "MEDIA_FILE_TOO_LARGE"
    assert exc_large.value.status_code == 413

    with pytest.raises(MediaValidationError) as exc_pdf:
        storage.save_image(b"%PDF-1.7\nfake-pdf-payload")
    assert exc_pdf.value.error_code == "MEDIA_UNSUPPORTED_TYPE"

    with pytest.raises(MediaValidationError) as exc_corrupt:
        storage.save_image(b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01")
    assert exc_corrupt.value.error_code == "MEDIA_CORRUPT_IMAGE"


def test_storage_rejects_path_traversal_and_non_uuid_ids(tmp_path: Path) -> None:
    storage = LocalStorageBackend(media_root=tmp_path, max_upload_bytes=1024 * 1024)
    (tmp_path / "secret.txt").write_text("do-not-leak", encoding="utf-8")

    for bad_id in (
        "../secret.txt",
        "..\\secret.txt",
        "secret.txt",
        f"{uuid.uuid4()}.txt",
        f"{uuid.uuid4()}.jpg",
    ):
        with pytest.raises(NotFoundError) as exc:
            storage.read_image(bad_id)
        assert exc.value.error_code == "MEDIA_NOT_FOUND"
        assert str(tmp_path) not in exc.value.detail
