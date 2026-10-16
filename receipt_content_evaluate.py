"""Offline evaluation; annotated source alignment, never amount-based matching.

No OCR inference, DB, service, or mutation. Unverified gold is excluded, not zero.
CLI prints per-receipt JSON with counters and per-item diagnostic evidence.
"""
import argparse
from dataclasses import asdict
from decimal import Decimal
import json
from pathlib import Path

from item_classifier import classify_item
from receipt_items_diagnose import diagnose


def verified(field):
    return field.get('status') == 'verified'


def compare(field, actual, money=False):
    if not verified(field):
        return {'status': 'unscored', 'actual': actual}
    expected = field['value']
    if money:
        equal = actual is not None and Decimal(str(actual)) == Decimal(str(expected))
    else:
        equal = actual == expected
    return {'status': 'correct' if equal else 'error', 'expected': expected, 'actual': actual}



def financial_check(case, actual):
    """Report controls separately from partial item coverage; never repair amounts."""
    controls = case.get('financial_controls')
    if not controls:
        return {'status': 'unscored'}
    products = controls['products_total']
    adjustments = controls['adjustments_total']
    payable = controls['payable_total']
    if not all(verified(x) for x in (products, adjustments, payable)):
        return {'status': 'unscored'}
    expected_net = Decimal(products['value']) + Decimal(adjustments['value'])
    annotated = sum((Decimal(i['amount']) for i in case['items']
                     if i['status'] == 'verified' and i['amount'] is not None), Decimal(0))
    extracted = actual.get('extraction', {})
    return {'controls_reconcile': expected_net == Decimal(payable['value']),
            'products_total': products['value'], 'adjustments_total': adjustments['value'],
            'payable_total': payable['value'], 'annotated_products_total': annotated,
            'unannotated_products_total': Decimal(products['value']) - annotated,
            'parser_payable': compare(payable, actual['receipt'].get('total'), money=True),
            'extracted_known_sum': extracted.get('known_sum'),
            'extractor_reconciled': extracted.get('reconciled'),
            'note': 'Gross products + single receipt adjustment = payable. Payment/change excluded; partial annotations are not a complete product sum.'}


def evaluate(case, actual, lines):
    rows = actual['content_analysis']['items']
    counts = dict(found=0, missing=0, spurious=0, unscored_predictions=0,
                  amount_errors=0, ocr_affected_items=0, ocr_missing=0, alignment_ambiguous=0)
    used = set()
    details = []
    # Gold refs are manually annotated identities, not extracted/price-derived IDs.
    for gold in case['items']:
        if gold['status'] != 'verified':
            continue
        refs = set(gold.get('match_lines', gold['source_lines']))
        candidates = [(len(refs & set(row['item']['source_lines'])), index)
                      for index, row in enumerate(rows) if index not in used]
        candidates = sorted((x for x in candidates if x[0]), reverse=True)
        detail = {'name': gold['name'], 'expected_amount': gold['amount'],
                  'ocr_lines': [lines[i] for i in sorted(refs)],
                  'ocr_issue': gold.get('ocr_issue'),
                  'classifier_on_gold_name': {}}
        oracle = asdict(classify_item(gold['name']))
        for key in ('product_type', 'category_id'):
            detail['classifier_on_gold_name'][key] = compare(gold[key], oracle[key])
        if gold.get('ocr_issue'):
            counts['ocr_affected_items'] += 1
        if not candidates:
            counts['ocr_missing' if not refs else 'missing'] += 1
            detail['extraction'] = 'ocr_missing' if not refs else 'missing'
        elif len(candidates) > 1 and candidates[0][0] == candidates[1][0]:
            # Do not silently choose between split/duplicate candidates.
            counts['alignment_ambiguous'] += 1
            detail['extraction'] = 'ambiguous_alignment'
            used.update(index for _, index in candidates)
        else:
            _, index = candidates[0]
            used.add(index)
            row = rows[index]
            counts['found'] += 1
            detail.update(extraction='found', actual=row,
                          amount=compare({'status':'verified','value':gold['amount']}, row['item']['amount'], money=True),
                          classifier_on_extracted_name={key:compare(gold[key], row['classification'][key]) for key in ('product_type','category_id')})
            counts['amount_errors'] += detail['amount']['status'] == 'error'
        details.append(detail)
    # With incomplete photo coverage, unmatched outputs are unknown, not false positives.
    unverified_refs = {i for g in case['items'] if g['status'] != 'verified' for i in g['source_lines']}
    extras = []
    for index, row in enumerate(rows):
        if index in used:
            continue
        unscored = case['coverage'] != 'complete' or bool(unverified_refs & set(row['item']['source_lines']))
        counts['unscored_predictions' if unscored else 'spurious'] += 1
        extras.append({'status':'unscored' if unscored else 'spurious','actual':row})
    analysis = actual['content_analysis']
    proposal = analysis['proposal']
    category = proposal['category'] if proposal else None
    context = analysis.get('needs_context')
    context_value = {'product_type':context['product_type'], 'options':list(context['options'])} if context else None
    expected = case['expected']
    category_score = compare(expected['category'], category)
    allocation = {'status':'unscored','actual':analysis['category_totals']}
    if verified(expected['category_totals']):
        gold_totals = {k:Decimal(v) for k,v in expected['category_totals']['value'].items()}
        current = {k:Decimal(str(v)) for k,v in analysis['category_totals'].items()}
        allocation = {'status':'correct' if gold_totals == current else 'error',
                      'expected':gold_totals,'actual':current,
                      'deltas':{k:current.get(k,Decimal(0))-gold_totals.get(k,Decimal(0)) for k in sorted(gold_totals.keys()|current.keys())}}
    return {'id':case['id'],'coverage':case['coverage'],'counts':counts,
            'metadata':{key:compare(value,actual['receipt'].get(key),money=key=='total') for key,value in case['metadata'].items()},
            'items':details,'unmatched':extras,'category':category_score,
            'allocation':allocation,'unknown_total':analysis['unknown_total'],
            'experimental_financials':actual.get('extraction', {}).get('financials'),
            'needs_context':compare(expected['needs_context'],context_value),
            'context_type_total':compare(expected.get('context_type_total', {'status':'unverified'}),
                                         context.get('type_total') if context else None, money=True),
            'financial_reconciliation':financial_check(case, actual),
            'false_confident_decision':category is not None and category_score['status']=='error',
            'confidence_evaluable':verified(expected['category']),
            'explanation':analysis['explanation']}


def run(dataset):
    document = json.loads(dataset.read_text())
    outputs = []
    for case in document['cases']:
        data = json.loads((dataset.parent / case['ocr_file']).read_text())
        outputs.append(evaluate(case, diagnose(data), data['lines']))
    return outputs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('dataset', nargs='?', type=Path,
                        default=Path(__file__).parent/'evaluation/receipt_content/dataset.json')
    args = parser.parse_args()
    print(json.dumps(run(args.dataset),ensure_ascii=False,indent=2,default=str))


if __name__ == '__main__':
    main()
