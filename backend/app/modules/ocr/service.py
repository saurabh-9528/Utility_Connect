"""OCRService coordinating quarantined media storage and OCR extraction."""

from dataclasses import dataclass

from app.modules.ocr.pipeline import OCRProvider, OCRResult, OpenCVTesseractOCRProvider
from app.modules.ocr.storage import StorageBackend, StoredMedia, get_storage_backend


@dataclass(frozen=True, slots=True)
class OCRIntakeResult:
    """Combined quarantined storage metadata and OCR extraction result."""

    media: StoredMedia
    ocr: OCRResult


class OCRService:
    """High-level service for storing meter photos and running OCR extraction."""

    @staticmethod
    def ingest_and_extract(
        raw_bytes: bytes,
        *,
        storage: StorageBackend | None = None,
        provider: OCRProvider | None = None,
    ) -> OCRIntakeResult:
        """Validate/strip/store `raw_bytes`, then run OCR on the sanitized image."""
        backend = storage if storage is not None else get_storage_backend()
        ocr_provider = provider if provider is not None else OpenCVTesseractOCRProvider()

        stored = backend.save_image(raw_bytes)
        cleaned_bytes, _ = backend.read_image(stored.file_id)
        ocr_result = ocr_provider.extract_reading(cleaned_bytes)
        return OCRIntakeResult(media=stored, ocr=ocr_result)
