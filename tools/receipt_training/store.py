"""Single-writer external filesystem store; no parser, OCR or runtime data access."""
from dataclasses import dataclass, field
from datetime import datetime, timezone
import hashlib
import os
from pathlib import Path
import re
import tempfile
from typing import Literal
from uuid import uuid4

from pydantic import StrictInt, StrictStr
from .contracts import Contract, FrozenOCRSnapshot, ReceiptGold, SHA256
from .hashing import canonical_json

REPOSITORY = Path(__file__).resolve().parents[2]
EXTENSIONS = {'.jpg', '.jpeg', '.png', '.heic', '.heif', '.webp'}
ENGINES = ('apple-vision', 'ml-kit')
RID = re.compile(r'r_[0-9]{6}')
SID = re.compile(r'ocr_[0-9a-f]{64}')


class IntegrityError(ValueError):
    """Invalid binding, corrupt artifact or unsafe store path; never repaired."""


class DatasetMarker(Contract):
    schema_version: Literal[1] = 1
    dataset_type: Literal['qinndy_receipt_training'] = 'qinndy_receipt_training'
    created_at: datetime
    dataset_id: StrictStr


class ReceiptSource(Contract):
    schema_version: Literal[1] = 1
    receipt_id: StrictStr
    source_image_sha256: SHA256
    original_filename: StrictStr
    stored_filename: StrictStr
    byte_size: StrictInt
    imported_at: datetime


@dataclass(frozen=True)
class ImportResult:
    receipt_id: str
    original_filename: str
    duplicate: bool


@dataclass
class ValidationReport:
    errors: list[dict[str, str]] = field(default_factory=list)
    receipts: int = 0

    @property
    def valid(self):
        return not self.errors


def _now():
    return datetime.now(timezone.utc)


def _hash(data):
    return hashlib.sha256(data).hexdigest()


def _root(dataset_root):
    root = Path(dataset_root).expanduser().resolve()
    if root == REPOSITORY or root.is_relative_to(REPOSITORY):
        raise IntegrityError('Dataset root must be outside repository')
    # Explicit guard for the documented Linux runtime roots; no production config import.
    for protected in (Path('/var/lib/qinndy').resolve(), Path('/opt/qinndy').resolve()):
        if root == protected or root.is_relative_to(protected):
            raise IntegrityError('Dataset root must be outside production runtime roots')
    return root


def _safe(path):
    # Reject symlink artifacts/parents, even links staying within dataset.
    for p in (path, *path.parents):
        if p.is_symlink():
            raise IntegrityError(f'Symlink store path: {path}')
    return path


def _mkdir(path):
    _safe(path)
    if path.exists():
        if not path.is_dir(): raise IntegrityError(f'Expected directory: {path}')
        return
    _mkdir(path.parent)
    path.mkdir(mode=0o700)


def _read(path):
    try:
        return _safe(path).read_bytes()
    except OSError as exc:
        raise IntegrityError(f'Cannot read {path}: {exc}') from exc


def _json(path, model):
    try:
        value = model.model_validate_json(_read(path))
        if canonical_json(value.model_dump(mode='json')) != _read(path):
            raise IntegrityError(f'Noncanonical artifact: {path}')
        return value
    except ValueError as exc:
        raise IntegrityError(f'Invalid {path}: {exc}') from exc


def _bytes(model):
    # Round-trip validation catches nested mutation/unchecked model_copy updates.
    try:
        validated = type(model).model_validate_json(model.model_dump_json())
        return validated, canonical_json(validated.model_dump(mode='json'))
    except ValueError as exc:
        raise IntegrityError(f'Invalid storage contract: {exc}') from exc


def _write_once(path, data):
    _safe(path)
    if path.exists():
        if _read(path) != data: raise IntegrityError(f'Write-once conflict: {path}')
        return
    _mkdir(path.parent)
    fd, name = tempfile.mkstemp(prefix='.pending-', dir=path.parent)
    temporary = Path(name)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        # Atomic no-replace publication. mkstemp provides 0600; no global umask change.
        try: os.link(temporary, path)
        except FileExistsError:
            if _read(path) != data: raise IntegrityError(f'Write-once conflict: {path}')
    finally:
        temporary.unlink(missing_ok=True)


