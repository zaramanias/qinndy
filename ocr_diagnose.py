"""Read-only OCR/parser diagnostic; no service, database or online enrichment."""
import argparse
from dataclasses import asdict
import json
import os
from time import perf_counter
from ocr import recognize_receipt
from receipt_context import detect_receipt_context
from receipt_parser import parse_receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('image')
    parser.add_argument('--engine', choices=['apple', 'paddle'], required=True)
    parser.add_argument('--mode', choices=['plain', 'unwarp'], default='plain')
    args = parser.parse_args()
    os.environ['QINNDY_OCR_ENGINE'] = args.engine
    os.environ['QINNDY_PADDLE_MODE'] = args.mode
    start = perf_counter()
    lines = recognize_receipt(args.image)
    receipt = parse_receipt(lines, context=detect_receipt_context(lines)) if lines else None
    print(json.dumps(dict(engine=args.engine, mode=args.mode, lines=list(lines),
                         raw_ocr=lines.raw_ocr, logo_candidates=lines.logo_candidates,
                         boxes=getattr(lines, 'boxes', []),
                         coordinate_space=getattr(lines, 'coordinate_space', 'original'),
                         image_size=getattr(lines, 'image_size', None),
                         receipt=asdict(receipt) if receipt else None,
                         duration_seconds=round(perf_counter()-start, 3)), ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
