"""Bounded technical failure metadata only; providers and evidence are synthetic."""
from datetime import date
from functools import partial
import errno
import json
import socket
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import logging
from unittest.mock import Mock

import pytest

from assistant_foundation import expense_assistant as runtime
from assistant_foundation.evidence_reader import EvidenceReader
from assistant_foundation.expense_calculations import ExpenseCalculations
from assistant_foundation.intent_provider import ProviderFailure
from tests.test_expense_assistant_mvp import api_client, calculations, database, payload
from tests.test_item_selection_batches import pairs

EVENT = 'expense_assistant_invalid_model_output'
QUESTION = 'Подведи PRIVATE_QUESTION продукты молоко в прошлом за сентябрь 2026'


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setattr('assistant_foundation.intent_provider.urlopen',
                        Mock(side_effect=AssertionError('external provider forbidden')))


@pytest.fixture
def emitted(monkeypatch):
    datagrams = []
    created = []

    class Sink:
        def __init__(self):
            self.blocking = None
            self.closed = False

        def __enter__(self):
            return self

        def __exit__(self, *args):
            self.closed = True

        def setblocking(self, value):
            assert value is False
            self.blocking = value

        def sendto(self, content, flags, address):
            assert self.blocking is False
            assert flags == socket.MSG_DONTWAIT
            assert address == '/run/systemd/journal/socket'
            datagrams.append(content)
            return len(content)

    def factory(family, kind):
        assert family == socket.AF_UNIX and kind == socket.SOCK_DGRAM
        sink = Sink()
        created.append(sink)
        return sink

    monkeypatch.setattr(runtime, '_journal_socket', factory)
    yield datagrams
    assert all(sink.closed for sink in created)


def events(emitted):
    return emitted


def assert_event(emitted, result, stage, reason, exception_type='none', metadata=''):
    assert len(emitted) == 1
    line = emitted[0]
    assert type(line) is bytes and len(line) <= 512
    assert line == (
        f'MESSAGE={EVENT} stage={stage} reason={reason} request_id={result["request_id"]} '
        f'exception_type={exception_type}{metadata}\nPRIORITY=4\nSYSLOG_IDENTIFIER=qinndy-api\n').encode('ascii')
    assert len(result['request_id']) == 32 and int(result['request_id'], 16) >= 0
    for private in ('PRIVATE_QUESTION', 'PRIVATE_PROVIDER', 'PRIVATE_HISTORY',
                    'PRIVATE_EXCEPTION', 'PRIVATE_CLASS', 'Bearer SECRET_TOKEN',
                    'PRODUCTO SINTETICO', 'Traceback'):
        assert private.encode() not in line
    assert result['status'] == 'INVALID_MODEL_OUTPUT'
    assert not result['ok'] and result['data'] is None and result['tool_calls'] == 0


def ask(calculations, value=None, exception=None):
    provider = Mock()
    provider.interpret.return_value = value
    provider.interpret.side_effect = exception
    result = runtime.ExpenseAssistant(calculations, provider, today=date(2026, 10, 28)).ask(
        QUESTION, history=[{'role': 'assistant', 'content': 'PRIVATE_HISTORY'}])
    return result


