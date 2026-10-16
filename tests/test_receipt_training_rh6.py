"""RH-6 frozen batch preflight, resume and offline boundary checks."""
import json
from pathlib import Path

import pytest
from receipt_models import ReceiptContext
from tools.receipt_training import batch, runner, store
from tools.receipt_training.batch_contracts import BatchParseSelection
from tools.receipt_training.cli import main
from tools.receipt_training.contracts import FrozenOCRSnapshot
from tools.receipt_training.hashing import canonical_json
from test_receipt_training_rh3 import sample


def selection(sample):
    s = sample[1]
    return dict(schema_version=1, cases=[dict(receipt_id=s.receipt_id,
                engine=s.ocr.engine, snapshot_id=s.snapshot_id)])


def add_case(sample, tmp_path):
    root, first = sample
    image = tmp_path / 'second.jpg'; image.write_bytes(b'second image')
    store.import_images(root, [image])
    source = store.load_receipt_source(root, 'r_000002')
    data = first.model_dump(mode='json')
    data.pop('snapshot_id')
    data.update(receipt_id=source.receipt_id, source_image_sha256=source.source_image_sha256,
                processed_image_sha256=source.source_image_sha256)
    second = FrozenOCRSnapshot.create(**data)
    store.store_ocr_snapshot(root, second, image)
    value = selection(sample)
    value['cases'].append(dict(receipt_id=second.receipt_id, engine=second.ocr.engine,
                               snapshot_id=second.snapshot_id))
    return value


def test_parse_resume_and_status(sample, tmp_path, monkeypatch):
    root = sample[0]; chosen = add_case(sample, tmp_path)
    calls = []; original = runner.run_receipt_parser
    def traced(*args, **kwargs):
        calls.append((args[1], kwargs['run_id']))
        return original(*args, **kwargs)
    monkeypatch.setattr(runner, 'run_receipt_parser', traced)
    result = batch.run_batch(root, chosen, run_id='baseline')
    assert (result['parsed_new'], result['existing'], result['failed']) == (2, 0, 0)
    assert calls == [('r_000001', 'baseline'), ('r_000002', 'baseline')]
    paths = list((root / 'runs').rglob('*.json'))
    before = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in paths}
    result = batch.run_batch(root, chosen, run_id='baseline')
    assert (result['parsed_new'], result['existing'], result['failed']) == (0, 2, 0)
    assert len(calls) == 2
    assert before == {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in paths}
    assert batch.run_status(root, 'baseline') == dict(run_id='baseline', selected=2, predictions=2, missing=0)
    assert store.validate_dataset(root).valid


def test_failure_stops_and_resumes(sample, tmp_path, monkeypatch):
    chosen = add_case(sample, tmp_path); original = runner.run_receipt_parser
    def fail_second(*args, **kwargs):
        if args[1] == 'r_000002': raise RuntimeError('interrupted')
        return original(*args, **kwargs)
    monkeypatch.setattr(runner, 'run_receipt_parser', fail_second)
    result = batch.run_batch(sample[0], chosen, run_id='partial')
    assert result['parsed_new'] == 1 and result['failed'] == 1
    assert result['cases'][-1] == dict(**chosen['cases'][1], status='failed', error='interrupted')
    assert batch.run_status(sample[0], 'partial')['missing'] == 1
    monkeypatch.setattr(runner, 'run_receipt_parser', original)
    result = batch.run_batch(sample[0], chosen, run_id='partial')
    assert result['parsed_new'] == result['existing'] == 1


@pytest.mark.parametrize('bad', ['empty', 'duplicate', 'missing_receipt', 'missing_snapshot', 'engine', 'corrupt'])
def test_entire_preflight_before_parser(sample, tmp_path, monkeypatch, bad):
    chosen = add_case(sample, tmp_path)
    if bad == 'empty': chosen['cases'] = []
    elif bad == 'duplicate': chosen['cases'].append(chosen['cases'][0])
    elif bad == 'missing_receipt': chosen['cases'][1]['receipt_id'] = 'r_999999'
    elif bad == 'missing_snapshot': chosen['cases'][1]['snapshot_id'] = 'ocr_' + '0' * 64
    elif bad == 'engine': chosen['cases'][1]['engine'] = 'ml-kit'
    else:
        case = chosen['cases'][1]
        (sample[0] / 'receipts' / case['receipt_id'] / 'ocr' / case['engine'] /
         (case['snapshot_id'] + '.json')).write_bytes(b'corrupt')
    def denied(*a, **k): pytest.fail('parser called during invalid preflight')
    monkeypatch.setattr(runner, 'run_receipt_parser', denied)
    with pytest.raises(ValueError): batch.run_batch(sample[0], chosen, run_id='bad')
    assert not (sample[0] / 'runs').exists()


