"""RH-1 contracts only: synthetic values, no parser/OCR/dataset operations."""
import ast
from dataclasses import fields
from pathlib import Path
import subprocess
import sys

import pytest
from pydantic import ValidationError
from mobile_ocr import MobileOCR
from receipt_models import ReceiptContext, ReceiptResult
from tools.receipt_training.contracts import (
    CaptureMetadata, ContextSnapshot, FrozenOCRSnapshot, GoldDate, GoldField,
    GoldTotal, ParserInputs, PredictionSnapshot, ReceiptGold, ReceiptPrediction,
    RunMetadata,
)
from tools.receipt_training.hashing import canonical_json, content_sha256

ROOT = Path(__file__).resolve().parents[1]
STAMP = '2026-10-07T10:00:00Z'
HASH = 'a' * 64


def ocr_payload():
    return {'engine': 'apple-vision', 'platform': 'ios', 'raw_text': 'TOTAL 23,47',
            'lines': [{'order': 0, 'text': 'TOTAL 23,47', 'tokens': [],
                       'bounding_box': {'x': .1, 'y': .1, 'width': .8, 'height': .1}}]}


def snapshot_values():
    return dict(receipt_id='r_000001', processed_image_sha256=HASH,
                ocr=ocr_payload(), created_at=STAMP)


def run_values():
    return dict(run_id='run_example', created_at=STAMP,
                source=dict(git_head=None, dirty=True, bundle_sha256=HASH),
                runtime=dict(python_version='3.13.0', pydantic_version='2.13.5',
                             unicode_version='15.1.0', decimal_precision=28,
                             decimal_rounding='ROUND_HALF_EVEN',
                             decimal_traps={'InvalidOperation': True}),
                inputs=dict(requested_context=None,
                            detected_context={'language': None, 'country': None},
                            effective_context={'language': None, 'country': None},
                            fallback_date=None, resolver_mode='disabled'),
                preprocessing=dict(identifier='MobileOCR.receipt_lines/ocr_layout-v1',
                                   bundle_sha256=HASH))


def gold_values():
    return dict(receipt_id='r_000001', gold_revision=1, created_at=STAMP,
                merchant={'state': 'unreviewed'}, category={'state': 'unknown'},
                date={'state': 'value', 'value': '2026-10-07'},
                total={'state': 'value', 'value': '23.4700'})


def test_existing_ocr_and_round_trip():
    values = snapshot_values()
    dto = MobileOCR.model_validate(values['ocr'])
    values['ocr'] = dto
    snapshot = FrozenOCRSnapshot.create(**values)
    assert isinstance(snapshot.ocr, MobileOCR)
    assert snapshot.ocr is not dto
    assert snapshot.capture == CaptureMetadata()
    assert FrozenOCRSnapshot.model_validate_json(snapshot.model_dump_json()) == snapshot
    with pytest.raises(ValidationError):
        snapshot.receipt_id = 'changed'
    dto.raw_text = 'caller mutation'
    assert snapshot.ocr.raw_text == 'TOTAL 23,47'


@pytest.mark.parametrize('mutation', ['order', 'raw_text', 'box', 'extra', 'platform'])
def test_invalid_existing_ocr_rejected(mutation):
    values = snapshot_values()
    ocr = values['ocr']
    if mutation == 'order': ocr['lines'][0]['order'] = 1
    if mutation == 'raw_text': ocr['raw_text'] = 'mismatch'
    if mutation == 'box': ocr['lines'][0]['bounding_box']['width'] = 0
    if mutation == 'extra': ocr['currency'] = 'EUR'
    if mutation == 'platform': ocr['platform'] = 'android'
    with pytest.raises(ValidationError): FrozenOCRSnapshot.create(**values)


@pytest.mark.parametrize('value', ['A'*64, 'a'*63, 'g'*64, '', 123])
def test_invalid_image_hash(value):
    with pytest.raises(ValidationError):
        FrozenOCRSnapshot.create(**{**snapshot_values(), 'processed_image_sha256': value})