def _open(dataset_root):
    root = _root(dataset_root)
    _json(root / 'dataset.json', DatasetMarker)
    if not _safe(root / 'receipts').is_dir(): raise IntegrityError('Missing receipts directory')
    return root


def init_dataset(dataset_root):
    root = _root(dataset_root)
    if root.exists():
        if (root / 'dataset.json').exists():
            _open(root)
            return _json(root / 'dataset.json', DatasetMarker)
        # Never adopt an existing foreign directory, even empty.
        raise IntegrityError('Existing directory is not a marked dataset')
    _mkdir(root)
    _mkdir(root / 'receipts')
    marker = DatasetMarker(created_at=_now(), dataset_id=str(uuid4()))
    _write_once(root / 'dataset.json', _bytes(marker)[1])
    return marker


def _receipt(root, receipt_id):
    if not isinstance(receipt_id, str) or not RID.fullmatch(receipt_id) or receipt_id == 'r_000000':
        raise IntegrityError('Invalid receipt ID')
    path = _safe(root / 'receipts' / receipt_id)
    if not path.is_dir(): raise IntegrityError(f'Receipt does not exist: {receipt_id}')
    return path


def _sources(root):
    result = []
    for path in sorted(_safe(root / 'receipts').iterdir()):
        _receipt(root, path.name)
        result.append(_source(root, path.name))
    return result


def _source(root, receipt_id):
    receipt = _receipt(root, receipt_id)
    source = _json(receipt / 'source/source.json', ReceiptSource)
    if source.receipt_id != receipt_id or source.byte_size < 0:
        raise IntegrityError('Source receipt/size mismatch')
    extension = Path(source.original_filename).suffix.lower()
    if (extension not in EXTENSIONS or Path(source.original_filename).name != source.original_filename
            or '/' in source.original_filename or '\\' in source.original_filename
            or source.stored_filename != 'image' + extension):
        raise IntegrityError('Source filename mismatch')
    image = _read(receipt / 'source' / source.stored_filename)
    if len(image) != source.byte_size or _hash(image) != source.source_image_sha256:
        raise IntegrityError('Source image size/hash mismatch')
    return source


def load_receipt_source(dataset_root, receipt_id):
    return _source(_open(dataset_root), receipt_id)


def import_images(dataset_root, paths):
    root = _open(dataset_root)
    sources = _sources(root)
    index = {s.source_image_sha256: s.receipt_id for s in sources}
    if len(index) != len(sources): raise IntegrityError('Duplicate source hashes')
    sequence = max((int(s.receipt_id[2:]) for s in sources), default=0)
    results = []
    for input_path in paths:
        path = Path(input_path).expanduser()
        extension = path.suffix.lower()
        if extension not in EXTENSIONS or not path.is_file():
            raise IntegrityError(f'Expected explicit supported image file: {path}')
        data = path.read_bytes()
        digest = _hash(data)
        if digest in index:
            results.append(ImportResult(index[digest], path.name, True))
            continue
        sequence += 1
        if sequence > 999999: raise IntegrityError('Receipt sequence exhausted')
        receipt_id = f'r_{sequence:06d}'
        receipt = root / 'receipts' / receipt_id
        _mkdir(receipt)
        source = ReceiptSource(receipt_id=receipt_id, source_image_sha256=digest,
                               original_filename=path.name, stored_filename='image' + extension,
                               byte_size=len(data), imported_at=_now())
        _write_once(receipt / 'source' / source.stored_filename, data)
        _write_once(receipt / 'source/source.json', _bytes(source)[1])
        index[digest] = receipt_id
        results.append(ImportResult(receipt_id, path.name, False))
    return results


def _binding(root, value):
    source = _source(root, value.receipt_id)
    if value.source_image_sha256 is None or value.source_image_sha256 != source.source_image_sha256:
        raise IntegrityError('Required source hash binding mismatch')
    return _receipt(root, value.receipt_id)