@pytest.mark.parametrize('change', ['selection', 'order', 'context', 'fallback', 'runtime', 'source', 'preprocessing', 'corrupt_prediction', 'corrupt_selection'])
def test_resume_conflicts_fail_before_parser(sample, tmp_path, monkeypatch, change):
    chosen = add_case(sample, tmp_path)
    batch.run_batch(sample[0], chosen, run_id='fixed')
    kwargs = {}
    if change == 'selection': chosen['cases'].pop()
    elif change == 'order': chosen['cases'].reverse()
    elif change == 'context': kwargs['requested_context'] = ReceiptContext('es', 'ES')
    elif change == 'fallback': kwargs['fallback_date'] = '2026-01-01'
    elif change == 'runtime':
        orig = runner.collect_runtime_identity()
        monkeypatch.setattr(runner, 'collect_runtime_identity', lambda: orig.model_copy(update={'decimal_precision': 42}))
    elif change in ('source', 'preprocessing'):
        from tools.receipt_training import source_identity
        name = 'collect_source_identity' if change == 'source' else 'collect_preprocessing_identity'
        orig = getattr(source_identity, name)()
        monkeypatch.setattr(source_identity, name, lambda: orig.model_copy(update={'bundle_sha256': '0' * 64}))
    else:
        folder = sample[0] / 'runs' / 'fixed'
        path = folder / 'selection.json' if change == 'corrupt_selection' else next((folder / 'predictions').rglob('*.json'))
        path.write_bytes(b'{}')
    def denied(*a, **k): pytest.fail('parser called for conflict')
    monkeypatch.setattr(runner, 'run_receipt_parser', denied)
    with pytest.raises(ValueError): batch.run_batch(sample[0], chosen, run_id='fixed', **kwargs)


def test_helper_missing_ambiguous_and_no_gold(sample, tmp_path, monkeypatch):
    def denied(*a, **k): pytest.fail('GOLD accessed')
    for name in ('list_receipts', '_gold_list', 'load_gold_revision', 'load_latest_gold'):
        monkeypatch.setattr(store, name, denied)
    root, first = sample
    gold = root / 'receipts' / first.receipt_id / 'gold'; gold.mkdir(); (gold / 'gold_0001.json').write_bytes(b'corrupt')
    image = tmp_path / 'missing.jpg'; image.write_bytes(b'no OCR'); store.import_images(root, [image])
    chosen, missing = batch.make_parse_selection(root, 'apple-vision')
    assert len(chosen.cases) == 1 and missing == ['r_000002']
    assert batch.run_batch(root, chosen, run_id='no_gold')['parsed_new'] == 1
    assert batch.run_status(root, 'no_gold')['missing'] == 0
    data = first.model_dump(mode='json'); data.pop('snapshot_id'); data['capture']['engine_version'] = 'different'
    other = FrozenOCRSnapshot.create(**data)
    store.store_ocr_snapshot(root, other, tmp_path / 'image.heic')
    with pytest.raises(ValueError, match='explicit selection manually'):
        batch.make_parse_selection(root, 'apple-vision')
    # An explicit selection can still choose either frozen snapshot.
    assert batch.run_batch(root, chosen, run_id='no_gold')['existing'] == 1


def test_cli(sample, tmp_path, capsys):
    root = sample[0]; output = tmp_path / 'selection.json'
    base = ['--dataset-root', str(root)]
    assert main(['make-parse-selection', *base, '--engine', 'apple-vision', '--output', str(output)]) == 0
    assert json.loads(capsys.readouterr().out)['missing'] == []
    args = ['parse-batch', *base, '--selection', str(output), '--run-id', 'cli']
    assert main(args) == 0
    assert json.loads(capsys.readouterr().out)['parsed_new'] == 1
    assert main(args) == 0
    assert json.loads(capsys.readouterr().out)['existing'] == 1
    assert main(['run-status', *base, '--run-id', 'cli']) == 0
    assert json.loads(capsys.readouterr().out)['missing'] == 0


@pytest.mark.parametrize('kwargs', [dict(run_id='../escape'), dict(run_id='bad', fallback_date='bad'),
                                   dict(run_id='bad', requested_context=ReceiptContext('xx', None))])
def test_invalid_inputs_do_not_write(sample, kwargs):
    with pytest.raises(ValueError): batch.run_batch(sample[0], selection(sample), **kwargs)
    assert not (sample[0] / 'runs').exists()


