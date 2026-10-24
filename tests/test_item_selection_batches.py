"""Bounded semantic batching over invented DTOs; no DB/provider/network IO."""
from dataclasses import replace
from datetime import date
import json
from unittest.mock import Mock

import pytest

from assistant_foundation.evidence_models import (
    ExpenseEvidence, FieldEvidence, MonetaryEvidence, Provenance, ReceiptItemEvidence,
)
from assistant_foundation.evidence_reader import EvidenceReader, EvidenceReadError
from assistant_foundation.expense_assistant import ExpenseAssistant
from assistant_foundation.expense_calculations import ExpenseCalculations
from assistant_foundation.intent_provider import ProviderFailure
from assistant_foundation.item_assistant import (
    _known_product, _selection_prompt, calculate_items, select_items,
)


def pairs(unique=126, total=134, label_length=40):
    result = []
    for index in range(total):
        label = f'PRODUCTO SINTETICO {index % unique:03d}'.ljust(label_length, 'X')
        expense_id = index % 24 + 1
        expense = ExpenseEvidence(expense_id, FieldEvidence('2026-10-15'),
            FieldEvidence('SYNTHETIC SHOP'), FieldEvidence('groceries'),
            FieldEvidence('1.00'), FieldEvidence(), True,
            Provenance('expense_record', 'BOUND'))
        item = ReceiptItemEvidence(expense_id, expense_id, index + 1, index,
            FieldEvidence('SYNTHETIC'), FieldEvidence(label),
            MonetaryEvidence(FieldEvidence('1.00', 'VERIFIED'),
                FieldEvidence('EUR', 'VERIFIED'), FieldEvidence(), True, 'synthetic'),
            FieldEvidence('1', 'VERIFIED', unit='pcs'), FieldEvidence(), FieldEvidence(),
            FieldEvidence(), (), Provenance('receipt_ocr', 'BOUND'))
        result.append((expense, item))
    return result


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    monkeypatch.delenv('QINNDY_DEFAULT_CURRENCY', raising=False)
    monkeypatch.setattr('assistant_foundation.intent_provider.urlopen',
                        Mock(side_effect=AssertionError('network forbidden')))


def provider(*results):
    instance = Mock()
    instance.interpret.side_effect = results
    return instance


def ask(rows, instance, question='сколько я потратил на молоко?'):
    reader = Mock(spec=EvidenceReader)
    reader.item_calculation_snapshot.return_value = (rows, 47, 24)
    return ExpenseAssistant(ExpenseCalculations(reader), instance,
                            today=date(2026, 10, 23)).ask(question)


@pytest.mark.parametrize('question', ['сколько я потратил на молоко?',
                                     'сколько я потратил на воду?'])
def test_production_shape_uses_two_batches_and_authoritative_totals(question):
    rows = pairs()
    assert len(rows) == 134
    assert len({item.literal_name.value for _, item in rows}) == 126
    # An empty semantic answer proves that no local match slipped into this fixture.
    empty = provider({'selected': []}, {'selected': []})
    assert select_items('молоко' if 'молоко' in question else 'воду', rows, empty) == {}
    instance = provider({'selected': [0]}, {'selected': [0]})
    result = ask(rows, instance, question)
    assert result['status'] == 'ANSWERED'
    assert result['data']['matched_items'] == 3  # Label 000 occurs twice; 100 once.
    assert result['data']['totals'] == [dict(currency='EUR', currency_state='VERIFIED',
        currency_source='verified_evidence', value='3.00', count=3)]
    assert instance.interpret.call_count == 2
    prompts = [json.loads(call.args[0]) for call in instance.interpret.call_args_list]
    assert [len(p['candidates']) for p in prompts] == [100, 26]
    assert [c['candidate'] for c in prompts[1]['candidates']] == list(range(26))
    labels = [c['label'] for prompt in prompts for c in prompt['candidates']]
    assert labels == sorted({item.literal_name.value for _, item in rows})
    for call in instance.interpret.call_args_list:
        assert len(call.args[0].encode()) <= 16000
        assert call.args[1]['properties']['selected']['maxItems'] == 100
        assert not any(field in call.args[0] for field in
                       ('expense_id', 'item_id', 'line_total', 'SYNTHETIC SHOP'))