def store_ocr_snapshot(dataset_root, snapshot, processed_image_path):
    root = _open(dataset_root)
    snapshot, data = _bytes(snapshot)
    receipt = _binding(root, snapshot)
    processed = Path(processed_image_path).read_bytes()
    if _hash(processed) != snapshot.processed_image_sha256:
        raise IntegrityError('Processed image hash mismatch')
    target = receipt / 'ocr' / snapshot.ocr.engine / (snapshot.snapshot_id + '.json')
    if target.exists():
        existing = _load_ocr(root, snapshot.receipt_id, snapshot.ocr.engine, snapshot.snapshot_id)
        if _bytes(existing)[1] != data: raise IntegrityError('Snapshot write-once conflict')
        return existing
    _write_once(receipt / 'processed' / (snapshot.processed_image_sha256 + '.bin'), processed)
    _write_once(target, data)
    return _load_ocr(root, snapshot.receipt_id, snapshot.ocr.engine, snapshot.snapshot_id)


def _load_ocr(root, receipt_id, engine, snapshot_id):
    if engine not in ENGINES or not SID.fullmatch(snapshot_id): raise IntegrityError('Invalid OCR address')
    receipt = _receipt(root, receipt_id)
    snapshot = _json(receipt / 'ocr' / engine / (snapshot_id + '.json'), FrozenOCRSnapshot)
    if snapshot.receipt_id != receipt_id or snapshot.ocr.engine != engine or snapshot.snapshot_id != snapshot_id:
        raise IntegrityError('OCR filename/engine/receipt mismatch')
    _binding(root, snapshot)
    processed = _read(receipt / 'processed' / (snapshot.processed_image_sha256 + '.bin'))
    if _hash(processed) != snapshot.processed_image_sha256: raise IntegrityError('Processed artifact hash mismatch')
    return snapshot


def load_ocr_snapshot(dataset_root, receipt_id, engine, snapshot_id):
    return _load_ocr(_open(dataset_root), receipt_id, engine, snapshot_id)


def _ocr_list(root, receipt_id):
    folder = _safe(_receipt(root, receipt_id) / 'ocr')
    result = []
    if not folder.exists(): return result
    for engine in sorted(_safe(folder).iterdir()):
        if engine.name not in ENGINES or not _safe(engine).is_dir(): raise IntegrityError('Invalid OCR engine directory')
        for path in sorted(engine.iterdir()):
            if path.suffix != '.json': raise IntegrityError('Invalid OCR filename')
            result.append(_load_ocr(root, receipt_id, engine.name, path.stem))
    return result


def list_ocr_snapshots(dataset_root, receipt_id):
    return _ocr_list(_open(dataset_root), receipt_id)


def _gold_list(root, receipt_id):
    folder = _safe(_receipt(root, receipt_id) / 'gold')
    if not folder.exists(): return []
    revisions = []
    for path in sorted(_safe(folder).iterdir()):
        match = re.fullmatch(r'gold_([0-9]{4,})\.json', path.name)
        if not match: raise IntegrityError('Invalid GOLD filename')
        revision = int(match[1])
        if path.name != f'gold_{revision:04d}.json': raise IntegrityError('Noncanonical GOLD filename')
        _load_gold(root, receipt_id, revision)
        revisions.append(revision)
    revisions.sort()
    if revisions != list(range(1, len(revisions) + 1)): raise IntegrityError('GOLD revisions must be contiguous from 1')
    return revisions


def _load_gold(root, receipt_id, revision):
    if type(revision) is not int or revision < 1: raise IntegrityError('Invalid GOLD revision')
    receipt = _receipt(root, receipt_id)
    gold = _json(receipt / 'gold' / f'gold_{revision:04d}.json', ReceiptGold)
    if gold.receipt_id != receipt_id or gold.gold_revision != revision:
        raise IntegrityError('GOLD filename/receipt/revision mismatch')
    _binding(root, gold)
    return gold