def test_empty_run_after_first_error_can_resume(sample, monkeypatch):
    original = runner.run_receipt_parser
    def fail(*a, **k): raise RuntimeError('first case failed')
    monkeypatch.setattr(runner, 'run_receipt_parser', fail)
    assert batch.run_batch(sample[0], selection(sample), run_id='empty')['failed'] == 1
    assert store.validate_dataset(sample[0]).valid
    monkeypatch.setattr(runner, 'run_receipt_parser', original)
    assert batch.run_batch(sample[0], selection(sample), run_id='empty')['parsed_new'] == 1


def test_existing_rh3_prediction_is_adopted_without_parser(sample, monkeypatch):
    root, snapshot = sample
    runner.run_receipt_parser(root, snapshot.receipt_id, engine=snapshot.ocr.engine,
                              snapshot_id=snapshot.snapshot_id, run_id='legacy')
    def denied(*a, **k): pytest.fail('existing RH-3 case reparsed')
    monkeypatch.setattr(runner, 'run_receipt_parser', denied)
    assert batch.run_batch(root, selection(sample), run_id='legacy')['existing'] == 1


def test_fresh_process_offline_boundary(sample):
    import subprocess
    import sys
    script = '''
import builtins, json, socket, sqlite3, sys, urllib.request
from pathlib import Path
original_import = builtins.__import__
forbidden = ('receipt_service', 'db', 'api_', 'merchant_search', 'ocr', 'assistant_foundation',
             'tools.receipt_training.evaluator')
def guarded(name, *args, **kwargs):
    if name == 'ocr' or any(name.startswith(p) for p in forbidden if p != 'ocr'):
        raise AssertionError('Forbidden import: ' + name)
    return original_import(name, *args, **kwargs)
builtins.__import__ = guarded
def deny(*a, **k): raise AssertionError('Forbidden boundary')
socket.socket = socket.create_connection = sqlite3.connect = urllib.request.urlopen = deny
original_read = Path.read_bytes
def read(path):
    assert 'gold' not in path.parts
    return original_read(path)
Path.read_bytes = read
from tools.receipt_training import batch, store
for name in ('list_receipts', '_gold_list', '_load_gold', 'load_gold_revision', 'load_latest_gold'):
    setattr(store, name, deny)
chosen, missing = batch.make_parse_selection(sys.argv[1], 'apple-vision')
assert not missing
assert batch.run_batch(sys.argv[1], chosen, run_id='denial')['parsed_new'] == 1
assert batch.run_batch(sys.argv[1], chosen, run_id='denial')['existing'] == 1
assert batch.run_status(sys.argv[1], 'denial')['missing'] == 0
'''
    result = subprocess.run([sys.executable, '-c', script, str(sample[0])], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr


def test_cli_failure_json(sample, tmp_path, monkeypatch, capsys):
    path = tmp_path / 'chosen.json'; path.write_text(json.dumps(selection(sample)))
    def denied(*a, **k): raise RuntimeError('runtime failure')
    monkeypatch.setattr(runner, 'run_receipt_parser', denied)
    assert main(['parse-batch', '--dataset-root', str(sample[0]), '--selection', str(path), '--run-id', 'failed']) == 1
    result = json.loads(capsys.readouterr().out)
    assert result['failed'] == 1 and result['cases'][0]['snapshot_id'] == sample[1].snapshot_id


def test_outside_selection_prediction_rejected(sample, tmp_path):
    chosen = add_case(sample, tmp_path)
    batch.run_batch(sample[0], dict(schema_version=1, cases=chosen['cases'][:1]), run_id='bound')
    with pytest.raises(ValueError, match='outside run selection'):
        runner.run_receipt_parser(sample[0], chosen['cases'][1]['receipt_id'],
            engine='apple-vision', snapshot_id=chosen['cases'][1]['snapshot_id'], run_id='bound')


def test_output_parent_alias_and_write_once(sample, tmp_path, capsys):
    alias = tmp_path / 'alias'; alias.symlink_to(tmp_path, target_is_directory=True)
    path = alias / 'out.json'
    args = ['make-parse-selection', '--dataset-root', str(sample[0]), '--engine', 'apple-vision', '--output', str(path)]
    assert main(args) == 0
    capsys.readouterr()
    before = path.read_bytes(), path.stat().st_mtime_ns
    assert main(args) == 0
    assert before == (path.read_bytes(), path.stat().st_mtime_ns)
    capsys.readouterr()
    path.write_bytes(b'foreign')
    assert main(args) == 1
    assert path.read_bytes() == b'foreign'


def test_missing_only_helper_reports_ids(sample):
    with pytest.raises(ValueError, match="missing receipts: \\['r_000001'\\]"):
        batch.make_parse_selection(sample[0], 'ml-kit')
