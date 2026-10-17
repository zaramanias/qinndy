"""Small scoped expense calculations for MVP; no SQL, provider or item inference.

UNKNOWN currency rows are excluded from monetary results with coverage.
Known currencies are never combined; snapshots are not OCR verification.
Inputs/IDs are internal backend contracts.
"""
from dataclasses import asdict, dataclass
from datetime import date
from decimal import Decimal, ROUND_HALF_UP, localcontext
import json
import re
from typing import Literal

from categories import normalize_category
from .service import alias_key, decimal_value
from .evidence_reader import EvidenceReader, EvidenceReadError, _number, _page
from .evidence_models import ExpenseEvidence
from .currency_policy import expense_denomination as denomination

MAX_CURRENCIES = 20
MAX_TRACE_IDS = 20
MAX_OUTPUT_BYTES = 96 * 1024


class CalculationError(ValueError):
    """Safe machine code; no raw DB exception/content."""


@dataclass(frozen=True)
class Period:
    date_from: str
    date_to_exclusive: str


@dataclass(frozen=True)
class Filters:
    merchant: str | None
    category: str | None
    merchant_match: str = 'NFKC_casefold_whitespace_exact'


@dataclass(frozen=True)
class Exclusion:
    reason: str
    count: int
    expense_ids_sample: tuple[int, ...]


@dataclass(frozen=True)
class Coverage:
    matched_records: int
    expense_count: int
    money_included_records: int
    money_excluded_records: int
    count_excluded_records: int
    exclusions: tuple[Exclusion, ...]
    receipt_reference_count: int
    complete_for_selected_record_scan: bool = True
    complete_history: Literal[False] = False
    item_completeness: Literal['NOT_ASSESSED'] = 'NOT_ASSESSED'
    eligibility_policy: str = 'current_bound_expense_nonnegative_known_currency_v2'
    limitations: tuple[str, ...] = ('RECORDED_EXPENSES_ONLY', 'ITEM_COMPLETENESS_NOT_CLAIMED')


@dataclass(frozen=True)
class CurrencyTotal:
    currency: str | None
    currency_state: Literal['VERIFIED', 'APPLICATION_RECORD', 'UNKNOWN']
    value: str
    count: int
    expense_ids_sample: tuple[int, ...]
    trace_truncated: bool
    basis: Literal['RECORDED_EXPENSE_TOTALS', 'RECORDED_NOMINAL_AMOUNTS']
    currency_source: str = 'verified_evidence'


@dataclass(frozen=True)
class SpendingSummary:
    period: Period
    filters: Filters
    totals: tuple[CurrencyTotal, ...]
    coverage: Coverage
    schema_version: str = 'expense-calculations-v1'


@dataclass(frozen=True)
class RankedExpense:
    expense: ExpenseEvidence
    recorded_amount: str
    rank_within_currency: int


@dataclass(frozen=True)
class CurrencyRanking:
    currency: str | None
    currency_state: Literal['VERIFIED', 'APPLICATION_RECORD', 'UNKNOWN']
    rows: tuple[RankedExpense, ...]
    total_eligible_records: int
    has_more: bool
    next_offset: int | None
    currency_source: str = 'verified_evidence'


@dataclass(frozen=True)
class TopExpenses:
    summary: SpendingSummary
    rankings: tuple[CurrencyRanking, ...]
    limit_per_currency: int
    offset_per_currency: int
    ranking_policy: str = 'separate_currency_rankings; UNKNOWN_excluded'


@dataclass(frozen=True)
class ExpenseGroup:
    key: str
    label: str
    totals: tuple[CurrencyTotal, ...]
    coverage: Coverage


@dataclass(frozen=True)
class GroupedSpending:
    summary: SpendingSummary
    group_by: Literal['merchant', 'category']
    groups: tuple[ExpenseGroup, ...]
    total_groups: int
    limit: int
    offset: int
    has_more: bool
    next_offset: int | None
    group_order: str = 'normalized_key_ascending; not_cross_currency_spend_rank'


@dataclass(frozen=True)
class RankedGroup:
    key: str
    label: str
    total: CurrencyTotal