def test_canonical_hash_and_nonfinite():
    assert canonical_json({'b': 'é', 'a': 1}) == b'{"a":1,"b":"\xc3\xa9"}'
    assert content_sha256({'a': 1, 'b': {'c': 2, 'd': 3}}) == content_sha256({'b': {'d': 3, 'c': 2}, 'a': 1})
    for value in (float('nan'), float('inf'), -float('inf')):
        with pytest.raises(ValueError): canonical_json({'x': value})
        with pytest.raises(ValidationError): CaptureMetadata(settings={'x': value})


def test_identity_normalized_defaults_timestamp_and_id():
    a = FrozenOCRSnapshot.create(**snapshot_values())
    values = snapshot_values()
    values['created_at'] = '2026-10-08T11:00:00Z'
    values['ocr']['warnings'] = []
    values['ocr']['lines'][0]['confidence'] = None
    b = FrozenOCRSnapshot.create(**values)
    assert a.snapshot_id == b.snapshot_id == 'ocr_' + a.snapshot_sha256
    assert a.ocr_payload_sha256 == b.ocr_payload_sha256
    values = a.model_dump(mode='json')
    values['snapshot_id'] = 'ocr_' + 'b'*64
    with pytest.raises(ValidationError): FrozenOCRSnapshot.model_validate(values)


@pytest.mark.parametrize('field', ['ocr', 'capture', 'receipt_id', 'source_image_sha256', 'processed_image_sha256'])
def test_semantic_input_changes_hash(field):
    original = FrozenOCRSnapshot.create(**snapshot_values())
    values = snapshot_values()
    if field == 'ocr':
        values['ocr']['raw_text'] = values['ocr']['lines'][0]['text'] = 'TOTAL 24,47'
    elif field == 'capture': values['capture'] = {'settings': {'language': 'es'}}
    elif field == 'receipt_id': values[field] = 'r_000002'
    else: values[field] = 'b'*64
    changed = FrozenOCRSnapshot.create(**values)
    assert changed.snapshot_sha256 != original.snapshot_sha256
    assert (changed.ocr_payload_sha256 != original.ocr_payload_sha256) == (field == 'ocr')


def test_gold_states_and_exact_decimal():
    gold = ReceiptGold.model_validate(gold_values())
    assert [gold.merchant.state, gold.category.state, gold.total.state] == ['unreviewed', 'unknown', 'value']
    assert gold.total.value == '23.4700'
    assert ReceiptGold.model_validate_json(gold.model_dump_json()).total.value == '23.4700'
    with pytest.raises(ValidationError): ReceiptGold.model_validate({**gold_values(), 'gold_revision': 0})


@pytest.mark.parametrize('value', [dict(state='value'), dict(state='value', value=''),
                                  dict(state='value', value='  '), dict(state='unknown', value='x'),
                                  dict(state='unreviewed', value='x'), dict(state='other')])
def test_invalid_gold_decisions(value):
    with pytest.raises(ValidationError): GoldField.model_validate(value)


@pytest.mark.parametrize('value', ['2026-02-30', '20261007', '2026-1-07', '2026-10-07T00:00:00Z'])
def test_invalid_iso_date(value):
    with pytest.raises(ValidationError): GoldDate(state='value', value=value)
    with pytest.raises(ValidationError): ParserInputs.model_validate({**run_values()['inputs'], 'fallback_date': value})


@pytest.mark.parametrize('value', [23.47, 'NaN', 'Infinity', '2e1', ' 23.47', '23,47'])
def test_invalid_gold_total(value):
    with pytest.raises(ValidationError): GoldTotal(state='value', value=value)


def test_prediction_context_and_resolver_contract():
    assert set(ReceiptPrediction.model_fields) == {f.name for f in fields(ReceiptResult)}
    assert ContextSnapshot.from_context(ReceiptContext('es', 'ES')).model_dump() == {'language': 'es', 'country': 'ES'}
    result = ReceiptResult('Не найдено', 'other', 0.0, None)
    prediction = ReceiptPrediction.from_result(result)
    snap = FrozenOCRSnapshot.create(**snapshot_values())
    artifact = PredictionSnapshot(receipt_id=snap.receipt_id, ocr_snapshot_id=snap.snapshot_id,
                                  ocr_snapshot_sha256=snap.snapshot_sha256, prediction=prediction,
                                  run=RunMetadata.model_validate(run_values()), created_at=STAMP)
    assert PredictionSnapshot.model_validate_json(artifact.model_dump_json()) == artifact
    for mode in ('live', 'brave', 'frozen', None):
        with pytest.raises(ValidationError): ParserInputs.model_validate({**run_values()['inputs'], 'resolver_mode': mode})
    with pytest.raises(ValidationError):
        PredictionSnapshot.model_validate({**artifact.model_dump(mode='json'), 'ocr_snapshot_sha256': 'b'*64})


