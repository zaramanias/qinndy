"""Read-only item diagnostics from OCR JSON, fixture JSON, or an explicit image.

No DB/service imports. JSON input accepts grouped_lines, lines, or the saved
Paddle smoke-test summary list (entries with data.lines). Never reads expected.
"""
import argparse
from dataclasses import asdict
from decimal import Decimal
import json
from pathlib import Path

from ocr_layout import ReceiptLines
from receipt_items import extract_receipt_items
from receipt_parser import parse_receipt
from receipt_content_analysis import analyze_item_categories


def diagnose(data):
    lines = data.get('grouped_lines', data.get('lines'))
    if not isinstance(lines, list) or not all(isinstance(x, str) for x in lines):
        raise ValueError('Expected a list of OCR strings in lines/grouped_lines')
    receipt_lines = ReceiptLines(lines, data.get('logo_candidates', []))
    receipt = parse_receipt(receipt_lines)
    extraction = extract_receipt_items(receipt_lines, receipt.total)
    return dict(receipt=asdict(receipt), extraction=asdict(extraction),
                content_analysis=asdict(analyze_item_categories(extraction)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('input', type=Path)
    parser.add_argument('--image', action='store_true')
    args = parser.parse_args()
    if args.image:
        from ocr import recognize_receipt
        lines = recognize_receipt(str(args.input))
        output = diagnose(dict(lines=list(lines), logo_candidates=lines.logo_candidates))
    else:
        data = json.loads(args.input.read_text())
        if isinstance(data, list):
            output = [dict(image=r.get('image'), mode=r.get('mode'), **diagnose(r['data']))
                      for r in data if isinstance(r, dict) and r.get('data')]
        else:
            output = diagnose(data)
    print(json.dumps(output, ensure_ascii=False, indent=2,
                     default=lambda value: str(value) if isinstance(value, Decimal) else value))


if __name__ == '__main__':
    main()
