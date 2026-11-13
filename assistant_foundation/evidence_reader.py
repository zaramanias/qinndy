"""Scoped deterministic receipt evidence reads. No writes, OCR, provider or SQL API.

General field verification binds persisted writer output to immutable source and
latest parse run. This checks consistency, not an independently signed archive or
image truth. Concept authority additionally uses the existing Stage8 trust chain.
"""
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
import json
import math
from pathlib import Path
import re
import sqlite3

from .evidence_models import (
    EvidencePage, ExpenseEvidence, FieldEvidence, MonetaryEvidence, OCRLine,
    OCRObservation, Provenance, ReceiptEvidence, ReceiptItemEvidence,
)
from . import product_query
from .literal_identity import digest, encode
from .quantity_semantics import supplement

MAX_LIMIT = 50
MAX_OFFSET = 10000
MAX_DAYS = 366
MAX_CALCULATION_RECORDS = 5000
MAX_JSON_BYTES = 2 * 1024 * 1024
MAX_TEXT = 512
MAX_OUTPUT_BYTES = 96 * 1024
_TOKEN = object()
_VERSIONS = ('receipt-items-storage-v4', 'quantities-v2', 'verification-v6-local-frame')
_VERSION_CHAINS = frozenset({
    _VERSIONS,
    ('receipt-items-storage-v5-native-columns', 'quantities-v2', 'verification-v7-package-columns'),
    ('receipt-items-storage-v6-native-multiline', 'quantities-v2', 'verification-v7-package-columns'),
    ('receipt-items-storage-v7-measured-volume', 'quantities-v2', 'verification-v8-measured-volume'),
    ('receipt-items-storage-v8-native-unit-table', 'quantities-v2', 'verification-v9-native-unit-table'),
})


class EvidenceReadError(ValueError):
    """Safe machine code only; DB errors/paths/receipt content never echoed."""


@dataclass(frozen=True)
class _Scope:
    user_id: int
    token: object


def _positive_id(value):
    if type(value) is not int or not 0 < value < 2**63:
        raise EvidenceReadError('invalid_id')


def _page(limit, offset):
    if type(limit) is not int or not 1 <= limit <= MAX_LIMIT:
        raise EvidenceReadError('invalid_pagination')
    if type(offset) is not int or not 0 <= offset <= MAX_OFFSET:
        raise EvidenceReadError('invalid_pagination')


def _date_range(date_from, date_to):
    try:
        if type(date_from) is not str or type(date_to) is not str:
            raise ValueError()
        start, end = date.fromisoformat(date_from), date.fromisoformat(date_to)
        if start.isoformat() != date_from or end.isoformat() != date_to or not 0 < (end-start).days <= MAX_DAYS:
            raise ValueError()
    except ValueError:
        raise EvidenceReadError('invalid_date_range') from None


def _text(value):
    if value is None:
        return None
    if not isinstance(value, str) or len(value.encode('utf-8')) > MAX_TEXT:
        raise EvidenceReadError('evidence_too_large_or_invalid')
    return value


def _json(value):
    if not isinstance(value, str) or len(value.encode('utf-8')) > MAX_JSON_BYTES:
        return None
    try:
        def unique(pairs):
            result = {}
            for k, v in pairs:
                if k in result:
                    raise ValueError('duplicate_key')
                result[k] = v
            return result
        return json.loads(value, object_pairs_hook=unique,
                          parse_constant=lambda _: (_ for _ in ()).throw(ValueError()))
    except (ValueError, TypeError, RecursionError):
        return None


def _number(value, *, signed=False):
    pattern = r'-?\d{1,18}(?:\.\d{1,12})?' if signed else r'\d{1,18}(?:\.\d{1,12})?'
    return value if isinstance(value, str) and re.fullmatch(pattern, value) else None


