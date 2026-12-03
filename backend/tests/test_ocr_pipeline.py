"""Unit tests for OpenCV + Tesseract OCRProvider pipeline and OCRService."""

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from app.modules.ocr.pipeline import OCRStatus, OpenCVTesseractOCRProvider
from app.modules.ocr.service import OCRService
from app.modules.ocr.storage import LocalStorageBackend
from tests.test_ocr_storage import _make_png_with_metadata


class _FakeArray:
    def __init__(self, height: int = 100, width: int = 200, size: int = 60000) -> None:
        self.shape = (height, width, 3)
        self.size = size


class _FakeLaplacianResult:
    def __init__(self, variance: float) -> None:
        self._variance = variance

    def var(self) -> float:
        return self._variance


def _make_fake_runtime(
    *,
    blur_variance: float = 120.0,
    tess_data: dict[str, object] | None = None,
    decode_none: bool = False,
    tess_error: Exception | None = None,
) -> tuple[MagicMock, MagicMock, MagicMock]:
    cv2 = MagicMock()
    cv2.IMREAD_COLOR = 1
    cv2.INTER_AREA = 3
    cv2.COLOR_BGR2GRAY = 6
    cv2.CV_64F = 6
    cv2.ADAPTIVE_THRESH_GAUSSIAN_C = 1
    cv2.THRESH_BINARY = 0
    cv2.MORPH_CLOSE = 3
    cv2.imdecode.return_value = None if decode_none else _FakeArray()
    cv2.resize.return_value = _FakeArray(400, 800)
    cv2.cvtColor.return_value = _FakeArray(400, 800)
    cv2.Laplacian.return_value = _FakeLaplacianResult(blur_variance)
    cv2.createCLAHE.return_value = MagicMock(apply=MagicMock(return_value=_FakeArray(400, 800)))
    cv2.bilateralFilter.return_value = _FakeArray(400, 800)
    cv2.adaptiveThreshold.return_value = _FakeArray(400, 800)
    cv2.morphologyEx.return_value = _FakeArray(400, 800)

    np = MagicMock()
    np.uint8 = "uint8"
    np.frombuffer.return_value = b"buf"
    np.ones.return_value = "kernel"

    pytesseract = MagicMock()
    pytesseract.Output = SimpleNamespace(DICT="dict")
    if tess_error is not None:
        pytesseract.image_to_data.side_effect = tess_error
    else:
        pytesseract.image_to_data.return_value = tess_data or {
            "text": ["", "1234", "5", ""],
            "conf": [-1, 90, 80, -1],
        }
    return cv2, np, pytesseract


def test_ocr_provider_degrades_gracefully_when_dependencies_missing() -> None:
    provider = OpenCVTesseractOCRProvider()
    with patch(
        "app.modules.ocr.pipeline.importlib.import_module", side_effect=ImportError("no cv2")
    ):
        res = provider.extract_reading(b"fake-bytes")
    assert res.status == OCRStatus.UNAVAILABLE
    assert res.extracted_value is None
    assert res.confidence == 0.0


def test_ocr_provider_handles_missing_tesseract_binary_and_corrupt_images() -> None:
    cv2_ok, np_ok, tess_missing = _make_fake_runtime(tess_error=OSError("tesseract not found"))
    provider_missing = OpenCVTesseractOCRProvider(
        cv2_mod=cv2_ok, np_mod=np_ok, pytesseract_mod=tess_missing
    )
    res_unavail = provider_missing.extract_reading(b"valid-bytes")
    assert res_unavail.status == OCRStatus.UNAVAILABLE

    cv2_bad, np_bad, tess_ok = _make_fake_runtime(decode_none=True)
    provider_corrupt = OpenCVTesseractOCRProvider(
        cv2_mod=cv2_bad, np_mod=np_bad, pytesseract_mod=tess_ok
    )
    res_corrupt = provider_corrupt.extract_reading(b"corrupt-bytes")
    assert res_corrupt.status == OCRStatus.CORRUPT_IMAGE
    assert provider_corrupt.extract_reading(b"").status == OCRStatus.CORRUPT_IMAGE


def test_ocr_provider_extracts_digits_flags_blur_and_handles_unreadable() -> None:
    cv2, np, tess = _make_fake_runtime(blur_variance=145.0)
    provider = OpenCVTesseractOCRProvider(cv2_mod=cv2, np_mod=np, pytesseract_mod=tess)
    res = provider.extract_reading(b"sharp-meter-image")
    assert res.status == OCRStatus.EXTRACTED
    assert res.extracted_value == "12345"
    assert res.confidence == 0.85
    assert res.is_blurry is False
    assert res.blur_score == 145.0

    cv2_b, np_b, tess_b = _make_fake_runtime(blur_variance=25.0)
    blurry_provider = OpenCVTesseractOCRProvider(
        blur_threshold=80.0, cv2_mod=cv2_b, np_mod=np_b, pytesseract_mod=tess_b
    )
    res_blur = blurry_provider.extract_reading(b"blurry-meter-image")
    assert res_blur.status == OCRStatus.LOW_QUALITY
    assert res_blur.is_blurry is True
    assert res_blur.extracted_value == "12345"

    cv2_u, np_u, tess_u = _make_fake_runtime(tess_data={"text": ["abc", "---"], "conf": [50, 40]})
    unreadable_provider = OpenCVTesseractOCRProvider(
        cv2_mod=cv2_u, np_mod=np_u, pytesseract_mod=tess_u
    )
    res_unread = unreadable_provider.extract_reading(b"unreadable-image")
    assert res_unread.status == OCRStatus.UNREADABLE
    assert res_unread.extracted_value is None


def test_ocr_service_ingest_and_extract(tmp_path: Path) -> None:
    storage = LocalStorageBackend(media_root=tmp_path, max_upload_bytes=5 * 1024 * 1024)
    cv2, np, tess = _make_fake_runtime(blur_variance=110.0)
    provider = OpenCVTesseractOCRProvider(cv2_mod=cv2, np_mod=np, pytesseract_mod=tess)

    intake = OCRService.ingest_and_extract(
        _make_png_with_metadata(),
        storage=storage,
        provider=provider,
    )
    assert intake.media.file_id.endswith(".png")
    assert intake.ocr.status == OCRStatus.EXTRACTED
    assert intake.ocr.extracted_value == "12345"
