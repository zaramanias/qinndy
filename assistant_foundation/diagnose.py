"""Local OCR + existing parser/extractor, no service/DB/merchant lookup writes."""
import argparse
import json
from dataclasses import asdict
from ocr import recognize_receipt
from receipt_parser import parse_receipt
from receipt_items import extract_receipt_items
from receipt_item_services import service_kind
from assistant_foundation.verification import verify


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('image')
    args=parser.parse_args()
    lines=recognize_receipt(args.image)
    receipt=parse_receipt(lines,merchant_lookup=lambda _: None)
    extraction=extract_receipt_items(lines,total=receipt.total)
    print(json.dumps({'ocr_geometry':getattr(lines,'geometry',None),'receipt':asdict(receipt),'warnings':extraction.warnings,
        'service_lines':[{'raw':line,'kind':service_kind(line)} for line in lines if service_kind(line)],
        'items':[{'raw':item.raw_text,'parsed_product':item.name,
                  **verify(item,extraction,lines)} for item in extraction.items if item.kind=='product']},
        ensure_ascii=False,indent=2,default=str))


if __name__=='__main__': main()