@pytest.mark.parametrize('count, expected', [(100, 1), (101, 2), (200, 2)])
def test_count_boundaries(count, expected):
    instance = provider(*[{'selected': []} for _ in range(expected)])
    assert select_items('unknown', pairs(count, count), instance) == {}
    assert instance.interpret.call_count == expected


def test_byte_limit_splits_batches_before_provider():
    instance = provider({'selected': []}, {'selected': []})
    rows = pairs(60, 60, 450)
    assert select_items('unknown', rows, instance) == {}
    prompts = [call.args[0] for call in instance.interpret.call_args_list]
    assert len(prompts) == 2
    assert sum(len(json.loads(p)['candidates']) for p in prompts) == 60
    assert all(len(p.encode()) <= 16000 for p in prompts)


@pytest.mark.parametrize('count,length', [(201, 40), (100, 450)])
def test_entire_plan_exceeding_global_bound_calls_no_provider(count, length):
    instance = Mock()
    with pytest.raises(EvidenceReadError, match='^calculation_record_limit_exceeded$'):
        select_items('unknown', pairs(count, count, length), instance)
    instance.interpret.assert_not_called()


def test_single_candidate_prompt_exceeding_bytes_fails_before_provider():
    instance = Mock()
    with pytest.raises(EvidenceReadError, match='^calculation_record_limit_exceeded$'):
        select_items('q' * 16000, pairs(1, 1), instance)
    instance.interpret.assert_not_called()


@pytest.mark.parametrize('failed_batch', [1, 2])
def test_provider_failure_discards_all_batches(monkeypatch, failed_batch):
    calculate = Mock(side_effect=AssertionError('must not calculate partial selection'))
    monkeypatch.setattr('assistant_foundation.expense_assistant.calculate_items', calculate)
    results = [ProviderFailure('TRANSPORT')] if failed_batch == 1 else [
        {'selected': [0]}, ProviderFailure('DEADLINE')]
    instance = provider(*results)
    result = ask(pairs(), instance)
    assert result['status'] == 'PROVIDER_UNAVAILABLE'
    assert result['data'] is None and result['tool_calls'] == 0
    assert instance.interpret.call_count == failed_batch
    calculate.assert_not_called()


@pytest.mark.parametrize('bad', [{'selected': [26]}, {'selected': [-1]},
    {'selected': [True]}, {'selected': [0, 0]}, {'selected': [0], 'total': 999},
    {'selected': [0] * 101}, {'selected': [], 'padding': 'X' * 4096}])
def test_invalid_second_batch_never_returns_partial_total(monkeypatch, bad):
    calculate = Mock(side_effect=AssertionError('must not calculate partial selection'))
    monkeypatch.setattr('assistant_foundation.expense_assistant.calculate_items', calculate)
    result = ask(pairs(), provider({'selected': [0]}, bad))
    assert result['status'] == 'INVALID_MODEL_OUTPUT'
    assert result['data'] is None
    calculate.assert_not_called()


def test_local_and_batch_indexes_merge_without_duplicate_items():
    rows = pairs()
    expense, item = rows[0]
    rows[0] = expense, replace(item, literal_name=FieldEvidence('LECHE ENTERA'))
    first = provider({'selected': [0]}, {'selected': [0]})
    selected = select_items('молоко', rows, first)
    assert selected[1] == 'existing_reviewed_label_grammar'
    assert len(selected) == len(set(selected)) == 3
    assert set(selected) <= {item.item_id for _, item in rows}
    second = provider({'selected': [0]}, {'selected': [0]})
    assert select_items('молоко', list(reversed(rows)), second) == selected
    assert [c.args[0] for c in first.interpret.call_args_list] == [
        c.args[0] for c in second.interpret.call_args_list]
    totals = calculate_items('молоко', 'ITEM_SPEND', rows, selected,
        period={}, expense_count=47, persisted_count=24, merchant=None)['totals']
    assert totals[0]['value'] == '3.00' and totals[0]['count'] == 3


