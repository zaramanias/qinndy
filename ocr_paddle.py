"""Optional PaddleOCR 3 CPU adapter. Native dependencies load only on demand."""
from functools import lru_cache
from math import isfinite
import os
from statistics import median
from threading import Lock

from ocr_layout import ReceiptLines, find_logo_candidates

_lock = Lock()


@lru_cache(maxsize=2)
def _engine(mode):
    try:
        from paddleocr import PaddleOCR
    except ImportError as exc:
        raise RuntimeError('Install requirements-ocr-paddle.txt in a separate CPU environment') from exc
    return PaddleOCR(lang='es', ocr_version='PP-OCRv5', device='cpu',
                     use_doc_orientation_classify=mode == 'unwarp',
                     use_doc_unwarping=mode == 'unwarp',
                     use_textline_orientation=mode == 'unwarp')


def paddle_result_to_lines(result, *, mode='plain') -> ReceiptLines:
    """Coordinates belong to output_img, including when it has been unwarped.

    No inverse warp is available: processed coordinates must never be overlaid
    on the original image. Serialized JSON omits output_img; reject it.
    """
    if mode not in ('plain', 'unwarp'):
        raise ValueError('Unknown Paddle mode')
    if 'error' in result:
        raise ValueError('Paddle inference returned an error')
    image = result['doc_preprocessor_res']['output_img']
    height, width = image.shape[:2]
    if width <= 0 or height <= 0:
        raise ValueError('Invalid OCR image dimensions')
    texts, scores, polygons = (result[key] for key in ('rec_texts', 'rec_scores', 'rec_polys'))
    if not len(texts) == len(scores) == len(polygons):
        raise ValueError('Inconsistent Paddle recognition output')
    boxes = []
    for text, score, polygon in zip(texts, scores, polygons):
        confidence = float(score)
        points = [(float(p[0]), float(p[1])) for p in polygon]
        if (not isinstance(text, str) or len(points) < 3 or
                not isfinite(confidence) or not 0 <= confidence <= 1 or
                any(not isfinite(v) for point in points for v in point)):
            raise ValueError('Invalid Paddle recognition geometry/confidence')
        xs, ys = zip(*points)
        left, right = max(0, min(xs)), min(width, max(xs))
        top, bottom = max(0, min(ys)), min(height, max(ys))
        if right <= left or bottom <= top:
            raise ValueError('Degenerate Paddle text box')
        boxes.append(dict(text=text.strip(), confidence=confidence,
                          x=left / width, y=1 - bottom / height,
                          width=(right-left) / width, height=(bottom-top) / height))
    boxes.sort(key=lambda b: (-(b['y'] + b['height']/2), b['x']))
    tolerance = median(b['height'] for b in boxes) * .5 if boxes else 0
    rows, row, center = [], [], None
    for box in boxes:
        y = box['y'] + box['height']/2
        if center is not None and abs(y-center) >= tolerance:
            rows.append(' '.join(b['text'] for b in sorted(row, key=lambda b: b['x'])))
            row, center = [], None
        row.append(box)
        if center is None:
            center = y
    if row:
        rows.append(' '.join(b['text'] for b in sorted(row, key=lambda b: b['x'])))
    lines = ReceiptLines(rows, find_logo_candidates(boxes), raw_ocr='\n'.join(texts))
    lines.boxes = boxes
    lines.coordinate_space = 'processed' if mode == 'unwarp' else 'original'
    lines.image_size = (width, height)
    return lines


def paddle_ocr(image_path: str) -> ReceiptLines:
    mode = os.environ.get('QINNDY_PADDLE_MODE', 'plain')
    if mode not in ('plain', 'unwarp'):
        raise ValueError('QINNDY_PADDLE_MODE must be plain|unwarp')
    # Predictors are reused but never accessed concurrently by API worker threads.
    with _lock:
        results = list(_engine(mode).predict(input=image_path))
        if len(results) != 1:
            raise ValueError('Expected exactly one image result from Paddle')
        return paddle_result_to_lines(results[0], mode=mode)