def store_gold_revision(dataset_root, gold):
    root = _open(dataset_root)
    gold, data = _bytes(gold)
    receipt = _binding(root, gold)
    revisions = _gold_list(root, gold.receipt_id)
    if gold.gold_revision in revisions:
        existing = _load_gold(root, gold.receipt_id, gold.gold_revision)
        if _bytes(existing)[1] != data: raise IntegrityError('GOLD write-once conflict')
        return existing
    if gold.gold_revision != len(revisions) + 1: raise IntegrityError('Next GOLD revision must be latest + 1')
    _write_once(receipt / 'gold' / f'gold_{gold.gold_revision:04d}.json', data)
    return _load_gold(root, gold.receipt_id, gold.gold_revision)


def list_gold_revisions(dataset_root, receipt_id):
    return _gold_list(_open(dataset_root), receipt_id)


def load_gold_revision(dataset_root, receipt_id, revision):
    root = _open(dataset_root)
    _gold_list(root, receipt_id)
    return _load_gold(root, receipt_id, revision)


def load_latest_gold(dataset_root, receipt_id):
    root = _open(dataset_root)
    revisions = _gold_list(root, receipt_id)
    return _load_gold(root, receipt_id, revisions[-1]) if revisions else None


def list_receipts(dataset_root):
    root = _open(dataset_root)
    result = []
    sources = _sources(root)
    if len({s.source_image_sha256 for s in sources}) != len(sources): raise IntegrityError('Duplicate source hashes')
    for source in sources:
        snapshots = _ocr_list(root, source.receipt_id)
        revisions = _gold_list(root, source.receipt_id)
        result.append({**source.model_dump(mode='json'),
                       'ocr_snapshot_counts': {e: sum(s.ocr.engine == e for s in snapshots) for e in ENGINES},
                       'gold_revision_count': len(revisions), 'latest_gold_revision': max(revisions, default=None)})
    return result


def validate_dataset(dataset_root):
    report = ValidationReport()
    try: root = _open(dataset_root)
    except (ValueError, OSError) as exc:
        report.errors.append({'path': 'dataset', 'error': str(exc)})
        return report
    if not {p.name for p in root.iterdir()}.issubset({'dataset.json', 'receipts', 'runs', 'evaluations', 'splits'}):
        report.errors.append({'path': 'dataset', 'error': 'Unexpected dataset artifact'})
    try:
        folder = _safe(root / 'splits')
        if folder.exists():
            from .splits import load_split_policy
            for path in sorted(folder.iterdir()):
                if path.suffix != '.json':
                    raise IntegrityError('Unexpected split artifact')
                load_split_policy(root, path.stem)
    except (ValueError, OSError) as exc:
        report.errors.append({'path': 'splits', 'error': str(exc)})
    hashes = set()
    for path in sorted((root / 'receipts').iterdir()):
        try:
            source = _source(root, path.name)
            if source.source_image_sha256 in hashes: raise IntegrityError('Duplicate source hash')
            hashes.add(source.source_image_sha256)
            _ocr_list(root, path.name)
            _gold_list(root, path.name)
            # Also verify orphan processed artifacts, never silently repair them.
            if any(p.name not in {'source', 'processed', 'ocr', 'gold'} for p in path.iterdir()):
                raise IntegrityError('Unexpected receipt artifact')
            source_folder = _safe(path / 'source')
            if {p.name for p in source_folder.iterdir()} != {'source.json', source.stored_filename}:
                raise IntegrityError('Unexpected source artifact')
            processed = _safe(path / 'processed')
            if processed.exists():
                for artifact in _safe(processed).iterdir():
                    if not re.fullmatch(r'[0-9a-f]{64}\.bin', artifact.name) or _hash(_read(artifact)) != artifact.stem:
                        raise IntegrityError('Processed filename/hash mismatch')
            report.receipts += 1
        except (ValueError, OSError) as exc:
            report.errors.append({'path': str(path.relative_to(root)), 'error': str(exc)})
    try:
        runs = _safe(root / 'runs')
        if runs.exists():
            for run in sorted(runs.iterdir()):
                try: _predictions(root, run.name)
                except (ValueError, OSError) as exc:
                    report.errors.append({'path': str(run.relative_to(root)), 'error': str(exc)})
    except (ValueError, OSError) as exc:
        report.errors.append({'path': 'runs', 'error': str(exc)})
    try:
        evaluations = _safe(root / 'evaluations')
        if evaluations.exists():
            for folder in sorted(evaluations.iterdir()):
                try: load_evaluation(root, folder.name)
                except (ValueError, OSError) as exc:
                    report.errors.append({'path': str(folder.relative_to(root)), 'error': str(exc)})
    except (ValueError, OSError) as exc:
        report.errors.append({'path': 'evaluations', 'error': str(exc)})
    return report