def _field(parsed, name, fallback, bound, *, numeric=False, currency=False, unit=None):
    fields = parsed.get('verification', {})
    v = fields.get(name, {}) if isinstance(fields, dict) else {}
    if not isinstance(v, dict):
        v = {}
    status = v.get('status')
    stored = status if status in ('verified', 'extracted', 'unknown', 'ambiguous', 'user-corrected') else None
    value = v.get('value') if v.get('value') is not None else fallback
    if numeric:
        value = _number(value)
    elif currency:
        value = value if isinstance(value, str) and re.fullmatch('[A-Z]{3}', value) else None
    else:
        value = _text(value)
    if value is None:
        return FieldEvidence(stored_status=stored, reason='not_available', unit=unit)
    verified = bound and status == 'verified' and v.get('value') == value
    reason = v.get('reason')
    reason = reason if isinstance(reason, str) and re.fullmatch('[a-z0-9_]{1,96}', reason) else 'stored_field'
    return FieldEvidence(value, 'VERIFIED' if verified else 'PARSED', stored,
                         reason if verified else 'unverified_or_unbound', unit)


def _bounded_output(value):
    if value is not None and len(json.dumps(asdict(value), ensure_ascii=False, allow_nan=False).encode()) > MAX_OUTPUT_BYTES:
        raise EvidenceReadError('output_limit_exceeded')
    return value


def _parsed_amount(value):
    value = _number(value, signed=True)
    return FieldEvidence(value, 'PARSED' if value is not None else 'UNKNOWN',
                         reason='stored_extracted_amount_not_verified')


