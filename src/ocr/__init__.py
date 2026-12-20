"""OCR and text extraction package for Stage 3."""

from src.ocr.ocr_engine import (
    BaseOCREngine,
    OCRDetection,
    PaddleOCREngine,
    RapidOCREngine,
    TesseractOCREngine,
    get_available_ocr_engine,
)
from src.ocr.text_associator import associate_texts_to_rooms
from src.ocr.text_classifier import classify_text, extract_unit_hint_from_texts
from src.ocr.text_merger import merge_adjacent_ocr_tokens, normalize_english_spacing
from src.ocr.translator import has_non_ascii, translate_to_english

__all__ = [
    "BaseOCREngine",
    "OCRDetection",
    "PaddleOCREngine",
    "RapidOCREngine",
    "TesseractOCREngine",
    "associate_texts_to_rooms",
    "classify_text",
    "extract_unit_hint_from_texts",
    "get_available_ocr_engine",
    "has_non_ascii",
    "merge_adjacent_ocr_tokens",
    "normalize_english_spacing",
    "translate_to_english",
]
