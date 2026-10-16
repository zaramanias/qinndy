"""Lazy OCR selection: importing this module never loads native engines."""
import os
import sys
from ocr_layout import ReceiptLines


def server_ocr_available() -> bool:
    engine = os.environ.get("QINNDY_OCR_ENGINE", "apple" if sys.platform == "darwin" else "")
    return (engine == "apple" and sys.platform == "darwin") or engine == "paddle"


def recognize_receipt(image_path: str) -> ReceiptLines:
    engine = os.environ.get("QINNDY_OCR_ENGINE", "apple" if sys.platform == "darwin" else "")
    if engine == "apple":
        from ocr_apple import ocr_apple_vision_grouped
        result = ocr_apple_vision_grouped(image_path)
        return result if isinstance(result, ReceiptLines) else ReceiptLines(result)
    if engine == "paddle":
        from ocr_paddle import paddle_ocr
        return paddle_ocr(image_path)
    raise ValueError("Set QINNDY_OCR_ENGINE=apple|paddle (Linux requires explicit paddle selection)")
