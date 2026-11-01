"""Captured producer contract and synthetic item/category separation; no model calls."""
from datetime import date
from functools import partial
import json
import sqlite3
from unittest.mock import Mock

import pytest

from assistant_foundation import migrations, writer
from assistant_foundation.expense_assistant import ExpenseAssistant
from assistant_foundation.expense_language import simple_selection
from assistant_foundation.expense_tools import SCHEMAS
from tests.test_expense_assistant_mvp import api_client, database


QUESTION = 'а сколько я потратил на молоко в прошлом месяце?'


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setattr('assistant_foundation.intent_provider.urlopen',
                        Mock(side_effect=AssertionError('external provider forbidden')))


@pytest.fixture
def item_database(database):
    # Existing synthetic expenses: milk 0.10, bread 0.20, restaurant 12.30.
    with sqlite3.connect(database) as conn:
        conn.execute('PRAGMA foreign_keys=ON')
        migrations.migrate(conn)
        for expense_id, label, amount, printed in (
                (1, 'LECHE', 0.1, '0,10'), (2, 'PAN', 0.2, '0,20')):
            lines = ['Aldi', 'Cant Articulo Importe EUROS',
                     f'1 {label} {printed}', f'TOTAL {printed}']
            writer.save(conn, 10, expense_id,
                        {'source': 'receipt-ocr-v1', 'lines': lines, 'raw_ocr': '\n'.join(lines)}, amount)
        conn.commit()
    return database


def test_exact_milk_query_producer_contract_and_category_separation(item_database, api_client, monkeypatch):
    import api_expense_assistant as route

    monkeypatch.setattr(route, 'ExpenseAssistant', partial(ExpenseAssistant, today=date(2026, 10, 28)))
    client, _, provider = api_client
    # Keep the exact production wording provider-required: no new deterministic routing.
    assert simple_selection(QUESTION) is None
    selection = simple_selection('сколько я потратил на молоко в прошлом месяце?')
    assert selection['intent'] == 'ITEM_SPEND'
    assert selection['item_phrase'] == 'молоко'
    assert selection['first_period'] == {'kind': 'LAST_MONTH', 'phrase': 'в прошлом месяце'}
    def interpret(text, schema, instructions):
        if 'selected' in schema['properties']:
            # Relevance may inspect the synthetic bread label too. It may select
            # only actual milk candidates, never the unrelated bread item.
            candidates = json.loads(text)['candidates']
            return {'selected': [c['candidate'] for c in candidates if c['label'] == 'LECHE']}
        return selection
    provider.interpret.side_effect = interpret
    response = client.post('/assistant/expenses', headers={'Authorization': 'Bearer A'},
                           json={'message': QUESTION})
    assert response.status_code == 200
    result = response.json()
    assert result['status'] == 'ANSWERED' and result['tool'] == 'receipt_items'
    assert result['data']['metric'] == 'ITEM_SPEND'
    assert result['data']['query'] == 'молоко'
    assert result['data']['period'] == {'date_from': '2026-09-01', 'date_to_exclusive': '2026-10-01'}
    assert result['data']['matched_items'] == 1
    assert result['data']['totals'][0]['value'] == '0.10'
    intent_calls = [call for call in provider.interpret.call_args_list
                    if 'item_phrase' in call.args[1]['properties']]
    assert len(intent_calls) == 1
    text, schema, instructions = intent_calls[0].args
    assert text == QUESTION
    assert 'receipt_items' in schema['properties']['tool']['anyOf'][0]['enum']
    assert 'Tool whitelist schemas' not in instructions
    heading = 'Expense dispatcher argument schemas (date_to exclusive): '
    assert json.loads(instructions.split(heading)[1]) == SCHEMAS
    assert 'receipt_items' not in SCHEMAS  # Separate route, not a fake dispatcher tool.
    for rule in (
            'specific product, receipt line item, ingredient or named purchased item',
            'ITEM_* intent with tool=receipt_items; item_phrase MUST contain',
            'category=null and category_phrase=null',
            'Never replace a specific item with its broader expense category',
            'For non-item expense queries, item_phrase=null',
            'category and category_phrase MUST either both be present or both be null',
            'category_phrase is textual evidence for a canonical expense category, not a product identity',
            'receipt_items is a supported selection route for ITEM_* intents, handled separately',
            "item_phrase='молоко', category=null, category_phrase=null",
            "category='groceries', category_phrase='продукты', item_phrase=null"):
        assert rule in instructions

    # A real category query includes bread as well as milk; these totals must differ.
    calls_before_category = provider.interpret.call_count
    category = client.post('/assistant/expenses', headers={'Authorization': 'Bearer A'}, json={
        'message': 'Сколько я потратил на продукты в прошлом месяце?'})
    assert category.status_code == 200
    data = category.json()
    assert data['status'] == 'ANSWERED' and data['tool'] == 'spend_summary'
    assert data['data']['filters']['category'] == 'groceries'
    assert data['data']['totals'][0]['value'] == '0.3'
    assert data['data']['totals'][0]['value'] != result['data']['totals'][0]['value']
    assert provider.interpret.call_count == calls_before_category  # Category route remains deterministic.
