"""OCR engine adapters (RapidOCR ONNX, PaddleOCR, and Tesseract) with graceful availability detection."""

from dataclasses import dataclass
import os
from pathlib import Path
import shutil
from typing import List, Optional

import cv2
import numpy as np

from src.ocr.text_merger import merge_adjacent_ocr_tokens


@dataclass
class OCRDetection:
    page_number: int
    raw_text: str
    confidence: float
    bbox: List[float]  # [x0, y0, x1, y1]
    position: List[float]  # [cx, cy]
    extraction_method: str = "ocr"
    layer: Optional[str] = None


class BaseOCREngine:
    name: str = "base"

    def extract_text(self, image_path: Path, page_number: int = 1) -> List[OCRDetection]:
        raise NotImplementedError


class RapidOCREngine(BaseOCREngine):
    """Pure-Python PaddleOCR ONNX engine via rapidocr-onnxruntime (supports English + CJK)."""

    name: str = "rapidocr"

    def __init__(self):
        from rapidocr_onnxruntime import RapidOCR

        self._ocr = RapidOCR()

    def extract_text(self, image_path: Path, page_number: int = 1) -> List[OCRDetection]:
        img = cv2.imread(str(image_path), cv2.IMREAD_GRAYSCALE)
        if img is None:
            return []

        h, w = img.shape[:2]
        # Upscale & mildly enhance light-gray blueprint annotations so thin/faint room names are captured
        scale = 1.5 if min(h, w) < 1600 else 1.0
        proc = cv2.resize(img, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC) if scale != 1.0 else img
        norm = np.clip(proc.astype(np.float32) / 235.0, 0.0, 1.0)
        enhanced = (np.power(norm, 1.65) * 255.0).astype(np.uint8)

        result, _elapse = self._ocr(enhanced)
        detections: List[OCRDetection] = []
        if not result:
            return detections
        for item in result:
            box, text, score = item[0], item[1], item[2]
            raw = (text or "").strip()
            if not raw:
                continue
            xs = [float(pt[0]) / scale for pt in box]
            ys = [float(pt[1]) / scale for pt in box]
            x0, y0, x1, y1 = min(xs), min(ys), max(xs), max(ys)
            detections.append(
                OCRDetection(
                    page_number=page_number,
                    raw_text=raw,
                    confidence=round(float(score), 3),
                    bbox=[round(x0, 2), round(y0, 2), round(x1, 2), round(y1, 2)],
                    position=[round((x0 + x1) / 2.0, 2), round((y0 + y1) / 2.0, 2)],
                    extraction_method="ocr_rapidocr",
                )
            )
        return merge_adjacent_ocr_tokens(detections)


class TesseractOCREngine(BaseOCREngine):
    name: str = "tesseract"

    def __init__(self, tesseract_cmd: str):
        import pytesseract

        pytesseract.pytesseract.tesseract_cmd = tesseract_cmd
        self._pytesseract = pytesseract

    def extract_text(self, image_path: Path, page_number: int = 1) -> List[OCRDetection]:
        img = cv2.imread(str(image_path), cv2.IMREAD_GRAYSCALE)
        if img is None:
            return []

        data = self._pytesseract.image_to_data(
            img,
            output_type=self._pytesseract.Output.DICT,
            config="--psm 6",
        )
        detections: List[OCRDetection] = []
        n_items = len(data.get("text", []))
        for i in range(n_items):
            text = (data["text"][i] or "").strip()
            if not text:
                continue
            try:
                conf_raw = float(data["conf"][i])
            except (TypeError, ValueError):
                conf_raw = -1.0
            if conf_raw < 0:
                continue
            conf = round(max(0.0, min(1.0, conf_raw / 100.0)), 3)
            x = float(data["left"][i])
            y = float(data["top"][i])
            w = float(data["width"][i])
            h = float(data["height"][i])
            detections.append(
                OCRDetection(
                    page_number=page_number,
                    raw_text=text,
                    confidence=conf,
                    bbox=[x, y, x + w, y + h],
                    position=[round(x + w / 2.0, 2), round(y + h / 2.0, 2)],
                    extraction_method="ocr_tesseract",
                )
            )
        return detections


class PaddleOCREngine(BaseOCREngine):
    name: str = "paddleocr"

    def __init__(self):
        from paddleocr import PaddleOCR

        self._ocr = PaddleOCR(use_angle_cls=True, lang="en", show_log=False)

    def extract_text(self, image_path: Path, page_number: int = 1) -> List[OCRDetection]:
        result = self._ocr.ocr(str(image_path), cls=True)
        detections: List[OCRDetection] = []
        if not result:
            return detections
        for page_items in result:
            if not page_items:
                continue
            for item in page_items:
                box, (text, conf) = item[0], item[1]
                raw = (text or "").strip()
                if not raw:
                    continue
                xs = [float(pt[0]) for pt in box]
                ys = [float(pt[1]) for pt in box]
                x0, y0, x1, y1 = min(xs), min(ys), max(xs), max(ys)
                detections.append(
                    OCRDetection(
                        page_number=page_number,
                        raw_text=raw,
                        confidence=round(float(conf), 3),
                        bbox=[x0, y0, x1, y1],
                        position=[round((x0 + x1) / 2.0, 2), round((y0 + y1) / 2.0, 2)],
                        extraction_method="ocr_paddleocr",
                    )
                )
        return detections


def _find_tesseract_binary() -> Optional[str]:
    env_cmd = os.environ.get("TESSERACT_CMD")
    if env_cmd and Path(env_cmd).exists():
        return env_cmd
    on_path = shutil.which("tesseract")
    if on_path:
        return on_path
    for candidate in [
        r"C:\Program Files\Tesseract-OCR\tesseract.exe",
        r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
    ]:
        if Path(candidate).exists():
            return candidate
    return None


_CACHED_OCR_ENGINE: Optional[BaseOCREngine] = None


def get_available_ocr_engine() -> Optional[BaseOCREngine]:
    """Return RapidOCR ONNX (cached), PaddleOCR, or Tesseract if available, else None."""
    global _CACHED_OCR_ENGINE
    if _CACHED_OCR_ENGINE is not None:
        return _CACHED_OCR_ENGINE

    try:
        import rapidocr_onnxruntime  # noqa: F401

        _CACHED_OCR_ENGINE = RapidOCREngine()
        return _CACHED_OCR_ENGINE
    except Exception:
        pass

    try:
        import paddleocr  # noqa: F401

        _CACHED_OCR_ENGINE = PaddleOCREngine()
        return _CACHED_OCR_ENGINE
    except Exception:
        pass

    tess_bin = _find_tesseract_binary()
    if tess_bin:
        try:
            _CACHED_OCR_ENGINE = TesseractOCREngine(tess_bin)
            return _CACHED_OCR_ENGINE
        except Exception:
            pass

    return None