@pytest.mark.parametrize('changes,stage,reason', [
    ({'intent': None}, 'selection_validation', 'intent_tool_mismatch'),
    ({'tool': 'list_expenses'}, 'selection_validation', 'intent_tool_mismatch'),
    ({'item_phrase': 'молоко'}, 'selection_validation', 'item_phrase_mismatch'),
    ({'intent': 'ITEM_SPEND', 'tool': 'receipt_items', 'item_phrase': 'молоко',
      'limit': 1}, 'selection_validation', 'forbidden_item_controls'),
    ({'second_period': {'kind': 'MONTH', 'phrase': 'сентябрь 2026'}},
     'selection_validation', 'compare_period_mismatch'),
    ({'merchant_phrase': 'PRIVATE_PROVIDER'}, 'selection_validation', 'merchant_source_binding'),
    ({'category': 'groceries', 'category_phrase': 'PRIVATE_PROVIDER'},
     'selection_validation', 'category_source_binding'),
    ({'intent': 'ITEM_SPEND', 'tool': 'receipt_items', 'item_phrase': 'PRIVATE_PROVIDER'},
     'selection_validation', 'item_source_binding'),
    ({'category': 'groceries'}, 'selection_validation', 'category_phrase_mismatch'),
    ({'category': 'unsupported', 'category_phrase': 'продукты'},
     'selection_validation', 'unsupported_category'),
    ({'category': 'groceries', 'category_phrase': 'продукты', 'merchant_phrase': 'продукты'},
     'selection_validation', 'category_merchant_collision'),
    ({'limit': 1}, 'selection_validation', 'forbidden_pagination'),
    ({'group_by': 'category'}, 'selection_validation', 'forbidden_group_by'),
    ({'first_period': {'kind': 'MONTH', 'phrase': 'PRIVATE_PROVIDER'}},
     'period_validation', 'period_source_binding'),
    ({'first_period': {'kind': 'LAST_MONTH', 'phrase': 'в прошлом'}},
     'period_validation', 'unconfirmed_short_last_month'),
])
def test_guard_attribution(calculations, emitted, changes, stage, reason):
    result = ask(calculations, payload(**changes))
    metadata = (' item_mode=0 item_phrase_present=1 intent=SPEND tool=spend_summary'
                if reason == 'item_phrase_mismatch' else '')
    if reason == 'category_phrase_mismatch':
        metadata = (' category_present=1 category_phrase_present=0 category=groceries'
                    ' intent=SPEND tool=spend_summary item_phrase_present=0')
    assert_event(emitted, result, stage, reason, metadata=metadata)
    assert result['answer'] is None


@pytest.mark.parametrize('intent,tool,phrase,metadata', [
    ('SPEND', 'spend_summary', 'PRIVATE_ITEM_SENTINEL',
     ' item_mode=0 item_phrase_present=1 intent=SPEND tool=spend_summary'),
    ('ITEM_SPEND', 'receipt_items', None,
     ' item_mode=1 item_phrase_present=0 intent=ITEM_SPEND tool=receipt_items'),
])
def test_item_mismatch_http_metadata(api_client, emitted, intent, tool, phrase, metadata):
    client, _, provider = api_client
    provider.interpret.return_value = payload(intent=intent, tool=tool, item_phrase=phrase)
    response = client.post('/assistant/expenses', headers={'Authorization': 'Bearer A'},
                           json={'message': QUESTION})
    assert response.status_code == 502
    assert response.headers['content-type'] == 'application/json'
    result = response.json()
    assert_event(emitted, result, 'selection_validation', 'item_phrase_mismatch', metadata=metadata)
    assert b'PRIVATE_ITEM_SENTINEL' not in emitted[0]
    assert result['answer'] is None


def test_valid_item_selection_has_no_mismatch_event(calculations, emitted, monkeypatch):
    monkeypatch.setattr(EvidenceReader, 'item_calculation_snapshot', Mock(return_value=([], 0, 0)))
    result = ask(calculations, payload(intent='ITEM_SPEND', tool='receipt_items', item_phrase='молоко'))
    assert result['status'] == 'ANSWERED'
    assert result['tool'] == 'receipt_items'
    assert emitted == []


@pytest.mark.parametrize('category,phrase,metadata', [
    ('groceries', None, ' category_present=1 category_phrase_present=0 category=groceries'),
    (None, 'PRIVATE_CATEGORY_PHRASE', ' category_present=0 category_phrase_present=1 category=none'),
    ('PRIVATE_CATEGORY_VALUE', None, ' category_present=1 category_phrase_present=0 category=none'),
])
def test_category_mismatch_http_metadata(api_client, emitted, category, phrase, metadata):
    client, _, provider = api_client
    provider.interpret.return_value = payload(category=category, category_phrase=phrase)
    response = client.post('/assistant/expenses', headers={'Authorization': 'Bearer A'},
                           json={'message': QUESTION + ' PRIVATE_CATEGORY_PHRASE'})
    assert response.status_code == 502
    assert response.headers['content-type'] == 'application/json'
    result = response.json()
    assert_event(emitted, result, 'selection_validation', 'category_phrase_mismatch',
                 metadata=metadata + ' intent=SPEND tool=spend_summary item_phrase_present=0')
    assert b'PRIVATE_CATEGORY' not in emitted[0]
    assert result['answer'] is None