# RH-3: prediction storage deliberately never calls GOLD helpers or receipt listing.
def validate_run_id(run_id):
    if (not isinstance(run_id, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,127}', run_id)
            or '..' in run_id):
        raise IntegrityError('Unsafe run ID')
    return run_id


def _prediction_path(root, run_id, receipt_id, snapshot_id):
    validate_run_id(run_id)
    _receipt(root, receipt_id)
    if not isinstance(snapshot_id, str) or not SID.fullmatch(snapshot_id):
        raise IntegrityError('Invalid prediction snapshot ID')
    return _safe(root / 'runs' / run_id / 'predictions' / receipt_id / (snapshot_id + '.json'))


def _prediction_ocr(root, prediction):
    # Prediction v1 has no separate engine field; find this exact ID, never latest.
    receipt = _receipt(root, prediction.receipt_id)
    matches = [e for e in ENGINES if (receipt / 'ocr' / e / (prediction.ocr_snapshot_id + '.json')).exists()]
    if len(matches) != 1: raise IntegrityError('Prediction needs exactly one matching OCR snapshot')
    snapshot = _load_ocr(root, prediction.receipt_id, matches[0], prediction.ocr_snapshot_id)
    if snapshot.snapshot_sha256 != prediction.ocr_snapshot_sha256:
        raise IntegrityError('Prediction OCR hash mismatch')
    return snapshot


def _load_prediction(root, run_id, receipt_id, snapshot_id):
    from .contracts import PredictionSnapshot
    artifact = _json(_prediction_path(root, run_id, receipt_id, snapshot_id), PredictionSnapshot)
    if (artifact.run.run_id != run_id or artifact.receipt_id != receipt_id
            or artifact.ocr_snapshot_id != snapshot_id):
        raise IntegrityError('Prediction path/payload binding mismatch')
    _prediction_ocr(root, artifact)
    return artifact


def _run_invariants(artifact):
    run = artifact.run.model_dump(mode='json')
    return {key: run[key] for key in ('source', 'runtime', 'preprocessing')} | {
        key: run['inputs'][key] for key in ('resolver_mode', 'fallback_date', 'requested_context')}


def _predictions(root, run_id):
    validate_run_id(run_id)
    folder = _safe(root / 'runs' / run_id)
    if not folder.is_dir() or {p.name for p in folder.iterdir()} not in ({'predictions'}, {'predictions', 'selection.json'}):
        raise IntegrityError('Invalid run directory structure')
    predictions = _safe(folder / 'predictions')
    result = []
    for receipt in sorted(predictions.iterdir()):
        _receipt(root, receipt.name)
        for file in sorted(_safe(receipt).iterdir()):
            if file.suffix != '.json': raise IntegrityError('Invalid prediction filename')
            result.append(_load_prediction(root, run_id, receipt.name, file.stem))
    if result and any(_run_invariants(p) != _run_invariants(result[0]) for p in result[1:]):
        raise IntegrityError('Inconsistent run invariants')
    if (folder / 'selection.json').exists():
        selection = _load_parse_selection(root, run_id)
        allowed = {(c.receipt_id, c.snapshot_id) for c in selection.cases}
        if any((p.receipt_id, p.ocr_snapshot_id) not in allowed for p in result):
            raise IntegrityError('Prediction outside run selection')
    return result


def _load_parse_selection(root, run_id):
    from .batch_contracts import BatchParseSelection
    validate_run_id(run_id)
    path = _safe(root / 'runs' / run_id / 'selection.json')
    if not path.exists():
        raise IntegrityError('RH-6 selection.json required for this run')
    selection = _json(path, BatchParseSelection)
    for case in selection.cases:
        _load_ocr(root, case.receipt_id, case.engine, case.snapshot_id)
    return selection