@dataclass(frozen=True)
class LargestGroups:
    summary: SpendingSummary
    group_by: Literal['merchant', 'category']
    groups: tuple[RankedGroup, ...]
    limit_per_currency: int
    ranking_policy: str = 'separate_currency_rankings; UNKNOWN_excluded'


@dataclass(frozen=True)
class CurrencyChange:
    currency: str | None
    currency_state: Literal['VERIFIED', 'APPLICATION_RECORD', 'UNKNOWN']
    first_value: str
    second_value: str
    difference: str
    change_percent: str | None
    percentage_unavailable_reason: str | None
    basis: str
    currency_source: str = 'verified_evidence'


@dataclass(frozen=True)
class PeriodComparison:
    first: SpendingSummary
    second: SpendingSummary
    changes: tuple[CurrencyChange, ...]
    expense_count_difference: int
    consistency: str = 'both_periods_in_same_read_snapshot'


def _filter(value, *, merchant=False):
    if value is None:
        return None
    if type(value) is not str or not value.strip() or len(value.encode()) > 128:
        raise CalculationError('invalid_filter')
    return alias_key(value) if merchant else normalize_category(value.strip())


def _output(result):
    if len(json.dumps(asdict(result), ensure_ascii=False, allow_nan=False).encode()) > MAX_OUTPUT_BYTES:
        raise CalculationError('output_limit_exceeded')
    return result


def _currency(row):
    try:
        return denomination(row.currency)[0]
    except ValueError:
        raise CalculationError('invalid_currency_configuration_or_evidence') from None


def _currency_metadata(entries):
    sources = {denomination(row.currency)[2] for row, _ in entries}
    if sources == {'verified_evidence'}:
        return 'VERIFIED', 'verified_evidence'
    if 'ACCOUNT_PRIMARY' in sources:
        return 'APPLICATION_RECORD', 'ACCOUNT_PRIMARY' if len(sources) == 1 else 'application_and_verified_evidence'
    return 'UNKNOWN', 'unknown'


def _classify(row, period):
    if row.provenance.integrity != 'BOUND' or row.date.status not in ('APPLICATION_RECORD','VERIFIED'):
        return None, False, 'unbound_expense_record'
    try:
        if date.fromisoformat(row.date.value).isoformat() != row.date.value or not period.date_from <= row.date.value < period.date_to_exclusive:
            raise ValueError()
    except (TypeError, ValueError):
        return None, False, 'invalid_purchase_date'
    if row.amount.status not in ('APPLICATION_RECORD','VERIFIED'):
        return None, True, 'amount_not_application_or_verified_record'
    if _number(row.amount.value, signed=True) is None:
        return None, True, 'amount_missing_or_invalid'
    amount = decimal_value(row.amount.value)  # existing finite Decimal helper
    if amount < 0:
        return None, True, 'negative_amount_unsupported'
    return amount, True, None


def _currency_order(currency):
    return (currency is None, currency or '')


def _total(currency, entries):
    ids = sorted(r.expense_id for r, amount in entries)
    value = sum((amount for row, amount in entries), Decimal(0))
    state, source = _currency_metadata(entries)
    return CurrencyTotal(currency, state, format(value,'f'), len(entries),
                         tuple(ids[:MAX_TRACE_IDS]), len(ids)>MAX_TRACE_IDS,
                         'RECORDED_EXPENSE_TOTALS' if currency else 'RECORDED_NOMINAL_AMOUNTS', source)