@pytest.mark.parametrize('category,phrase', [('groceries', 'продукты'), (None, None)])
def test_valid_category_pair_has_no_failure_event(calculations, emitted, category, phrase):
    result = ask(calculations, payload(category=category, category_phrase=phrase))
    assert result['status'] == 'ANSWERED'
    assert emitted == []


@pytest.mark.parametrize('field', ['intent', 'tool'])
def test_item_mismatch_unknown_metadata_is_allowlisted(calculations, emitted, monkeypatch, field):
    # Bypass schema validation and the preceding intent/tool guard solely to
    # exercise metadata defence in depth; normal provider values cannot do this.
    selected = runtime.Selection.model_validate(payload(item_phrase='PRIVATE_ITEM_SENTINEL'))
    selected = selected.model_copy(update={field: 'PRIVATE_DYNAMIC_SENTINEL'})
    monkeypatch.setattr(runtime.Selection, 'model_validate', Mock(return_value=selected))
    monkeypatch.setattr(runtime, 'OPS', {selected.intent: selected.tool})
    result = ask(calculations, payload())
    intent = 'none' if field == 'intent' else 'SPEND'
    tool = 'none' if field == 'tool' else 'spend_summary'
    assert_event(emitted, result, 'selection_validation', 'item_phrase_mismatch',
                 metadata=f' item_mode=0 item_phrase_present=1 intent={intent} tool={tool}')
    assert b'PRIVATE_DYNAMIC_SENTINEL' not in emitted[0]
    assert b'PRIVATE_ITEM_SENTINEL' not in emitted[0]


@pytest.mark.parametrize('value,reason,exception_type', [
    ({'PRIVATE_PROVIDER': 'Bearer SECRET_TOKEN'}, 'selection_schema', 'ValidationError'),
    ({'bad': object()}, 'payload_serialization', 'TypeError'),
    ('PRIVATE_PROVIDER' * 1000, 'payload_size', 'ValueError'),
])
def test_interpretation_payload_failure(calculations, emitted, value, reason, exception_type):
    result = ask(calculations, value)
    assert_event(emitted, result, 'interpretation', reason, exception_type)
    assert result['answer'] == 'Не удалось безопасно обработать вопрос. Уточните запрос.'


@pytest.mark.parametrize('exception,exception_type', [
    (RuntimeError('PRIVATE_EXCEPTION Bearer SECRET_TOKEN'), 'RuntimeError'),
    (type('PRIVATE_CLASS', (Exception,), {})('PRIVATE_PROVIDER'), 'OtherException'),
])
def test_generic_exception_uses_fixed_type_bucket(calculations, emitted, exception, exception_type):
    result = ask(calculations, exception=exception)
    assert_event(emitted, result, 'interpretation', 'provider_exception', exception_type)


def test_setup_exception(calculations, emitted, monkeypatch):
    monkeypatch.setattr(runtime.Selection, 'model_json_schema',
                        Mock(side_effect=RuntimeError('PRIVATE_EXCEPTION')))
    assert_event(emitted, ask(calculations), 'interpretation', 'setup_exception', 'RuntimeError')


def test_followup_validation(calculations, emitted, monkeypatch):
    monkeypatch.setattr(runtime, 'resolve', lambda *args: (None, QUESTION, ['PRIVATE_HISTORY'], {'limit': 'PRIVATE_PROVIDER'}))
    assert_event(emitted, ask(calculations, payload()), 'interpretation', 'followup_schema', 'ValidationError')


@pytest.mark.parametrize('value,exception_type', [
    ({'selected': [0, 0]}, 'ValueError'),
    ({'selected': [2]}, 'ValueError'),
    ({'selected': ['PRIVATE_PROVIDER']}, 'ValidationError'),
    ({'selected': [], 'extra': 'PRIVATE_PROVIDER'}, 'ValidationError'),
    ({'selected': [0] * 2000}, 'ValueError'),
    ({'selected': [object()]}, 'TypeError'),
])
def test_relevance_validation_actual_selector(emitted, value, exception_type):
    reader = Mock(spec=EvidenceReader)
    reader.item_calculation_snapshot.return_value = (pairs(unique=2, total=2), 2, 2)
    provider = Mock(interpret=Mock(return_value=value))
    result = runtime.ExpenseAssistant(ExpenseCalculations(reader), provider).ask(
        'сколько я потратил на молоко?')
    assert_event(emitted, result, 'item_relevance', 'invalid_relevance_result', exception_type)
    provider.interpret.assert_called_once()