def load_parse_selection(dataset_root, run_id):
    return _load_parse_selection(_open(dataset_root), run_id)


def store_parse_selection(dataset_root, run_id, selection):
    from .batch_contracts import BatchParseSelection
    root = _open(dataset_root)
    validate_run_id(run_id)
    selection = BatchParseSelection.model_validate_json(selection.model_dump_json())
    for case in selection.cases:
        _load_ocr(root, case.receipt_id, case.engine, case.snapshot_id)
    folder = _safe(root / 'runs' / run_id)
    if folder.exists():
        existing = _predictions(root, run_id)
        allowed = {(c.receipt_id, c.snapshot_id) for c in selection.cases}
        if any((p.receipt_id, p.ocr_snapshot_id) not in allowed for p in existing):
            raise IntegrityError('Prediction outside run selection')
    _mkdir(folder / 'predictions')
    _write_once(folder / 'selection.json', _bytes(selection)[1])
    return _load_parse_selection(root, run_id)


def store_prediction_snapshot(dataset_root, prediction):
    from .contracts import PredictionSnapshot
    root = _open(dataset_root)
    # Explicit contract round-trip rather than trusting arbitrary model type.
    artifact = PredictionSnapshot.model_validate_json(prediction.model_dump_json())
    data = canonical_json(artifact.model_dump(mode='json'))
    target = _prediction_path(root, artifact.run.run_id, artifact.receipt_id, artifact.ocr_snapshot_id)
    _prediction_ocr(root, artifact)
    folder = _safe(root / 'runs' / artifact.run.run_id)
    if folder.exists():
        existing = _predictions(root, artifact.run.run_id)
        if existing and _run_invariants(existing[0]) != _run_invariants(artifact):
            raise IntegrityError('Run invariant conflict')
    if (folder / 'selection.json').exists():
        selection = _load_parse_selection(root, artifact.run.run_id)
        if (artifact.receipt_id, artifact.ocr_snapshot_id) not in {
                (c.receipt_id, c.snapshot_id) for c in selection.cases}:
            raise IntegrityError('Prediction outside run selection')
    _write_once(target, data)
    return _load_prediction(root, artifact.run.run_id, artifact.receipt_id, artifact.ocr_snapshot_id)


def load_prediction_snapshot(dataset_root, run_id, receipt_id, snapshot_id):
    root = _open(dataset_root)
    _predictions(root, run_id)  # Also validate invariants of the containing run.
    return _load_prediction(root, run_id, receipt_id, snapshot_id)


def list_prediction_snapshots(dataset_root, run_id):
    return _predictions(_open(dataset_root), run_id)


# RH-4 storage/validation reads bindings only; never imports or invokes evaluator.
def _evaluation_binding(root, selection, artifact):
    from .evaluation_contracts import ComparisonResult
    comparison = isinstance(artifact, ComparisonResult)
    results = (artifact.before, artifact.after) if comparison else (artifact,)
    for side, result in enumerate(results):
        if len(result.cases) != len(selection.cases):
            raise IntegrityError('Evaluation selection/result length mismatch')
        for selected, case in zip(selection.cases, result.cases):
            snapshot = (getattr(selected, ('before_snapshot_id', 'after_snapshot_id')[side])
                        if comparison and artifact.mode == 'ocr_ab' else selected.snapshot_id)
            if (case.receipt_id, case.snapshot_id, case.gold_revision) != (selected.receipt_id, snapshot, selected.gold_revision):
                raise IntegrityError('Evaluation selection/result binding mismatch')
            prediction = load_prediction_snapshot(root, case.run_id, case.receipt_id, case.snapshot_id)
            gold = load_gold_revision(root, case.receipt_id, case.gold_revision)
            if _hash(_bytes(gold)[1]) != case.gold_sha256:
                raise IntegrityError('Evaluation GOLD hash mismatch')
            if _hash(_bytes(prediction)[1]) != case.prediction_sha256:
                raise IntegrityError('Evaluation prediction hash mismatch')
            for field in ('merchant', 'date', 'total', 'category'):
                evaluation = getattr(case, field)
                expected = getattr(gold, field)
                if (evaluation.gold_state != expected.state or evaluation.expected != expected.value
                        or evaluation.predicted != getattr(prediction.prediction, field)):
                    raise IntegrityError('Evaluation field artifact binding mismatch')