@pytest.mark.parametrize('model,values', [
    (ReceiptGold, gold_values()), (RunMetadata, run_values()),
    (CaptureMetadata, {}), (ReceiptPrediction, dict(merchant='x', category='other', total=0.0, date=None)),
])
def test_extra_fields_rejected(model, values):
    with pytest.raises(ValidationError): model.model_validate({**values, 'gold': {}})
    with pytest.raises(ValidationError): FrozenOCRSnapshot.create(**{**snapshot_values(), 'extra': 1})


def forbidden_imports(source):
    hits = []
    def forbidden(name):
        return name == 'tools.receipt_training' or name.startswith('tools.receipt_training.')
    for node in ast.walk(ast.parse(source)):
        names = []
        if isinstance(node, ast.Import): names = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            names = [node.module or ''] + [(node.module or '') + '.' + a.name for a in node.names]
        elif isinstance(node, ast.Call) and node.args and isinstance(node.args[0], ast.Constant):
            fn = node.func
            if ((isinstance(fn, ast.Attribute) and fn.attr == 'import_module') or
                (isinstance(fn, ast.Name) and fn.id in ('import_module', '__import__'))):
                if isinstance(node.args[0].value, str): names = [node.args[0].value]
        hits.extend(name for name in names if forbidden(name))
    return hits


@pytest.mark.parametrize('source', ['import tools.receipt_training.contracts',
                                  'from tools import receipt_training',
                                  'from tools.receipt_training import contracts',
                                  'importlib.import_module("tools.receipt_training.contracts")'])
def test_architectural_guard_detects_import_forms(source):
    assert forbidden_imports(source)


def test_production_has_no_reverse_imports():
    # Root backend + backend packages, including function-local imports.
    paths = list(ROOT.glob('*.py'))
    for folder in ('assistant_foundation', 'category_rules'):
        paths.extend((ROOT / folder).rglob('*.py'))
    # Manifest protects additional/new deployed packages beyond this source scope.
    paths.extend(ROOT / line.strip() for line in
                 (ROOT / 'deployment/linux/runtime_manifest.txt').read_text().splitlines()
                 if line.strip().endswith('.py'))
    assert paths
    hits = [(str(p.relative_to(ROOT)), forbidden_imports(p.read_text())) for p in set(paths)]
    assert not [(p, names) for p, names in hits if names]


def test_deployment_excludes_harness_and_diagnostics():
    paths = (ROOT / 'deployment/linux/runtime_manifest.txt').read_text().splitlines()
    for path in paths:
        parts = Path(path.strip()).parts
        assert not any(part in ('..',) for part in parts)
        assert not path.strip().startswith(('tools/receipt_training', 'diagnostics/receipt_training'))


def test_import_safety_in_fresh_process():
    script = '''
import sys, importlib.abc
class Deny(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if (fullname in {'db', 'receipt_service', 'merchant_search', 'ocr', 'receipt_parser'}
            or fullname.startswith(('api_', 'assistant_foundation', 'ocr_apple', 'ocr_paddle'))):
            raise AssertionError('Forbidden import: ' + fullname)
sys.meta_path.insert(0, Deny())
import tools.receipt_training.contracts
'''
    completed = subprocess.run([sys.executable, '-c', script], cwd=ROOT, capture_output=True, text=True)
    assert completed.returncode == 0, completed.stderr


@pytest.mark.parametrize('version', [True, 1.0, '1', 2])
def test_schema_version_is_exact_integer(version):
    with pytest.raises(ValidationError):
        FrozenOCRSnapshot.create(**{**snapshot_values(), 'schema_version': version})
    with pytest.raises(ValidationError):
        ReceiptGold.model_validate({**gold_values(), 'schema_version': version})


def test_training_contract_examples_use_synthetic_values():
    assert FrozenOCRSnapshot.create(**snapshot_values())
    assert ReceiptGold.model_validate(gold_values())