@pytest.mark.parametrize('target,stage,reason', [
    ('snapshot', 'item_snapshot', 'invalid_snapshot'),
    ('calculate_items', 'item_calculation', 'invalid_calculation'),
    ('render_items', 'item_render', 'invalid_render'),
])
@pytest.mark.parametrize('exception_type', [ValueError, TypeError])
def test_execution_stage_attribution(emitted, monkeypatch, target, stage, reason, exception_type):
    reader = Mock(spec=EvidenceReader)
    reader.item_calculation_snapshot.return_value = ((), 0, 0)
    failure = Mock(side_effect=exception_type('PRIVATE_EXCEPTION'))
    if target == 'snapshot':
        reader.item_calculation_snapshot = failure
    else:
        monkeypatch.setattr(runtime, target, failure)
    provider = Mock(interpret=Mock(side_effect=AssertionError('no provider expected')))
    result = runtime.ExpenseAssistant(ExpenseCalculations(reader), provider).ask('сколько я потратил на молоко?')
    assert_event(emitted, result, stage, reason, exception_type.__name__)


def test_success_and_provider_unavailable_do_not_log_invalid(calculations, emitted):
    result = ask(calculations, payload())
    assert result['status'] == 'ANSWERED'
    result = ask(calculations, exception=ProviderFailure('PRIVATE_PROVIDER'))
    assert result['status'] == 'PROVIDER_UNAVAILABLE'
    assert events(emitted) == []


def test_success_does_not_create_socket(calculations, monkeypatch):
    factory = Mock(side_effect=AssertionError('socket forbidden on success'))
    monkeypatch.setattr(runtime, '_journal_socket', factory)
    assert ask(calculations, payload())['status'] == 'ANSWERED'
    factory.assert_not_called()


def test_http_502_envelope_unchanged(api_client, emitted):
    client, _, provider = api_client
    provider.interpret.return_value = {'PRIVATE_PROVIDER': 'Bearer SECRET_TOKEN'}
    response = client.post('/assistant/expenses', headers={'Authorization': 'Bearer A'}, json={
        'message': QUESTION, 'history': [{'role': 'assistant', 'content': 'PRIVATE_HISTORY'}]})
    assert response.status_code == 502
    result = response.json()
    assert set(result) == {'schema_version', 'request_id', 'ok', 'status', 'answer',
                           'tool', 'tool_calls', 'data', 'warnings', 'reference_date'}
    assert_event(emitted, result, 'interpretation', 'selection_schema', 'ValidationError')
    assert 'PRIVATE_' not in json.dumps(result)


class ThrowingHandler(logging.Handler):
    def __init__(self):
        super().__init__()
        self.attempts = 0

    def emit(self, record):
        self.attempts += 1
        raise RuntimeError('PRIVATE_LOGGING_EXCEPTION')


class FailingStream:
    def __init__(self):
        self.attempts = 0

    def write(self, text):
        self.attempts += 1
        raise OSError('PRIVATE_STREAM_EXCEPTION')

    def flush(self):
        pass


def assert_safe_http_failure(response, answer):
    assert response.status_code == 502
    assert response.headers['content-type'] == 'application/json'
    result = response.json()
    request_id = result['request_id']
    assert len(request_id) == 32 and int(request_id, 16) >= 0
    assert result == {
        'schema_version': 'expense-assistant-v1', 'request_id': request_id,
        'ok': False, 'status': 'INVALID_MODEL_OUTPUT', 'answer': answer,
        'tool': None, 'tool_calls': 0, 'data': None, 'warnings': [],
        'reference_date': '2026-10-28',
    }
    return result