def _summarize(rows, period, filters):
    buckets = {}
    excluded = {}
    expense_count = 0
    receipts = 0
    for row in rows:
        amount, counted, reason = _classify(row, period)
        expense_count += int(counted)
        receipts += int(counted and row.receipt_reference)
        if reason is None:
            try:
                currency = _currency(row)
                if currency is None:
                    reason = 'unknown_expense_currency'
            except CalculationError:
                reason = 'invalid_verified_currency' if row.currency.status == 'VERIFIED' else 'invalid_application_currency'
        if reason is not None:
            excluded.setdefault(reason, []).append(row.expense_id)
        else:
            buckets.setdefault(currency, []).append((row, amount))
    if len(buckets) > MAX_CURRENCIES:
        raise CalculationError('currency_group_limit_exceeded')
    included = sum(len(entries) for entries in buckets.values())
    limitations = ['RECORDED_EXPENSES_ONLY','ITEM_COMPLETENESS_NOT_CLAIMED']
    if None in buckets:
        limitations.append('UNKNOWN_CURRENCY_NOMINAL_ONLY; NOT_VERIFIED_MONETARY_TOTAL')
    if 'unknown_expense_currency' in excluded:
        limitations.append('UNKNOWN_CURRENCY_EXCLUDED')
    if len(buckets) > 1:
        limitations.append('NO_COMBINED_TOTAL_OR_CROSS_CURRENCY_RANK')
    if any(reason != 'unknown_expense_currency' for reason in excluded):
        limitations.append('INELIGIBLE_AMOUNTS_EXCLUDED; TOTALS_ARE_PARTIAL')
    coverage = Coverage(len(rows), expense_count, included, len(rows)-included, len(rows)-expense_count,
                        tuple(Exclusion(reason,len(ids),tuple(sorted(ids)[:MAX_TRACE_IDS])) for reason,ids in sorted(excluded.items())),
                        receipts, limitations=tuple(limitations))
    totals = tuple(_total(currency, buckets[currency]) for currency in sorted(buckets, key=_currency_order))
    return SpendingSummary(period, filters, totals, coverage), buckets


