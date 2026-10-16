"""Requested volume/mass cannot silently become purchase-line units. Offline only."""
from dataclasses import replace
from unittest.mock import patch

import pytest

from assistant_foundation.evidence_reader import EvidenceReader
from assistant_foundation.expense_language import requests_measurement, simple_selection
from tests.test_assistant_beta_queries import path, ask
from tests.test_expense_assistant_mvp import payload


@pytest.mark.parametrize('unit', [
    'литров', 'литры', 'л', 'мл', 'миллилитров', 'ml', 'l',
    'кг', 'килограммов', 'килограммы', 'граммов', 'граммы', 'г', 'kg', 'g',
])
def test_requested_measurement_never_returns_pcs_or_calls_provider(path, unit):
    with patch.object(EvidenceReader, 'item_calculation_snapshot',
                      side_effect=AssertionError('unsupported measurement must not read items')):
        r, provider = ask(path, f'Сколько {unit} молока я купил?')
    assert r['status'] == 'CLARIFICATION_REQUIRED'
    assert r['data'] is None and r['tool'] is None and r['tool_calls'] == 0
    assert r['warnings'] == ['REQUESTED_MEASUREMENT_UNSUPPORTED']
    assert 'объём или массу' in r['answer']
    assert '5 ед.' not in r['answer']
    provider.interpret.assert_not_called()


@pytest.mark.parametrize('question', [
    'Сколько я купила литров молока?',
    'Сколько молока я купил в литрах?',
    'Сколько молока я купил в кг в этом месяце?',
    'How many liters of milk did I buy?',
    'How much milk did I buy in ml?',
    '¿Cuántos kilogramos de arroz compré?',
    '¿Cuántos gramos de arroz compré?',
])
def test_measurement_word_order_and_language_are_guarded(path, question):
    r, provider = ask(path, question)
    assert r['status'] == 'CLARIFICATION_REQUIRED' and r['data'] is None
    provider.interpret.assert_not_called()


def test_plain_verified_quantity_and_frequency_stay_supported(path):
    r, provider = ask(path, 'Сколько молока я купил?')
    assert r['status'] == 'ANSWERED'
    assert r['data']['quantities'] == [{'value': '5', 'unit': 'pcs'}]
    provider.interpret.assert_not_called()
    r, provider = ask(path, 'Сколько раз я покупал молоко?')
    assert r['status'] == 'ANSWERED' and r['data']['receipt_count'] == 2
    provider.interpret.assert_not_called()


def test_existing_reverse_word_order_quantity_interpretation(path):
    r, provider = ask(path, 'Сколько я купил молока?', responses=[payload(
        intent='ITEM_QUANTITY', tool='receipt_items', item_phrase='молока', first_period=None)])
    assert r['status'] == 'ANSWERED'
    assert r['data']['quantities'] == [{'value': '5', 'unit': 'pcs'}]
    # Existing interpretation stub only; no real provider/network.
    assert provider.interpret.call_count == 1


def test_existing_verified_units_are_not_rewritten(path):
    class Kilograms(EvidenceReader):
        def _item(self, *args):
            item = super()._item(*args)
            return replace(item, purchase_quantity=replace(item.purchase_quantity, unit='kg'))
    r, provider = ask(path, 'Сколько молока я купил?', cls=Kilograms)
    assert r['status'] == 'ANSWERED'
    assert r['data']['quantities'] == [{'value': '5', 'unit': 'kg'}]
    provider.interpret.assert_not_called()


@pytest.mark.parametrize('question', [
    'Сколько упаковок молока я купил?',
    'Сколько упаковок молока 1 л я купил?',
    'Сколько раз я покупал молоко 1 л?',
    'Сколько я потратил на молоко 1 л?',
    'Сколько молока 1л я купил?',
    'Сколько миллилитровых бутылок я купил?',
    'How many packs of 1 l milk did I buy?',
])
def test_sizes_frequency_and_packages_are_not_requested_volume(question):
    assert not requests_measurement(question)


def test_package_query_keeps_existing_purchase_quantity_route():
    r = simple_selection('Сколько упаковок молока я купил?')
    assert r['intent'] == 'ITEM_QUANTITY' and r['tool'] == 'receipt_items'
    assert r['item_phrase'] == 'упаковок молока'
    # No claim here that purchase-line pcs prove a verified package count.