def api_failure(api_client, monkeypatch, failure):
    import api_expense_assistant as route
    client, _, provider = api_client
    monkeypatch.setattr(route, 'ExpenseAssistant', partial(
        runtime.ExpenseAssistant, today=date(2026, 10, 28)))
    if failure == 'interpretation':
        provider.interpret.side_effect = RuntimeError('PRIVATE_EXCEPTION Bearer SECRET_TOKEN')
        answer = 'Не удалось безопасно обработать вопрос. Уточните запрос.'
    elif failure == 'guard':
        provider.interpret.return_value = payload(merchant_phrase='PRIVATE_PROVIDER')
        answer = None
    else:
        monkeypatch.setattr(EvidenceReader, 'item_calculation_snapshot', Mock(
            return_value=(pairs(unique=2, total=2), 2, 2)))
        selection = payload(intent='ITEM_SPEND', tool='receipt_items', item_phrase='молоко')
        provider.interpret.side_effect = lambda text, schema, instructions: (
            {'selected': [0, 0]} if 'selected' in schema['properties'] else selection)
        answer = 'Не удалось безопасно сопоставить товары. Уточните запрос.'
    response = client.post('/assistant/expenses', headers={'Authorization': 'Bearer A'}, json={
        'message': QUESTION, 'history': [{'role': 'assistant', 'content': 'PRIVATE_HISTORY'}]})
    assert provider.interpret.call_count == (2 if failure == 'relevance' else 1)
    result = assert_safe_http_failure(response, answer)
    return response, result


def assert_no_private_fallback(response, caplog, capfd):
    captured = capfd.readouterr()
    output = response.text + caplog.text + captured.out + captured.err
    for private in ('PRIVATE_', 'Bearer SECRET_TOKEN', 'PRODUCTO SINTETICO', 'Traceback', EVENT):
        assert private not in output


@pytest.mark.parametrize('failure', ['interpretation', 'guard', 'relevance'])
def test_throwing_application_logger_is_bypassed(
        api_client, emitted, caplog, capfd, monkeypatch, failure):
    handler = ThrowingHandler()
    logger = logging.getLogger(runtime.__name__)
    monkeypatch.setattr(logging, 'raiseExceptions', True)
    monkeypatch.setattr(logger, 'handlers', [handler])
    monkeypatch.setattr(logger, 'propagate', False)
    monkeypatch.setattr(logger, 'disabled', False)
    logger.setLevel(logging.WARNING)
    response, _ = api_failure(api_client, monkeypatch, failure)
    assert handler.attempts == 0  # This event never enters the logging framework.
    assert len(emitted) == 1
    assert_no_private_fallback(response, caplog, capfd)


def test_failing_standard_stream_handler_cannot_leak_exception_context(
        api_client, emitted, caplog, capfd, monkeypatch):
    stream = FailingStream()
    handler = logging.StreamHandler(stream)
    logger = logging.getLogger(runtime.__name__)
    monkeypatch.setattr(logging, 'raiseExceptions', True)
    monkeypatch.setattr(logger, 'handlers', [handler])
    monkeypatch.setattr(logger, 'propagate', False)
    monkeypatch.setattr(logger, 'disabled', False)
    logger.setLevel(logging.WARNING)
    response, result = api_failure(api_client, monkeypatch, 'interpretation')
    assert stream.attempts == 0
    assert_event(emitted, result, 'interpretation', 'provider_exception', 'RuntimeError')
    assert_no_private_fallback(response, caplog, capfd)


@pytest.mark.parametrize('failure', ['interpretation', 'guard', 'relevance'])
@pytest.mark.parametrize('error', [BlockingIOError(errno.EAGAIN, 'PRIVATE_SINK'),
                                  OSError(errno.ENOBUFS, 'PRIVATE_SINK'),
                                  RuntimeError('PRIVATE_SINK')])
def test_datagram_sink_failure_preserves_response(
        api_client, emitted, caplog, capfd, monkeypatch, failure, error):
    monkeypatch.setattr(logging, 'raiseExceptions', True)

    class Sink:
        closed = False

        def __enter__(self):
            return self

        def __exit__(self, *args):
            self.closed = True

        def setblocking(self, value):
            assert value is False

        sendto = Mock(side_effect=error)

    sink = Sink()
    factory = Mock(return_value=sink)
    monkeypatch.setattr(runtime, '_journal_socket', factory)
    response, _ = api_failure(api_client, monkeypatch, failure)
    factory.assert_called_once_with(socket.AF_UNIX, socket.SOCK_DGRAM)
    sink.sendto.assert_called_once()
    content, flags, address = sink.sendto.call_args.args
    assert type(content) is bytes and len(content) <= 512
    assert flags == socket.MSG_DONTWAIT and address == '/run/systemd/journal/socket'
    assert sink.closed and emitted == []
    assert_no_private_fallback(response, caplog, capfd)


