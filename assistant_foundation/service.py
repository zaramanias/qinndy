"""Controlled read-only queries. Construct only with server-resolved user identity.

No SQL, DB path or user_id is exposed as a future model/tool argument.
Date intervals are half-open. Decimal strings preserve new item precision.
"""
from contextlib import closing
from datetime import date
from decimal import Decimal
from pathlib import Path
import sqlite3
import unicodedata


def alias_key(text):
    return ' '.join(unicodedata.normalize('NFKC', text).casefold().split())


def decimal_value(value):
    if value is None:
        return None
    result = Decimal(str(value))
    if not result.is_finite():
        raise ValueError('Non-finite stored amount')
    return result


class AssistantReader:
    def __init__(self, path, authenticated_user_id):
        if type(authenticated_user_id) is not int or authenticated_user_id <= 0:
            raise ValueError('Server-resolved user identity required')
        self._path = Path(path).resolve()
        self._uid = authenticated_user_id

    def _read(self, sql, params=()):
        with closing(sqlite3.connect(self._path.as_uri() + '?mode=ro', uri=True)) as conn:
            conn.execute('PRAGMA query_only=ON')
            conn.row_factory = sqlite3.Row
            return [dict(row) for row in conn.execute(sql, params)]

    def expenses(self, start, end, *, category=None, merchant=None, search=None):
        if date.fromisoformat(start) >= date.fromisoformat(end):
            raise ValueError('Expected start < end')
        sql = ('SELECT id,date,company AS merchant,category,amount FROM expenses '
               'WHERE user_id=? AND date>=? AND date<?')
        params = [self._uid, start, end]
        if category is not None:
            sql += ' AND category=?'
            params.append(category)
        rows = self._read(sql + ' ORDER BY date DESC,id DESC', params)
        return [dict(row, amount=decimal_value(row['amount'])) for row in rows
                if (merchant is None or alias_key(row['merchant']) == alias_key(merchant))
                and (search is None or alias_key(search) in alias_key(row['merchant']))]

    def statistics(self, start, end, **filters):
        rows = self.expenses(start, end, **filters)
        total = sum((r['amount'] for r in rows), Decimal(0))
        return {'count': len(rows), 'total': total,
                'average': total / len(rows) if rows else Decimal(0),
                'currency': None, 'currency_note': 'Legacy expenses do not store currency'}

    def compare_periods(self, first, second):
        a, b = self.statistics(*first), self.statistics(*second)
        delta = b['total'] - a['total']
        return {'first': a, 'second': b, 'delta': delta,
                'percent': delta / a['total'] * 100 if a['total'] > 0 else None}

    def products(self, query, start, end):
        expenses = self.expenses(start, end)
        tables = {r['name'] for r in self._read("SELECT name FROM sqlite_master WHERE type='table'")}
        if not {'assistant_receipt_items', 'assistant_product_aliases',
                'assistant_receipt_coverage'} <= tables:
            return {'status': 'not_available', 'items': [], 'complete_receipts': 0,
                    'total_receipts': len(expenses)}
        key = alias_key(query)
        if not key:
            raise ValueError('Product query must not be empty')
        rows = self._read('''SELECT i.*,e.company AS merchant,e.date FROM assistant_receipt_items i
            JOIN expenses e ON e.id=i.expense_id
            WHERE e.user_id=? AND e.date>=? AND e.date<? ORDER BY e.date,i.id''',
            (self._uid, start, end))
        aliases = self._read('SELECT product_id FROM assistant_product_aliases WHERE alias_key=?', (key,))
        ids = {r['product_id'] for r in aliases}
        from assistant_foundation.product_matching import product_key
        target = product_key(query)
        found = [r for r in rows if (target is not None and product_key(r['original_name']) == target) or r['product_id'] in ids or any(
            key == alias_key(r[field] or '') for field in ('raw_text','original_name','normalized_name'))]
        coverage = self._read('''SELECT c.status FROM assistant_receipt_coverage c
            JOIN expenses e ON e.id=c.expense_id WHERE e.user_id=? AND e.date>=? AND e.date<?''',
            (self._uid, start, end))
        complete = sum(r['status'] == 'complete' for r in coverage)
        return {'status': 'complete' if complete == len(expenses) else 'partial',
                'items': found, 'complete_receipts': complete, 'total_receipts': len(expenses)}

    def product_summary(self, query, start, end):
        result = self.products(query, start, end)
        groups = {}
        excluded = 0
        for item in result['items']:
            if not item['reliable']:
                excluded += 1
                continue
            # Never combine units, currencies, or different normalized products.
            identity = item['product_id'] if item['product_id'] is not None else ('unmapped', item['id'])
            key = (identity, item['currency'], item['quantity_unit'])
            group = groups.setdefault(key, {'net_amount': Decimal(0), 'quantity': Decimal(0),
                                          'priced_count': 0, 'quantity_count': 0})
            for field, count in [('net_amount','priced_count'), ('quantity','quantity_count')]:
                value = decimal_value(item[field])
                if value is not None:
                    group[field] += value
                    group[count] += 1
        return {**result, 'groups': groups, 'excluded_unreliable': excluded}

    def price_history(self, query, start, end):
        result = self.products(query, start, end)
        return {**result, 'items': [r for r in result['items']
                if r['reliable'] and r['unit_price'] is not None
                and r['currency'] and r['unit_price_basis']]}

    def receipts_containing(self, query, start, end):
        result = self.products(query, start, end)
        return {**result, 'expense_ids': sorted({r['expense_id'] for r in result['items']})}

    def product_quantities(self, query, start, end):
        from assistant_foundation.quantities import aggregate, parse
        import json
        result = self.products(query, start, end)
        exists = self._read("SELECT 1 FROM sqlite_master WHERE name='assistant_item_quantities'")
        parsed = {}
        if exists:
            rows = self._read("""SELECT q.item_id,q.parsed_json FROM assistant_item_quantities q
                JOIN assistant_receipt_items i ON i.id=q.item_id JOIN expenses e ON e.id=i.expense_id
                WHERE e.user_id=? AND e.date>=? AND e.date<?""",(self._uid,start,end))
            parsed = {r['item_id']:json.loads(r['parsed_json']) for r in rows}
        evidence = [(r['expense_id'],parsed.get(r['id']) or parse(r['original_name'] or ''))
                    for r in result['items']]
        return {**result, **aggregate(evidence), 'quantity_evidence':[p for _,p in evidence]}
