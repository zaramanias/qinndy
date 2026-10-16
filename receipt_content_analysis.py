"""Offline experimental composition analysis. No production imports/side effects."""
from collections import Counter
from dataclasses import dataclass
from decimal import Decimal

from item_classifier import classify_item, ItemClassification
from receipt_items import ItemExtraction, ReceiptItem
from receipt_item_category import CategoryProposal, propose_item_category


@dataclass
class ClassifiedItem:
    item: ReceiptItem
    classification: ItemClassification
    included: bool
    exclusions: list[str]


@dataclass(frozen=True)
class ContextRequest:
    product_type: str
    question: str
    options: tuple[str, ...]
    type_total: Decimal
    recognized_type_total: Decimal
    unknown_type_total: Decimal
    provisional: bool


def _context_request(rows, extraction, proposal):
    # Independent diagnostic type totals; never pass them as financial categories.
    if proposal is None or proposal.category is not None:
        return None
    total = extraction.receipt_total
    if total is None or total <= 0:
        return None
    totals = {}
    eligible_count = 0
    for row in rows:
        # Purpose ambiguity is allowed; amount/source/extractor ambiguity is not.
        if (row.classification.product_type is None or row.item.amount is None
                or row.item.amount < 0
                or any(reason != 'ambiguous_purchase_purpose' for reason in row.exclusions)):
            continue
        kind = row.classification.product_type
        totals[kind] = totals.get(kind, Decimal('0')) + row.item.amount
        eligible_count += 1
    recognized = sum(totals.values(), Decimal('0'))
    unknown = total - recognized
    if not totals or unknown < 0:
        return None
    leader = max(totals, key=totals.get)
    leading = totals[leader]
    complete = bool(rows) and extraction.reconciled is True and eligible_count == len(rows)
    if complete:
        dominant = unknown == 0 and leading > Decimal('0.60') * total
    else:
        dominant = (recognized > unknown
                    and leading > Decimal('0.60') * recognized
                    and leading > unknown)
    # Other purpose questions are intentionally not invented in this experiment.
    if not dominant or leader != 'stationery':
        return None
    return ContextRequest(
        leader, 'Похоже, вы купили канцтовары.\nК какой категории отнести покупку?',
        ('school', 'work', 'home', 'other'), leading, recognized, unknown, not complete,
    )


@dataclass
class ContentAnalysis:
    items: list[ClassifiedItem]
    category_totals: dict[str, Decimal]
    unknown_total: Decimal | None
    all_items_reliable: bool
    proposal: CategoryProposal | None
    explanation: str
    warnings: list[str]
    needs_context: ContextRequest | None = None


_EXPLANATIONS = {
    'complete_majority': 'Все позиции надёжны; ведущая категория составляет строго больше 60% полной суммы.',
    'partial_majority': 'Предварительно: recognized > unknown; лидер > 60% recognized; лидер > unknown.',
    'recognized_not_above_unknown': 'Распределённая сумма не больше нераспределённой.',
    'leader_not_above_sixty_percent': 'Лидер не превышает 60% распределённой суммы.',
    'leader_not_above_unknown': 'Сумма ведущей категории не больше нераспределённой.',
    'no_strict_majority': 'Нет категории со строго более чем 60% полной суммы.',
}


def analyze_item_categories(extraction: ItemExtraction) -> ContentAnalysis:
    """Only unambiguous, priced, classified product rows enter category totals.

    Extractor does not link discounts to products or establish gross/net prices.
    Therefore any discount/negative row blocks allocation, rather than guessing a
    category, subtracting twice, or treating gross sums as net. Lexical proposals
    remain visible on rows. Unknown is the net receipt residual, not a category.
    """
    warnings = list(extraction.warnings)
    blockers = []
    if any(i.kind == 'discount' or (i.amount is not None and i.amount < 0) for i in extraction.items):
        blockers.append('unresolved_discount_or_negative_allocation')
    if extraction.receipt_total is not None and extraction.known_sum > extraction.receipt_total:
        blockers.append('extracted_amounts_exceed_receipt')
    usage = Counter(index for item in extraction.items for index in item.source_lines)
    rows, totals = [], {}
    for item in extraction.items:
        classification = classify_item(item.name) if item.kind == 'product' else ItemClassification(None, None, 'discount_not_a_product')
        exclusions = list(item.ambiguities)
        if item.confidence == 'low':
            exclusions.append('low_extraction_confidence')
        if classification.category_id is None:
            exclusions.append(classification.reason)
        if item.amount is None:
            exclusions.append('missing_amount')
        if not item.source_lines or any(usage[index] > 1 for index in item.source_lines):
            exclusions.append('missing_or_overlapping_source_lines')
        exclusions.extend(blockers)
        included = not exclusions
        if included:
            category = classification.category_id
            totals[category] = totals.get(category, Decimal('0')) + item.amount
        rows.append(ClassifiedItem(item, classification, included, exclusions))
    reliable = bool(rows) and extraction.reconciled is True and all(r.included for r in rows)
    proposal = None
    unknown = None
    if extraction.receipt_total is not None:
        proposal = propose_item_category(totals, extraction.receipt_total, all_items_reliable=reliable)
        unknown = proposal.unknown_total
    warnings.extend(blockers)
    if blockers:
        explanation = 'Нельзя надёжно распределить net-суммы: ' + ', '.join(blockers) + '. Существующая категория остаётся fallback.'
    elif proposal is None:
        explanation = 'Полная сумма чека отсутствует; существующая категория остаётся fallback.'
    else:
        explanation = _EXPLANATIONS.get(proposal.reason, proposal.reason)
        if proposal.category is None:
            explanation += ' Существующая категория остаётся fallback; нужна ручная проверка.'
    return ContentAnalysis(rows, totals, unknown, reliable, proposal, explanation, warnings,
                           _context_request(rows, extraction, proposal))