def test_same_local_index_in_disjoint_batches_selects_different_existing_items():
    rows = pairs()
    selected = select_items('unknown', rows, provider({'selected': [0]}, {'selected': [0]}))
    assert set(selected) == {1, 101, 127}
    assert _known_product('молока') == 'milk'
    assert _known_product('воду') is None


def test_batched_matching_cannot_upgrade_money_or_quantity():
    rows = [(e, replace(i, monetary=replace(i.monetary,
              line_total=FieldEvidence('999', 'PARSED')),
              purchase_quantity=FieldEvidence())) for e, i in pairs()]
    result = ask(rows, provider({'selected': [0]}, {'selected': [0]}))
    assert result['status'] == 'ANSWERED'
    assert result['data']['totals'] == result['data']['quantities'] == []
    assert result['data']['coverage']['money_excluded_items'] == 3


def test_batches_preserve_separate_verified_currencies():
    rows = pairs()
    expense, item = rows[100]
    rows[100] = expense, replace(item, monetary=replace(item.monetary,
        currency=FieldEvidence('GBP', 'VERIFIED')))
    result = ask(rows, provider({'selected': [0]}, {'selected': [0]}))
    assert result['status'] == 'ANSWERED'
    assert {t['currency']: t['value'] for t in result['data']['totals']} == {
        'EUR': '2.00', 'GBP': '1.00'}
    assert 'без общего итога' in result['answer']


def test_verified_normalized_identity_still_beats_semantic_guesses():
    rows = pairs()
    expense, item = rows[0]
    rows[0] = expense, replace(item, normalized_product=FieldEvidence('milk', 'VERIFIED'))
    expense, item = rows[1]
    rows[1] = expense, replace(item, normalized_product=FieldEvidence('cucumber', 'VERIFIED'))
    instance = provider({'selected': []}, {'selected': []})
    assert select_items('молоко', rows, instance) == {1: 'reviewed_product_mapping'}
    # Duplicate occurrences of the same label may still need semantic resolution.
    selected = select_items('молоко', rows, provider({'selected': [1]}, {'selected': [0]}))
    assert 2 not in selected  # Verified contradictory identity cannot be upgraded.
    assert 128 in selected  # Same label on a different unreviewed item can match.


def test_shared_provider_deadline_is_not_reset_by_batching(monkeypatch):
    from assistant_foundation import intent_provider as transport
    monkeypatch.setenv('OPENAI_API_KEY', 'invented-offline-key')
    clock = [0.0]
    monkeypatch.setattr(transport.time, 'monotonic', lambda: clock[0])
    response = Mock()
    response.__enter__ = Mock(return_value=response)
    response.__exit__ = Mock(return_value=False)
    response.read.return_value = json.dumps({'status': 'completed', 'output': [
        {'type': 'message', 'role': 'assistant', 'content': [
            {'type': 'output_text', 'text': '{"selected":[]}'}]}]}).encode()
    def request(*args, **kwargs):
        clock[0] += 10
        return response
    mocked_transport = Mock(side_effect=request)
    monkeypatch.setattr(transport, 'urlopen', mocked_transport)
    instance = transport.OpenAIIntentProvider()
    instance.interpret('synthetic initial interpretation', {}, 'synthetic')
    assert select_items('unknown', pairs(), instance) == {}
    assert [call.kwargs['timeout'] for call in mocked_transport.call_args_list] == [45, 35, 25]


def test_prompt_bytes_for_production_shaped_fixture():
    labels = sorted({i.literal_name.value for _, i in pairs()})
    assert len(_selection_prompt('молоко', labels).encode()) == 9129
