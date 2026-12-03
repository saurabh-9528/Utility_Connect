"""OpenCV preprocessing and Tesseract OCR digit extraction behind `OCRProvider`."""

import importlib
import re
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Protocol

_NUMERIC_READING_RE = re.compile(r"^\d+(?:\.\d+)?$")


class OCRStatus(StrEnum):
    """Outcome status of an OCR extraction attempt."""

    EXTRACTED = "EXTRACTED"
    LOW_QUALITY = "LOW_QUALITY"
    UNREADABLE = "UNREADABLE"
    CORRUPT_IMAGE = "CORRUPT_IMAGE"
    UNAVAILABLE = "UNAVAILABLE"


@dataclass(frozen=True, slots=True)
class OCRResult:
    """Normalized output from an `OCRProvider`."""

    extracted_value: str | None
    confidence: float
    is_blurry: bool
    blur_score: float | None
    status: OCRStatus
    reason: str | None = None


class OCRProvider(Protocol):
    """Provider interface for meter-reading OCR extraction."""

    def extract_reading(self, image_bytes: bytes) -> OCRResult:
        """Preprocess `image_bytes` and extract a numeric meter reading + confidence."""
        ...


def _parse_tesseract_data(data: dict[str, Any]) -> tuple[str | None, float]:
    """Extract numeric reading candidate and normalized mean confidence (0.00-1.00)."""
    texts = data.get("text") or []
    confs = data.get("conf") or []
    digits_parts: list[str] = []
    valid_confs: list[float] = []

    for raw_text, raw_conf in zip(texts, confs, strict=False):
        token = str(raw_text).strip()
        if not token:
            continue
        cleaned = re.sub(r"[^0-9.]", "", token)
        if not cleaned or not _NUMERIC_READING_RE.fullmatch(cleaned):
            continue
        try:
            conf_val = float(raw_conf)
        except (TypeError, ValueError):
            conf_val = -1.0
        if conf_val < 0:
            continue
        digits_parts.append(cleaned)
        valid_confs.append(min(100.0, max(0.0, conf_val)) / 100.0)

    joined = "".join(digits_parts)
    if not joined or not _NUMERIC_READING_RE.fullmatch(joined):
        return None, 0.0
    mean_conf = sum(valid_confs) / len(valid_confs) if valid_confs else 0.0
    return joined, round(mean_conf, 4)


class OpenCVTesseractOCRProvider:
    """Local OpenCV preprocessing + Tesseract OCR provider with graceful degradation."""

    def __init__(
        self,
        *,
        blur_threshold: float = 80.0,
        standard_width: int = 800,
        cv2_mod: Any | None = None,
        np_mod: Any | None = None,
        pytesseract_mod: Any | None = None,
    ) -> None:
        self._blur_threshold = blur_threshold
        self._standard_width = standard_width
        self._cv2 = cv2_mod
        self._np = np_mod
        self._pytesseract = pytesseract_mod

    def _load_runtime(self) -> tuple[Any, Any, Any] | None:
        try:
            cv2 = self._cv2 if self._cv2 is not None else importlib.import_module("cv2")
            np = self._np if self._np is not None else importlib.import_module("numpy")
            pytesseract = (
                self._pytesseract
                if self._pytesseract is not None
                else importlib.import_module("pytesseract")
            )
            return cv2, np, pytesseract
        except ImportError:
            return None

    def extract_reading(self, image_bytes: bytes) -> OCRResult:
        """Preprocess meter photo with OpenCV and run Tesseract digit OCR."""
        if not image_bytes:
            return OCRResult(
                extracted_value=None,
                confidence=0.0,
                is_blurry=False,
                blur_score=None,
                status=OCRStatus.CORRUPT_IMAGE,
                reason="Empty image buffer.",
            )

        runtime = self._load_runtime()
        if runtime is None:
            return OCRResult(
                extracted_value=None,
                confidence=0.0,
                is_blurry=False,
                blur_score=None,
                status=OCRStatus.UNAVAILABLE,
                reason="OCR runtime dependencies are unavailable.",
            )

        cv2, np, pytesseract = runtime
        try:
            buf = np.frombuffer(image_bytes, dtype=np.uint8)
            image = cv2.imdecode(buf, cv2.IMREAD_COLOR)
        except Exception:
            image = None

        if image is None or getattr(image, "size", 0) == 0:
            return OCRResult(
                extracted_value=None,
                confidence=0.0,
                is_blurry=False,
                blur_score=None,
                status=OCRStatus.CORRUPT_IMAGE,
                reason="Unable to decode image bytes.",
            )

        height, width = image.shape[:2]
        if height <= 0 or width <= 0:
            return OCRResult(
                extracted_value=None,
                confidence=0.0,
                is_blurry=False,
                blur_score=None,
                status=OCRStatus.CORRUPT_IMAGE,
                reason="Invalid image dimensions.",
            )

        if width != self._standard_width:
            scale = self._standard_width / float(width)
            target_height = max(1, int(round(height * scale)))
            resized = cv2.resize(
                image,
                (self._standard_width, target_height),
                interpolation=cv2.INTER_AREA,
            )
        else:
            resized = image

        gray = cv2.cvtColor(resized, cv2.COLOR_BGR2GRAY)
        blur_score = round(float(cv2.Laplacian(gray, cv2.CV_64F).var()), 2)
        is_blurry = blur_score < self._blur_threshold

        clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
        enhanced = clahe.apply(gray)
        denoised = cv2.bilateralFilter(enhanced, 9, 75, 75)
        thresh = cv2.adaptiveThreshold(
            denoised,
            255,
            cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
            cv2.THRESH_BINARY,
            11,
            2,
        )
        kernel = np.ones((3, 3), np.uint8)
        processed = cv2.morphologyEx(thresh, cv2.MORPH_CLOSE, kernel)

        output_dict = getattr(getattr(pytesseract, "Output", None), "DICT", "dict")
        try:
            raw_data = pytesseract.image_to_data(
                processed,
                config="--psm 7 -c tessedit_char_whitelist=0123456789.",
                output_type=output_dict,
            )
        except OSError:
            return OCRResult(
                extracted_value=None,
                confidence=0.0,
                is_blurry=is_blurry,
                blur_score=blur_score,
                status=OCRStatus.UNAVAILABLE,
                reason="Tesseract OCR binary is unavailable.",
            )
        except Exception as exc:
            if "TesseractNotFoundError" in type(exc).__name__:
                return OCRResult(
                    extracted_value=None,
                    confidence=0.0,
                    is_blurry=is_blurry,
                    blur_score=blur_score,
                    status=OCRStatus.UNAVAILABLE,
                    reason="Tesseract OCR binary is unavailable.",
                )
            return OCRResult(
                extracted_value=None,
                confidence=0.0,
                is_blurry=is_blurry,
                blur_score=blur_score,
                status=OCRStatus.UNREADABLE,
                reason="OCR engine failed to process image.",
            )

        extracted, confidence = _parse_tesseract_data(
            raw_data if isinstance(raw_data, dict) else {}
        )
        if extracted is None:
            return OCRResult(
                extracted_value=None,
                confidence=0.0,
                is_blurry=is_blurry,
                blur_score=blur_score,
                status=OCRStatus.UNREADABLE,
                reason="No numeric meter reading detected.",
            )

        status = OCRStatus.LOW_QUALITY if is_blurry else OCRStatus.EXTRACTED
        return OCRResult(
            extracted_value=extracted,
            confidence=confidence,
            is_blurry=is_blurry,
            blur_score=blur_score,
            status=status,
            reason="Image blur detected." if is_blurry else None,
        )