def test_socket_creation_failure_preserves_response(api_client, caplog, capfd, monkeypatch):
    factory = Mock(side_effect=OSError(errno.EMFILE, 'PRIVATE_SOCKET'))
    monkeypatch.setattr(runtime, '_journal_socket', factory)
    response, _ = api_failure(api_client, monkeypatch, 'interpretation')
    factory.assert_called_once_with(socket.AF_UNIX, socket.SOCK_DGRAM)
    assert_no_private_fallback(response, caplog, capfd)


def test_diagnostic_preparation_failure_preserves_http_response(
        api_client, emitted, caplog, capfd, monkeypatch):
    import api_expense_assistant as route

    class UninspectableException(Exception):
        @property
        def __class__(self):
            raise RuntimeError('PRIVATE_METADATA_EXCEPTION')

    client, _, provider = api_client
    provider.interpret.side_effect = UninspectableException('PRIVATE_EXCEPTION')
    monkeypatch.setattr(logging, 'raiseExceptions', True)
    monkeypatch.setattr(route, 'ExpenseAssistant', partial(
        runtime.ExpenseAssistant, today=date(2026, 10, 28)))
    response = client.post('/assistant/expenses', headers={'Authorization': 'Bearer A'},
                           json={'message': QUESTION})
    assert_safe_http_failure(response, 'Не удалось безопасно обработать вопрос. Уточните запрос.')
    assert emitted == []
    assert_no_private_fallback(response, caplog, capfd)


@pytest.mark.parametrize('bad_id', [None, 42, b'a' * 32, 'A' * 32, 'x' * 32, 'a' * 32 + '\n'])
def test_invalid_request_id_drops_only_event(calculations, emitted, monkeypatch, bad_id):
    monkeypatch.setattr(runtime.uuid, 'uuid4', lambda: Mock(hex=bad_id))
    result = ask(calculations, exception=RuntimeError('PRIVATE_EXCEPTION'))
    assert result['status'] == 'INVALID_MODEL_OUTPUT'
    assert result['request_id'] is bad_id  # Preserve the pre-existing result behavior.
    assert emitted == []  # No coercion/repr/str fallback for invalid metadata.


# invalid() only returns INVALID_MODEL_OUTPUT; it cannot turn a clarification into
# 502. Existing success/provider-unavailable and conversation regressions cover
# non-502 behavior. All sink/metadata failures are silent and perform no fallback.


@pytest.fixture
def local_journal(monkeypatch):
    # Short path: portable within Linux/macOS Unix socket pathname limits.
    with tempfile.TemporaryDirectory(prefix='qj-', dir='/tmp') as directory:
        address = str(Path(directory) / 'socket')
        monkeypatch.setattr(runtime, '_INVALID_OUTPUT_JOURNAL_SOCKET', address)
        yield address


def journal_message(datagram):
    assert type(datagram) is bytes and len(datagram) <= 512
    fields = dict(line.split(b'=', 1) for line in datagram.splitlines())
    assert set(fields) == {b'MESSAGE', b'PRIORITY', b'SYSLOG_IDENTIFIER'}
    assert fields[b'PRIORITY'] == b'4' and fields[b'SYSLOG_IDENTIFIER'] == b'qinndy-api'
    assert len(datagram.splitlines()) == 3
    return fields[b'MESSAGE']


def test_real_successful_journal_datagram(api_client, local_journal, monkeypatch):
    created = []
    constructor = runtime._journal_socket

    def factory(*args):
        sink = constructor(*args)
        created.append(sink)
        return sink

    monkeypatch.setattr(runtime, '_journal_socket', factory)
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as receiver:
        receiver.bind(local_journal)
        receiver.settimeout(1)
        _, result = api_failure(api_client, monkeypatch, 'interpretation')
        datagram = receiver.recv(1024)
        assert_event([datagram], result, 'interpretation', 'provider_exception', 'RuntimeError')
        assert journal_message(datagram).startswith(EVENT.encode() + b' ')
        receiver.setblocking(False)
        with pytest.raises(BlockingIOError):
            receiver.recv(1024)  # Exactly one datagram.
    assert len(created) == 1 and created[0].fileno() == -1
    assert created[0].gettimeout() == 0  # Private socket non-blocking, no Python poll wait.