class EvidenceReader:
    """Construct via backend authentication dependency, never model arguments.

    Trusted Python code is the boundary (same pattern as ProductQueryService),
    not a sandbox against arbitrary in-process Python. No public endpoint added.
    """
    def __init__(self, scope, db_path, storage_root=None):
        self._scope = scope
        self._db_path = Path(db_path).resolve()
        self._storage_root = Path(storage_root).resolve() if storage_root is not None else None

    @classmethod
    def _from_authenticated_user(cls, user_id, db_path, *, storage_root=None):
        _positive_id(user_id)
        return cls(_Scope(user_id, _TOKEN), db_path, storage_root)

    @contextmanager
    def _snapshot(self):
        if not isinstance(self._scope, _Scope) or self._scope.token is not _TOKEN:
            raise EvidenceReadError('unauthorized_scope')
        _positive_id(self._scope.user_id)
        c = None
        try:
            c = sqlite3.connect(self._db_path.as_uri() + '?mode=ro', uri=True, timeout=1)
            c.row_factory = sqlite3.Row
            c.execute('PRAGMA query_only=ON')
            c.execute('BEGIN')
            steps = 0
            def progress():
                nonlocal steps
                steps += 1
                return int(steps > 1000)
            c.set_progress_handler(progress, 1000)
            yield c
        except (sqlite3.Error, OSError):
            raise EvidenceReadError('evidence_unavailable') from None
        finally:
            if c is not None:
                c.close()

    @staticmethod
    def _expense_columns(c):
        # Pre-snapshot schemas remain readable without migration or relabelling.
        columns = {row[1] for row in c.execute('PRAGMA table_info(expenses)')}
        currency = 'currency' if 'currency' in columns else 'NULL AS currency'
        source = 'currency_source' if 'currency_source' in columns else 'NULL AS currency_source'
        return f'id,date,company,category,amount,filename,{currency},{source}'

    def _expense_row(self, c, expense_id):
        # Owner check precedes ALL receipt/item/authority/filesystem reads.
        return c.execute(f'SELECT {self._expense_columns(c)} FROM expenses WHERE id=? AND user_id=?',
                         (expense_id, self._scope.user_id)).fetchone()

    @staticmethod
    def _expense(row):
        try:
            amount = Decimal(str(row['amount']))
            if not amount.is_finite():
                raise InvalidOperation()
            amount_text = format(amount, 'f')
            if _number(amount_text, signed=True) is None:
                raise InvalidOperation()
        except (InvalidOperation, ValueError):
            amount_text = None
        record = lambda value: FieldEvidence(_text(value), 'APPLICATION_RECORD', reason='current_expense_record')
        currency = FieldEvidence(reason='expense_currency_missing_or_untrusted')
        if (row['currency_source'] == 'ACCOUNT_PRIMARY' and isinstance(row['currency'], str)
                and re.fullmatch('[A-Z]{3}', row['currency'])):
            currency = FieldEvidence(row['currency'], 'APPLICATION_RECORD', 'ACCOUNT_PRIMARY',
                                     reason='account_primary_snapshot_not_ocr_verified')
        return ExpenseEvidence(
            row['id'], record(row['date']), record(row['company']), record(row['category']),
            FieldEvidence(amount_text, 'APPLICATION_RECORD' if amount_text is not None else 'UNKNOWN',
                          reason='legacy_REAL_record_not_original_decimal'),
            currency,
            bool(row['filename']) and not row['filename'].startswith('manual '),
            Provenance('expense_record', 'BOUND', reason='owner_scoped_current_record'),
        )

    def get_expense(self, expense_id):
        _positive_id(expense_id)
        with self._snapshot() as c:
            row = self._expense_row(c, expense_id)
            return _bounded_output(self._expense(row)) if row is not None else None

    def list_expenses(self, date_from, date_to, *, limit=20, offset=0):
        """ISO purchase-date interval [from,to), at most 366 days; no sums."""
        _page(limit, offset)
        _date_range(date_from, date_to)
        with self._snapshot() as c:
            rows = c.execute(f'''SELECT {self._expense_columns(c)} FROM expenses
                WHERE user_id=? AND date>=? AND date<? ORDER BY date DESC,id DESC LIMIT ? OFFSET ?''',
                (self._scope.user_id, date_from, date_to, limit+1, offset)).fetchall()
            return self._result(tuple(self._expense(r) for r in rows[:limit]), limit, offset, len(rows)>limit, True)

    def merchant_candidates(self):
        """Persisted names for this user only; capped, never a global directory."""
        with self._snapshot() as c:
            rows = c.execute('''SELECT DISTINCT company FROM expenses
                WHERE user_id=? AND company IS NOT NULL AND company!=''
                ORDER BY company LIMIT 201''', (self._scope.user_id,)).fetchall()
            if len(rows) > 200:
                raise EvidenceReadError('calculation_record_limit_exceeded')
            return tuple(r[0] for r in rows if len(r[0].encode()) <= 128)

    def expense_periods_for_calculation(self, periods):
        """Backend-only DTO input to calculations: 1..2 periods in ONE snapshot.

        Not a model wire payload. Fail explicitly over the record cap; never sum
        only a page. No item/source persistence required for expense analytics.
        """
        if type(periods) is not tuple or not 1 <= len(periods) <= 2:
            raise EvidenceReadError('invalid_periods')
        for period in periods:
            if type(period) is not tuple or len(period) != 2:
                raise EvidenceReadError('invalid_periods')
            _date_range(*period)
        with self._snapshot() as c:
            result = []
            for start, end in periods:
                rows = c.execute(f'''SELECT {self._expense_columns(c)} FROM expenses
                    WHERE user_id=? AND date>=? AND date<? ORDER BY date DESC,id DESC LIMIT ?''',
                    (self._scope.user_id, start, end, MAX_CALCULATION_RECORDS+1)).fetchall()
                if len(rows) > MAX_CALCULATION_RECORDS:
                    raise EvidenceReadError('calculation_record_limit_exceeded')
                result.append(tuple(self._expense(row) for row in rows))
            return tuple(result)

    @staticmethod
    def _tables(c):
        return {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}

    def _receipt_data(self, c, eid, tables):
        # Caller has already checked expense owner inside this snapshot.
        source = run = coverage = None
        source_row = run_row = coverage_row = None
        if 'assistant_receipt_sources' in tables:
            source_row = c.execute('SELECT substr(source_json,1,?),source_hash FROM assistant_receipt_sources WHERE expense_id=?',
                                   (MAX_JSON_BYTES+1, eid)).fetchone()
            if source_row is not None:
                candidate = _json(source_row[0])
                if isinstance(candidate, dict) and digest(source_row[0].encode()) == source_row[1]:
                    lines = candidate.get('lines')
                    if isinstance(lines, list) and len(lines) <= 2000 and all(isinstance(x, str) for x in lines):
                        source = candidate
        if 'assistant_parse_runs' in tables:
            run_row = c.execute('SELECT id,parser_version,substr(result_json,1,?) FROM assistant_parse_runs WHERE expense_id=? ORDER BY id DESC LIMIT 1',
                                (MAX_JSON_BYTES+1, eid)).fetchone()
            if run_row is not None:
                candidate = _json(run_row[2])
                if isinstance(candidate, dict):
                    run = candidate
        if 'assistant_receipt_coverage' in tables:
            coverage_row = c.execute('SELECT status,source_hash,extractor_version FROM assistant_receipt_coverage WHERE expense_id=?', (eid,)).fetchone()
            if source is not None and coverage_row is not None and coverage_row[1] == source_row[1]:
                coverage = coverage_row[0]
        return source, source_row, run, run_row, coverage, coverage_row

    def _image_status(self, row):
        filename = row['filename']
        if not filename or filename.startswith('manual '):
            return 'NO_REFERENCE'
        if self._storage_root is None:
            return 'NOT_CHECKED'
        try:
            root = (self._storage_root / str(self._scope.user_id)).resolve()
            path = (root / filename).resolve()
            if Path(filename).is_absolute() or not path.is_relative_to(root) or path == root:
                return 'MISSING'
            # Check availability only; no bytes/crop/arbitrary file retrieval.
            return 'AVAILABLE' if path.suffix.lower() in ('.jpg', '.jpeg', '.png', '.webp') and path.is_file() else 'MISSING'
        except (OSError, ValueError, RuntimeError):
            return 'MISSING'

    def get_receipt(self, expense_id):
        _positive_id(expense_id)
        with self._snapshot() as c:
            row = self._expense_row(c, expense_id)
            if row is None:
                return None
            tables = self._tables(c)
            source, sr, run, rr, coverage, cr = self._receipt_data(c, expense_id, tables)
            expense = self._expense(row)
            if not expense.receipt_reference and sr is None:
                return None
            count = None
            if 'assistant_receipt_items' in tables:
                count = c.execute('SELECT count(*) FROM assistant_receipt_items WHERE expense_id=?', (expense_id,)).fetchone()[0]
            total = _number(run.get('receipt_total')) if run else None
            match = None
            if total is not None and expense.amount.value is not None:
                match = Decimal(total) == Decimal(expense.amount.value)
            return _bounded_output(ReceiptEvidence(
                expense, expense_id, self._image_status(row),
                bool(source and isinstance(source.get('raw_ocr'), str) and source['raw_ocr']),
                bool(source and source['lines']), bool(source and isinstance(source.get('geometry'), dict)),
                count, coverage if coverage in ('partial','complete','unreliable') else 'unknown',
                FieldEvidence(total, 'PARSED' if total is not None else 'UNKNOWN', reason='parse_snapshot_not_current_expense'),
                match, Provenance('receipt_ocr', 'BOUND' if source is not None else 'UNBOUND' if sr else 'MISSING',
                                  _text(rr[1]) if rr else None, parse_run_id=rr[0] if rr else None,
                                  reason='source_hash_checked' if source else 'source_missing_or_invalid'),
            ))

    @staticmethod
    def _result(rows, limit, offset, more, available, coverage='unknown'):
        next_offset = offset+len(rows) if more and offset+len(rows) <= MAX_OFFSET else None
        return _bounded_output(EvidencePage(rows, limit, offset, more, next_offset,
                                           'AVAILABLE' if available else 'MISSING',
                                           coverage if coverage in ('partial','complete','unreliable') else 'unknown'))

    def list_items(self, expense_id, *, limit=20, offset=0):
        _positive_id(expense_id)
        _page(limit, offset)
        with self._snapshot() as c:
            if self._expense_row(c, expense_id) is None:
                return None
            return self._items_page(c, expense_id, limit, offset)

    def _items_page(self, c, expense_id, limit, offset):
        tables = self._tables(c)
        if 'assistant_receipt_items' not in tables:
            return self._result((), limit, offset, False, False)
        data = self._receipt_data(c, expense_id, tables)
        q = f'substr(q.parsed_json,1,{MAX_JSON_BYTES+1}) AS parsed_json' if 'assistant_item_quantities' in tables else 'NULL AS parsed_json'
        q_version = 'q.parser_version AS quantity_parser_version' if 'assistant_item_quantities' in tables else 'NULL AS quantity_parser_version'
        join_q = 'LEFT JOIN assistant_item_quantities q ON q.item_id=i.id' if 'assistant_item_quantities' in tables else ''
        identity_fields = ('identity_kind','namespace','registry_version','concept_id','identity_ref','alias_id',
                           'normalization_source','status','authority_manifest_hash','registry_hash','review_hash',
                           'decision_id','source_hash','evidence_json','verification_hash')
        x = ','.join('x.'+f+' AS identity_'+f for f in identity_fields) if 'occurrence_concept_identity' in tables else ','.join('NULL AS identity_'+f for f in identity_fields)
        join_x = 'LEFT JOIN occurrence_concept_identity x ON x.item_id=i.id' if 'occurrence_concept_identity' in tables else ''
        # Dynamic fragments are fixed backend schema names, never caller data.
        rows = c.execute(f'''SELECT i.*,i.id AS item_id,e.date,{q},{q_version},{x} FROM assistant_receipt_items i
            JOIN expenses e ON e.id=i.expense_id {join_q} {join_x}
            WHERE e.user_id=? AND e.id=? ORDER BY i.ordinal,i.id LIMIT ? OFFSET ?''',
            (self._scope.user_id, expense_id, limit+1, offset)).fetchall()
        authorities = product_query.historical_authorities() if any(r['identity_identity_ref'] for r in rows[:limit]) else {}
        items = tuple(self._item(r, data, authorities) for r in rows[:limit])
        return self._result(items, limit, offset, len(rows)>limit, data[0] is not None, data[4])

    def item_calculation_snapshot(self, date_from, date_to, *, merchant=None):
        """One bounded owner-scoped snapshot; never silently aggregate a page.

        At most 200 receipts / 2000 items / 200 items per receipt. Model gets
        labels later, not these internal DTOs or source OCR.
        """
        _date_range(date_from, date_to)
        from .service import alias_key
        with self._snapshot() as c:
            rows = c.execute(f'''SELECT {self._expense_columns(c)} FROM expenses
                WHERE user_id=? AND date>=? AND date<? ORDER BY id LIMIT 5001''',
                (self._scope.user_id, date_from, date_to)).fetchall()
            if len(rows) > MAX_CALCULATION_RECORDS:
                raise EvidenceReadError('calculation_record_limit_exceeded')
            rows = [r for r in rows if merchant is None or alias_key(r['company'] or '') == alias_key(merchant)]
            if len(rows) > 200:
                raise EvidenceReadError('calculation_record_limit_exceeded')
            items = []; persisted = 0
            for row in rows:
                try:
                    if date.fromisoformat(row['date']).isoformat() != row['date']:raise ValueError()
                except (ValueError,TypeError):
                    raise EvidenceReadError('invalid_purchase_date') from None
                receipt_items = []; page_size = 50
                while True:
                    try:
                        page = self._items_page(c, row['id'], page_size, len(receipt_items))
                    except EvidenceReadError as exc:
                        # Internal pages may shrink; public output bounds stay intact.
                        if str(exc) != 'output_limit_exceeded' or page_size == 1:
                            raise
                        page_size //= 2
                        continue
                    receipt_items.extend(page.rows)
                    if not page.has_more or len(receipt_items) >= 200:
                        break
                persisted += int(bool(receipt_items))
                if page.has_more or len(receipt_items) > 200:
                    raise EvidenceReadError('calculation_record_limit_exceeded')
                items.extend((self._expense(row), item) for item in receipt_items)
                if len(items) > 2000:
                    raise EvidenceReadError('calculation_record_limit_exceeded')
            return tuple(items), len(rows), persisted

    @staticmethod
    def _source_binding(row, data, indexes):
        source, sr, run, rr, coverage, cr = data
        if source is None or run is None or rr is None:
            return False
        try:
            item = run['items'][row['ordinal']]
            return (row['ordinal'] >= 0 and item['kind'] == 'product'
                    and item['raw_text'] == row['raw_text'] and item['name'] == row['original_name']
                    and item['source_lines'] == list(indexes) and bool(indexes)
                    and all(i < len(source['lines']) for i in indexes)
                    and row['raw_text'] == '\n'.join(source['lines'][i] for i in indexes))
        except (KeyError, IndexError, TypeError, ValueError):
            return False

    @classmethod
    def _binding(cls, row, data, parsed, indexes):
        source, sr, run, rr, coverage, cr = data
        if not cls._source_binding(row, data, indexes) or cr is None or coverage is None:
            return False
        try:
            histories = [q['parsed'] for q in run['quantities'] if q['ordinal'] == row['ordinal']]
            item = run['items'][row['ordinal']]
            return (row['extractor_version'] == rr[1] == cr[2]
                    and all(item[field] == row[field] for field in
                            ('quantity','quantity_unit','gross_amount','discount_amount','net_amount'))
                    and len(histories) == 1 and encode(histories[0]) == encode(parsed)
                    and row['quantity_parser_version'] == parsed.get('parser_version')
                    and (row['extractor_version'], row['quantity_parser_version'],
                         parsed.get('verification_version')) in _VERSION_CHAINS)
        except (KeyError, IndexError, TypeError, ValueError):
            return False

    def _item(self, row, data, authorities):
        source, sr, run, rr, coverage, cr = data
        parsed = _json(row['parsed_json'])
        parsed = parsed if isinstance(parsed, dict) else {}
        indexes = _json(row['source_lines_json'])
        indexes = tuple(indexes) if isinstance(indexes, list) and len(indexes) <= 8 and all(type(x) is int and x >= 0 for x in indexes) and len(set(indexes)) == len(indexes) else ()
        bound = self._binding(row, data, parsed, indexes)
        eligibility = parsed.get('eligibility', {})
        eligibility = eligibility if isinstance(eligibility, dict) else {}
        money = _field(parsed, 'line_total', row['net_amount'], bound, numeric=True)
        currency = _field(parsed, 'currency', row['currency'], bound, currency=True)
        unit_price = _field(parsed, 'unit_price', parsed.get('unit_price') or row['unit_price'], bound, numeric=True)
        spend = money.status == currency.status == 'VERIFIED' and eligibility.get('spend') is True
        quantity = _field(parsed, 'purchase_quantity', row['quantity'], bound, numeric=True,
                          unit=parsed.get('purchase_unit') if parsed.get('purchase_unit') in ('pcs','kg','g','l','ml') else None)
        semantics = _field(parsed, 'quantity_semantics', None, bound)
        physical = FieldEvidence(reason='physical_semantics_not_verified')
        concept = FieldEvidence(reason='unidentified')
        if bound and row['identity_identity_ref'] is not None:
            trusted_row = dict(row)
            trusted_row.update({k.removeprefix('identity_'):v for k,v in dict(row).items() if k.startswith('identity_')})
            trusted_row.update(source_json=sr[0], stored_source_hash=sr[1])
            p, reason = product_query._trusted(trusted_row, authorities)
            if p is not None:
                concept = FieldEvidence(row['identity_identity_ref'], 'VERIFIED', 'confirmed', 'reviewed_occurrence_authority')
                sem = supplement(trusted_row, p, self._scope.user_id)
                if sem['purchase_units'] is not None:
                    semantics = FieldEvidence('purchase_line_units', 'VERIFIED', 'confirmed', 'occurrence_bound_human_semantics')
                if sem['physical_item_count'] is not None:
                    physical = FieldEvidence(sem['physical_item_count'], 'VERIFIED', 'confirmed', 'occurrence_bound_human_semantics', 'item')
            else:
                concept = FieldEvidence(reason='identity_not_read_trusted')
        elif row['identity_identity_ref'] is not None:
            concept = FieldEvidence(reason='identity_evidence_unbound')
        source_bound = self._source_binding(row, data, indexes)
        # Invalid/stale line selectors must not expose arbitrary receipt headers/footer.
        lines = self._lines(source, indexes) if source_bound else ()
        literal = _field(parsed, 'name', row['original_name'], bound)
        if literal.value != row['original_name'] and literal.status == 'VERIFIED':
            literal = FieldEvidence(literal.value, 'PARSED', literal.stored_status, 'item_name_conflict')
        return ReceiptItemEvidence(
            row['expense_id'], row['expense_id'], row['id'], row['ordinal'],
            FieldEvidence(_text(row['raw_text']), 'RAW_OCR' if source_bound else 'PARSED',
                          reason='bound_source_lines' if source_bound else 'extracted_item_text'), literal,
            MonetaryEvidence(money, currency, unit_price, spend,
                             'verified_currency_net_and_eligibility' if spend else 'monetary_evidence_incomplete_or_unbound',
                             _parsed_amount(row['gross_amount']), _parsed_amount(row['discount_amount']),
                             _parsed_amount(row['net_amount'])),
            quantity, semantics, physical, concept, lines,
            Provenance('receipt_ocr', 'BOUND' if bound else 'UNBOUND' if sr else 'MISSING',
                       _text(row['extractor_version']), _text(parsed.get('verification_version')),
                       rr[0] if rr else None, indexes, 'source_parse_item_quantity_bound' if bound else 'missing_or_conflicting_persisted_evidence'),
            _field(parsed, 'normalized_product', None, bound),
        )

    @staticmethod
    def _lines(source, indexes):
        g = source.get('geometry')
        g = g if isinstance(g, dict) else {}
        observations = g.get('observations', [])
        observations = observations if isinstance(observations, list) and len(observations) <= 4000 else []
        obs = {o['source_index']:o for o in observations if isinstance(o, dict) and type(o.get('source_index')) is int}
        if len(obs) != len(observations):
            obs = {}
        mapping = g.get('line_sources', [])
        mapping = mapping if isinstance(mapping, list) else []
        lines = []
        for i in indexes:
            if i >= len(source['lines']):
                continue
            boxes = []
            ids = mapping[i] if i < len(mapping) and isinstance(mapping[i], list) else []
            if len(ids) <= 8 and g.get('coordinates') == 'normalized-bottom-left':
                for oid in ids:
                    o = obs.get(oid) if type(oid) is int else None
                    if o is None:
                        continue
                    coords = [o.get(k) for k in ('x','y','width','height')]
                    if not all(type(v) in (int,float) and math.isfinite(v) and 0 <= v <= 1 for v in coords):
                        continue
                    if coords[2] <= 0 or coords[3] <= 0 or coords[0]+coords[2] > 1.000001 or coords[1]+coords[3] > 1.000001:
                        continue
                    confidence = o.get('confidence')
                    confidence = confidence if type(confidence) in (int,float) and math.isfinite(confidence) and 0 <= confidence <= 1 else None
                    boxes.append(OCRObservation(oid, _text(o.get('raw_text')) or '', *coords, confidence))
            lines.append(OCRLine(i, _text(source['lines'][i]), tuple(boxes)))
        return tuple(lines)
