"""Сохраняет геометрию шапки отдельно от порядка строк чека."""
from statistics import median
from merchant_parser import infer_merchant


class ReceiptLines(list):
    def __init__(self, lines, logo_candidates=(), *, raw_ocr="", geometry=None):
        super().__init__(lines)
        self.logo_candidates = list(logo_candidates)
        # Original Vision text, before stripping, sorting or grouping blocks.
        self.raw_ocr = raw_ocr
        # Optional original OCR coordinates; no inferred coordinates for legacy/Paddle data.
        self.geometry = geometry


def find_logo_candidates(boxes):
    horizontal = [b for b in boxes if b['width'] > b['height'] and b['height'] > 0
                  and b.get('confidence', 1) >= 0.6 and sum(c.isalpha() for c in b['text']) >= 3]
    if not horizontal:
        return []
    top = max(b['y'] + b['height'] for b in boxes)
    bottom = min(b['y'] for b in boxes)
    cutoff = top - (top - bottom) * 0.35
    typical_height = median(b['height'] for b in horizontal)
    prominent = [b for b in horizontal if b['y'] + b['height'] / 2 >= cutoff
                 and b['height'] >= typical_height * 1.4]
    prominent.sort(key=lambda b: (-b['height'], -b['y'], b['x']))
    names = []
    for box in prominent:
        text = box['text'].strip()
        # Крупное слово «FACTURA» не является логотипом продавца.
        name, _ = infer_merchant([text])
        if name != 'Не найдено' and name not in names:
            names.append(name)
    return names


def group_observations(boxes, raw_texts, geometry_warnings=()):
    # Relative tolerance prevents adjacent rows on long receipts being merged.
    row_tolerance = median(b['height'] for b in boxes) * 0.5 if boxes else 0
    boxes.sort(key=lambda b: b['y'] + b['height'] / 2, reverse=True)
    lines, current_line, current_y = [], [], None
    line_sources = []

    for b in boxes:
        center_y = b['y'] + b['height'] / 2
        if current_y is None or abs(center_y - current_y) < row_tolerance:
            current_line.append(b)
            if current_y is None:
                current_y = center_y
        else:
            current_line.sort(key=lambda item: item['x'])
            lines.append(" ".join([item['text'] for item in current_line]))
            line_sources.append([item['source_index'] for item in current_line])
            current_line = [b]
            current_y = center_y

    if current_line:
        current_line.sort(key=lambda item: item['x'])
        lines.append(" ".join([item['text'] for item in current_line]))
        line_sources.append([item['source_index'] for item in current_line])

    return ReceiptLines(lines, find_logo_candidates(boxes), raw_ocr="\n".join(raw_texts),
                        geometry={"schema": "vision-observations-v1", "coordinates": "normalized-bottom-left",
                                  "observations": sorted(boxes, key=lambda b: b["source_index"]),
                                  "line_sources": line_sources, "warnings": geometry_warnings})