class ExpenseCalculations:
    """Backend supplies an authenticated EvidenceReader; model cannot set scope.

    Explicit expense currency comes from its DTO, never from model overrides.
    Absent currency is excluded from monetary calculations, never defaulted.
    Source DTOs remain unchanged; item currency is never propagated to expense totals. No writes.
    """
    def __init__(self, reader):
        if not isinstance(reader, EvidenceReader):
            raise CalculationError('authenticated_evidence_reader_required')
        self._reader = reader

    def _read(self, periods, merchant, category):
        filters = Filters(_filter(merchant, merchant=True), _filter(category))
        # Reader owns SQL, owner, bounds and snapshot. All calculations use DTOs.
        snapshots = self._reader.expense_periods_for_calculation(tuple((p.date_from,p.date_to_exclusive) for p in periods))
        selected = tuple(tuple(row for row in rows
                               if (filters.merchant is None or alias_key(row.merchant.value or '') == filters.merchant)
                               and (filters.category is None or normalize_category(row.category.value or '') == filters.category))
                         for rows in snapshots)
        return filters, selected

    def summarize_spending(self, date_from, date_to, *, merchant=None, category=None):
        period = Period(date_from,date_to)
        filters, (rows,) = self._read((period,),merchant,category)
        with localcontext() as ctx:
            ctx.prec = 64
            summary, _ = _summarize(rows,period,filters)
            return _output(summary)

    def top_expenses(self, date_from, date_to, *, merchant=None, category=None, limit=10, offset=0):
        _page(limit,offset)
        period = Period(date_from,date_to)
        filters, (rows,) = self._read((period,),merchant,category)
        with localcontext() as ctx:
            ctx.prec = 64
            summary, buckets = _summarize(rows,period,filters)
            rankings = []
            for currency in sorted(buckets,key=_currency_order):
                ranked = sorted(buckets[currency],key=lambda x:(-x[1],x[0].date.value,x[0].expense_id))
                page = tuple(RankedExpense(row,format(amount,'f'),offset+i+1) for i,(row,amount) in enumerate(ranked[offset:offset+limit]))
                more = offset+len(page) < len(ranked)
                state, source = _currency_metadata(buckets[currency])
                rankings.append(CurrencyRanking(currency,state,page,len(ranked),more,offset+len(page) if more else None,source))
            return _output(TopExpenses(summary,tuple(rankings),limit,offset))

    def group_spending(self, date_from, date_to, *, group_by, merchant=None, category=None, limit=20, offset=0):
        _page(limit,offset)
        if group_by not in ('merchant','category'):
            raise CalculationError('invalid_group_by')
        period = Period(date_from,date_to)
        filters, (rows,) = self._read((period,),merchant,category)
        groups = {}
        for row in rows:
            label = row.merchant.value if group_by == 'merchant' else normalize_category(row.category.value or '')
            key = alias_key(label or '') if group_by == 'merchant' else label
            groups.setdefault(key,[]).append(row)
        with localcontext() as ctx:
            ctx.prec = 64
            summary, _ = _summarize(rows,period,filters)
            keys = sorted(groups)
            page = []
            for key in keys[offset:offset+limit]:
                group_summary, _ = _summarize(groups[key],period,filters)
                label = min(r.merchant.value or '' for r in groups[key]) if group_by == 'merchant' else key
                page.append(ExpenseGroup(key,label,group_summary.totals,group_summary.coverage))
            more = offset+len(page) < len(keys)
            return _output(GroupedSpending(summary,group_by,tuple(page),len(keys),limit,offset,more,offset+len(page) if more else None))

    def compare_periods(self, first_from, first_to, second_from, second_to, *, merchant=None, category=None):
        periods = (Period(first_from,first_to),Period(second_from,second_to))
        filters, rows = self._read(periods,merchant,category)
        with localcontext() as ctx:
            ctx.prec = 64
            first,_ = _summarize(rows[0],periods[0],filters)
            second,_ = _summarize(rows[1],periods[1],filters)
            a = {x.currency:x for x in first.totals}
            b = {x.currency:x for x in second.totals}
            changes = []
            unknown = any(x.reason == 'unknown_expense_currency' for summary in (first, second) for x in summary.coverage.exclusions)
            comparable = not unknown and (a.keys() == b.keys() or not a or not b)
            # Empty period is a real zero only when no monetary rows were excluded.
            comparable = comparable and not (first.coverage.money_excluded_records or second.coverage.money_excluded_records)
            for currency in sorted(a.keys() | b.keys(),key=_currency_order) if comparable else ():
                av = Decimal(a[currency].value) if currency in a else Decimal(0)
                bv = Decimal(b[currency].value) if currency in b else Decimal(0)
                delta = bv-av
                reason = 'unknown_currency_nominal_only' if currency is None else 'zero_base' if av == 0 else None
                percent = None if reason else format((delta/av*100).quantize(Decimal('0.01'),rounding=ROUND_HALF_UP),'f')
                parts = [x[currency] for x in (a,b) if currency in x]
                state = 'APPLICATION_RECORD' if any(x.currency_state == 'APPLICATION_RECORD' for x in parts) else 'VERIFIED'
                source = parts[0].currency_source if len({x.currency_source for x in parts}) == 1 else 'application_and_verified_evidence'
                changes.append(CurrencyChange(currency,state,format(av,'f'),format(bv,'f'),
                                              format(delta,'f'),percent,reason,
                                              'RECORDED_EXPENSE_TOTALS' if currency else 'RECORDED_NOMINAL_AMOUNTS',source))
            return _output(PeriodComparison(first,second,tuple(changes),second.coverage.expense_count-first.coverage.expense_count))

    def largest_spending_groups(self, date_from, date_to, *, group_by, merchant=None, category=None, limit=1):
        """MVP 'what did I spend most on': rank ALL scoped groups before limiting.

        Do not infer the winner from a lexical/paginated group page or ask the LLM
        to add amounts. Same eligibility, snapshot, currency and workload policy.
        """
        _page(limit,0)
        if group_by not in ('merchant','category'):
            raise CalculationError('invalid_group_by')
        period = Period(date_from,date_to)
        filters, (rows,) = self._read((period,),merchant,category)
        grouped = {}
        for row in rows:
            label = row.merchant.value or '' if group_by == 'merchant' else normalize_category(row.category.value or '')
            key = alias_key(label) if group_by == 'merchant' else label
            grouped.setdefault(key,[]).append(row)
        with localcontext() as ctx:
            ctx.prec = 64
            summary, _ = _summarize(rows,period,filters)
            ranks = {}
            for key, members in grouped.items():
                group_summary, _ = _summarize(members,period,filters)
                label = min(row.merchant.value or '' for row in members) if group_by == 'merchant' else key
                for total in group_summary.totals:
                    ranks.setdefault(total.currency,[]).append(RankedGroup(key,label,total))
            result = tuple(group for currency in sorted(ranks,key=_currency_order)
                           for group in sorted(ranks[currency],key=lambda g:(-Decimal(g.total.value),g.key))[:limit])
            return _output(LargestGroups(summary,group_by,result,limit))