@pytest.mark.parametrize('unavailable', ['missing', 'refused'])
def test_real_unavailable_journal_preserves_response(
        api_client, local_journal, caplog, capfd, monkeypatch, unavailable):
    if unavailable == 'refused':
        receiver = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        receiver.bind(local_journal)
        receiver.close()  # Socket pathname exists, but no live receiver.
    # Prove the actual local error, not just a mocked failure.
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as probe:
        probe.setblocking(False)
        with pytest.raises(OSError) as caught:
            probe.sendto(b'probe', socket.MSG_DONTWAIT, local_journal)
    assert caught.value.errno in ({errno.ENOENT} if unavailable == 'missing' else {errno.ECONNREFUSED})
    response, _ = api_failure(api_client, monkeypatch, 'interpretation')
    assert_no_private_fallback(response, caplog, capfd)


def test_real_full_datagram_queue_drops_without_waiting(
        api_client, local_journal, caplog, capfd, monkeypatch):
    attempts = []
    created = []

    class ObservedSocket(socket.socket):
        def sendto(self, content, flags, address):
            attempts.append((self.gettimeout(), flags, address))
            return super().sendto(content, flags, address)

    def factory(*args):
        sink = ObservedSocket(*args)
        created.append(sink)
        return sink

    monkeypatch.setattr(runtime, '_journal_socket', factory)
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as receiver, \
            socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as filler:
        receiver.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
        receiver.bind(local_journal)
        receiver.setblocking(False)
        filler.setblocking(False)
        for count in range(10000):
            try:
                # Reach real backpressure on the filler socket. This does not
                # guarantee the same result for a different private sender.
                filler.sendto(b'F', socket.MSG_DONTWAIT, local_journal)
            except OSError as exc:
                assert exc.errno in (errno.EAGAIN, errno.EWOULDBLOCK, errno.ENOBUFS)
                break
        else:
            pytest.fail('could not reach real Unix datagram backpressure')
        assert count > 0
        drained = []
        # The timeout is a test safety net, not a runtime timeout/worker. Always
        # drain in finally so a future blocking regression cannot hang pytest.
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(api_failure, api_client, monkeypatch, 'interpretation')
            try:
                response, result = future.result(timeout=5)
                # No receiver drain has happened: completion cannot depend on it.
                assert drained == []
                assert len(created) == 1 and created[0].fileno() == -1
                assert attempts == [(0.0, socket.MSG_DONTWAIT, local_journal)]
            finally:
                while True:
                    try:
                        drained.append(receiver.recv(1024))
                    except BlockingIOError:
                        break
        assert b'F' in drained
        delivered = [packet for packet in drained if packet != b'F']
        assert len(delivered) <= 1  # Immediate delivery and immediate drop are both valid.
        if delivered:
            assert_event(delivered, result, 'interpretation', 'provider_exception', 'RuntimeError')
        assert_no_private_fallback(response, caplog, capfd)


def test_concurrent_real_datagrams_use_private_sockets(local_journal, monkeypatch):
    created = []
    constructor = runtime._journal_socket

    def factory(*args):
        sink = constructor(*args)
        created.append(sink)
        return sink

    monkeypatch.setattr(runtime, '_journal_socket', factory)
    calculations = ExpenseCalculations(Mock(spec=EvidenceReader))

    def fail(_):
        instance = runtime.ExpenseAssistant(calculations, Mock(interpret=Mock(return_value={'bad': True})))
        return instance.ask('Подведи PRIVATE_QUESTION за сентябрь 2026')

    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as receiver:
        receiver.bind(local_journal)
        receiver.setblocking(False)
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(fail, range(8)))
        packets = []
        while True:
            try:
                packets.append(receiver.recv(1024))
            except BlockingIOError:
                break
    assert len(created) == 8 and len({id(s) for s in created}) == 8
    assert all(s.fileno() == -1 and s.gettimeout() == 0 for s in created)
    assert all(r['status'] == 'INVALID_MODEL_OUTPUT' for r in results)
    assert 1 <= len(packets) <= 8  # Drops allowed; no shared queue/socket state.
    seen = set()
    for packet in packets:
        parts = journal_message(packet).decode('ascii').split()
        assert parts[0] == EVENT
        metadata = dict(part.split('=', 1) for part in parts[1:])
        result = next(r for r in results if r['request_id'] == metadata['request_id'])
        assert_event([packet], result, 'interpretation', 'selection_schema', 'ValidationError')
        assert metadata['request_id'] not in seen
        seen.add(metadata['request_id'])