def store_evaluation(dataset_root, selection, result):
    """Write-once selection + result/comparison pair; exact retry is idempotent."""
    from .evaluation_contracts import (EvaluationResult, ComparisonResult,
                                      EvaluationSelection, OCRComparisonSelection)
    root = _open(dataset_root)
    comparison = isinstance(result, ComparisonResult)
    model = ComparisonResult if comparison else EvaluationResult
    artifact = model.model_validate_json(result.model_dump_json())
    selection_model = OCRComparisonSelection if comparison and artifact.mode == 'ocr_ab' else EvaluationSelection
    selected = selection_model.model_validate_json(selection.model_dump_json())
    identity = artifact.comparison_id if comparison else artifact.evaluation_id
    validate_run_id(identity)
    folder = _safe(root / 'evaluations' / identity)
    filename = 'comparison.json' if comparison else 'result.json'
    if folder.exists() and (not folder.is_dir() or any(p.name not in {'selection.json', filename} for p in folder.iterdir())):
        raise IntegrityError('Invalid evaluation directory structure')
    _evaluation_binding(root, selected, artifact)
    files = [(folder / 'selection.json', _bytes(selected)[1]), (folder / filename, _bytes(artifact)[1])]
    # Preflight both files before publication; same single-writer assumptions as RH-2.
    for path, data in files:
        if path.exists() and _read(path) != data:
            raise IntegrityError(f'Write-once conflict: {path}')
    for path, data in files:
        _write_once(path, data)
    return load_evaluation(root, identity)


def load_evaluation(dataset_root, evaluation_id):
    """Verify exact canonical reports and their pinned artifacts, without rescoring."""
    from .evaluation_contracts import (EvaluationResult, ComparisonResult,
                                      EvaluationSelection, OCRComparisonSelection)
    root = _open(dataset_root)
    validate_run_id(evaluation_id)
    folder = _safe(root / 'evaluations' / evaluation_id)
    if not folder.is_dir(): raise IntegrityError('Missing evaluation directory')
    names = {p.name for p in folder.iterdir()}
    if names == {'selection.json', 'result.json'}:
        result = _json(folder / 'result.json', EvaluationResult)
        selection_model = EvaluationSelection
        identity = result.evaluation_id
    elif names == {'selection.json', 'comparison.json'}:
        result = _json(folder / 'comparison.json', ComparisonResult)
        selection_model = OCRComparisonSelection if result.mode == 'ocr_ab' else EvaluationSelection
        identity = result.comparison_id
    else:
        raise IntegrityError('Invalid evaluation directory structure')
    if identity != evaluation_id: raise IntegrityError('Evaluation path/payload ID mismatch')
    selection = _json(folder / 'selection.json', selection_model)
    _evaluation_binding(root, selection, result)
    return result


def load_source_image_bytes(dataset_root, receipt_id):
    """Return exact stored bytes after RH-2 source integrity validation."""
    root = _open(dataset_root)
    source = _source(root, receipt_id)
    data = _read(_receipt(root, receipt_id) / 'source' / source.stored_filename)
    if len(data) != source.byte_size or _hash(data) != source.source_image_sha256:
        raise IntegrityError('Source image size/hash mismatch')
    return data


def load_processed_image_bytes(dataset_root, receipt_id, engine, snapshot_id):
    """Return exact OCR input bytes through the existing integrity layer."""
    root = _open(dataset_root)
    snapshot = _load_ocr(root, receipt_id, engine, snapshot_id)
    data = _read(_receipt(root, receipt_id) / 'processed' / (snapshot.processed_image_sha256 + '.bin'))
    if _hash(data) != snapshot.processed_image_sha256:
        raise IntegrityError('Processed artifact hash mismatch')
    return data
