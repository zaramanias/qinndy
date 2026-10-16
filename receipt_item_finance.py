"""Experimental monetary diagnostics. No gold, category or production imports.

Signed discount_amount <= 0; net = gross + confirmed item discounts. Printed
legacy amount is untouched. Adjacency alone never establishes a discount link.
"""
from decimal import Decimal, ROUND_HALF_UP
import re

_BALANCE = re.compile(r'^saldo\s+descontado\b')
_RECEIPT = re.compile(r'^(?:descuento|dto\.?)\s+(?:total|ticket|compra)\b')
_DISCOUNT = re.compile(r'^(?:desc\.?|descuento|dto\.?|discount)\b')
_SUMMARY = re.compile(r'^desc[.,]?\s*total\s+en\s+compra\b')
_PAYMENT = re.compile(r'^(?:[€&]\s*)?(?:efectivo|contado|entrega|tarjeta|visa|mastercard)\b')
_CHANGE = re.compile(r'^(?:[€&]\s*)?(?:dinero de cambio|cambio)\b')
_LINK = re.compile(r'^(?:descuento|dto\.?)\s+(?:articulo|art\.)\s+(\d{6,14})\b')


def receipt_adjustment_kind(normalized):
    if _BALANCE.search(normalized):
        return 'balance_redemption'
    if _RECEIPT.search(normalized):
        return 'receipt_discount'
    return None


def build_financials(source, extraction):
    from receipt_items import _normal, _PRICE, _decimal, _ARTICLE, _WEIGHT

    def read_amount(text):
        price = _PRICE.search(text)
        if price:
            return _decimal(price[1])
        # Explicit trailing minus, as printed by Alcampo; never infer missing cents.
        trailing = re.search(r'(?<![\w.,])(\d+[.,]\d{2})-\s*(?:EUR|€)?$', text, re.I)
        return -_decimal(trailing[1]) if trailing else None

    records, reasons = [], []
    payment_seen = False
    totals_seen = False
    for index, raw in enumerate(source):
        text = raw.strip()
        norm = _normal(text)
        if re.match(r'^(?:e\*\s*)?(?:total|subtotal|tot)\b', norm):
            totals_seen = True
        kind = receipt_adjustment_kind(norm)
        if _CHANGE.search(norm):
            kind = 'change'
        elif payment_seen:
            continue  # Do not re-read payment labels in the loyalty footer.
        elif _PAYMENT.search(norm):
            kind = 'payment'
        elif _SUMMARY.search(norm):
            kind = 'discount_summary'
        elif not kind and _DISCOUNT.search(norm):
            kind = 'unallocated_discount'
        if not kind:
            continue
        if kind == 'payment':
            payment_seen = True
        record = dict(kind=kind, raw_text=raw, source_lines=[index],
                      amount=read_amount(text), linked_item_index=None, reasons=[])
        if kind in ('balance_redemption', 'receipt_discount', 'unallocated_discount'):
            if record['amount'] is None or record['amount'] >= 0:
                record['reasons'].append('missing_or_nonnegative_adjustment')
            if kind == 'unallocated_discount':
                link = _LINK.match(norm)
                targets = []
                if link and not totals_seen:
                    for i, product in enumerate(extraction.items):
                        if product.kind != 'product' or not product.source_lines:
                            continue
                        first = product.source_lines[0]
                        code = _ARTICLE.match(source[first].strip())
                        if code and code[0].strip() == link[1] and product.source_lines[-1] < index:
                            targets.append(i)
                if len(targets) == 1 and not record['reasons']:
                    record['kind'] = 'item_discount'
                    record['linked_item_index'] = targets[0]
                else:
                    record['reasons'].append('no_unique_explicit_item_reference')
        records.append(record)

    # Repeated receipt deductions may be a summary, not a second deduction.
    # Without distinct references, exclude all repeated occurrences from accounting.
    for record in records:
        if record['kind'] in ('receipt_discount', 'balance_redemption'):
            same = [r for r in records if r['kind'] == record['kind'] and r['amount'] == record['amount']]
            if len(same) > 1:
                record['reasons'].append('repeated_receipt_adjustment_unverified')

    products = [i for i in extraction.items if i.kind == 'product']
    unallocated_discount = any(r['kind'] == 'unallocated_discount' for r in records)
    for index, product in enumerate(extraction.items):
        if product.kind != 'product':
            continue
        product.finance_reasons = []
        if product.amount is None or product.amount < 0:
            product.finance_reasons.append('missing_or_negative_product_price')
            product.gross_amount = None
        else:
            product.gross_amount = product.amount
        for line_index in product.source_lines:
            weight = _WEIGHT.fullmatch(source[line_index].strip())
            if weight and product.gross_amount is not None:
                calculated = (_decimal(weight[1]) * _decimal(weight[3])).quantize(Decimal('.01'), rounding=ROUND_HALF_UP)
                if calculated != product.gross_amount:
                    product.finance_reasons.append('quantity_price_mismatch')
        links = [r for r in records if r['kind'] == 'item_discount' and r['linked_item_index'] == index]
        if product.ambiguities or product.confidence == 'low':
            product.finance_reasons.append('ambiguous_product_extraction')
        if unallocated_discount:
            product.finance_reasons.append('unallocated_discount_prevents_net_assignment')
        discounts = sum((r['amount'] for r in links), Decimal(0))
        if product.gross_amount is not None and product.gross_amount + discounts < 0:
            product.finance_reasons.append('discounts_exceed_gross')
        if product.finance_reasons:
            product.discount_amount = product.net_amount = None
            for record in links:
                record['reasons'].append('target_net_unresolved')
        else:
            product.discount_amount = discounts
            product.net_amount = product.gross_amount + discounts
        product.discount_source_lines = [n for r in links for n in r['source_lines']]

    global_rows = [r for r in records if r['kind'] in ('receipt_discount', 'balance_redemption')]
    valid_global = sum((r['amount'] for r in global_rows if not r['reasons']), Decimal(0))
    known_net = sum((p.net_amount for p in products if p.net_amount is not None), Decimal(0))
    assigned = known_net + valid_global  # Linked discounts already inside net: never subtract twice.
    residual = extraction.receipt_total - assigned if extraction.receipt_total is not None else None
    reasons.extend(reason for p in products for reason in p.finance_reasons)
    reasons.extend(reason for r in records for reason in r['reasons'])
    if not products:
        reasons.append('no_product_prices')
    complete = bool(products) and all(p.net_amount is not None for p in products) and not reasons
    # Legacy sum excludes post-total receipt adjustments. Its mismatch alone can
    # be resolved by explicit global amounts in this separate monetary view.
    blocking_warnings = [w for w in extraction.warnings
                         if not (w == 'item_sum_mismatch' and global_rows
                                 and all(not r['reasons'] for r in global_rows))]
    reconciled = complete and not blocking_warnings and residual == 0
    return dict(records=records, known_product_net_total=known_net,
                receipt_adjustments_total=valid_global, accounted_payable_total=assigned,
                unallocated_amount=residual, net_reconciled=reconciled,
                reasons=list(dict.fromkeys(reasons)),
                note='Legacy amount/known_sum unchanged. Net reconciliation does not authorize category allocation.')
