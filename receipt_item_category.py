"""Experimental category proposal from externally classified NET item totals.

Not a product classifier and not connected to receipt_parser/service. Inputs are
category sums AFTER discounts, counted exactly once upstream. There is deliberately
no separate discount argument and no second subtraction from receipt_total.
Unassigned amount is the residual, never a category. Reliability is an explicit
caller assertion, not inferred from coincidentally matching sums.
"""
from dataclasses import dataclass
from decimal import Decimal
from typing import Mapping

from categories import CANONICAL_CATEGORIES


@dataclass(frozen=True)
class CategoryProposal:
    category: str | None
    provisional: bool
    recognized_total: Decimal
    unknown_total: Decimal
    leading_category_total: Decimal
    reason: str


def propose_item_category(
    category_totals: Mapping[str, Decimal],
    receipt_total: Decimal,
    *,
    all_items_reliable: bool = False,
) -> CategoryProposal:
    """Return category=None to retain existing categorization/manual review.

    Only reliable, unambiguously categorized NET amounts belong in category_totals.
    Uncertain discount allocation must be resolved before supplying these sums;
    otherwise retain fallback. Floats/NaN/Infinity are rejected, never rounded.
    """
    values = [receipt_total, *category_totals.values()]
    if any(not isinstance(value, Decimal) for value in values):
        raise TypeError('Amounts must be Decimal')
    if any(not value.is_finite() for value in values):
        raise ValueError('Amounts must be finite')
    if any(category not in CANONICAL_CATEGORIES for category in category_totals):
        raise ValueError('Use canonical categories; unknown is a residual, not a category')
    recognized = sum(category_totals.values(), Decimal('0'))
    unknown = receipt_total - recognized
    leader = max(category_totals, key=category_totals.get, default=None)
    leading = category_totals[leader] if leader is not None else Decimal('0')

    def result(category=None, provisional=False, reason='fallback'):
        return CategoryProposal(category, provisional, recognized, unknown, leading, reason)

    if receipt_total <= 0 or any(value < 0 for value in category_totals.values()):
        return result(reason='nonpositive_receipt_or_negative_category')
    if unknown < 0:
        return result(reason='recognized_exceeds_receipt')
    if all_items_reliable:
        if unknown != 0:
            return result(reason='complete_items_do_not_reconcile')
        # Multiplication avoids rounding a ratio at the strict 60% boundary.
        if leading > Decimal('0.60') * receipt_total:
            return result(leader, reason='complete_majority')
        return result(reason='no_strict_majority')
    if not recognized > unknown:
        return result(reason='recognized_not_above_unknown')
    if not leading > Decimal('0.60') * recognized:
        return result(reason='leader_not_above_sixty_percent')
    if not leading > unknown:
        return result(reason='leader_not_above_unknown')
    return result(leader, provisional=True, reason='partial_majority')
