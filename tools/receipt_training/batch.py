"""Sequential RH-3 orchestration. Never reads GOLD or invokes OCR/evaluation."""
from .batch_contracts import BatchParseCase, BatchParseSelection
from . import store


def validate_selection(dataset_root, selection):
    selection = BatchParseSelection.model_validate_json(selection.model_dump_json()) if isinstance(
        selection, BatchParseSelection) else BatchParseSelection.model_validate(selection)
    for case in selection.cases:
        store.load_ocr_snapshot(dataset_root, case.receipt_id, case.engine, case.snapshot_id)
    return selection


def make_parse_selection(dataset_root, engine):
    if engine not in store.ENGINES:
        raise ValueError('Unsupported engine')
    root = store._open(dataset_root)
    cases, missing = [], []
    for source in store._sources(root):  # Deliberately avoids list_receipts/GOLD.
        snapshots = [s for s in store.list_ocr_snapshots(root, source.receipt_id) if s.ocr.engine == engine]
        if len(snapshots) > 1:
            raise ValueError(f'{source.receipt_id}: multiple {engine} snapshots; make explicit selection manually')
        if not snapshots:
            missing.append(source.receipt_id)
        else:
            cases.append(BatchParseCase(receipt_id=source.receipt_id, engine=engine,
                                        snapshot_id=snapshots[0].snapshot_id))
    if not cases:
        raise ValueError(f'Empty selection for {engine}; missing receipts: {missing}')
    return BatchParseSelection(cases=tuple(cases)), missing


def run_status(dataset_root, run_id):
    selection = store.load_parse_selection(dataset_root, run_id)
    predictions = store.list_prediction_snapshots(dataset_root, run_id)
    return dict(run_id=run_id, selected=len(selection.cases), predictions=len(predictions),
                missing=len(selection.cases) - len(predictions))


def run_batch(dataset_root, selection, *, run_id, requested_context=None, fallback_date=None):
    from . import runner
    from .source_identity import collect_source_identity, collect_preprocessing_identity
    selection = validate_selection(dataset_root, selection)
    run_id = store.validate_run_id(run_id)
    requested = runner.validate_requested_context(requested_context)
    # Reuse the RH-3 input contract before any writes/calls.
    from .contracts import ParserInputs, ContextSnapshot
    inputs = ParserInputs(requested_context=requested, detected_context=ContextSnapshot(),
                          effective_context=ContextSnapshot(), fallback_date=fallback_date,
                          resolver_mode='disabled')
    expected = dict(source=collect_source_identity().model_dump(mode='json'),
                    preprocessing=collect_preprocessing_identity().model_dump(mode='json'),
                    runtime=runner.collect_runtime_identity().model_dump(mode='json'),
                    requested_context=inputs.model_dump(mode='json')['requested_context'],
                    fallback_date=inputs.fallback_date, resolver_mode='disabled')
    root = store._open(dataset_root)
    folder = store._safe(root / 'runs' / run_id)
    existing = store.list_prediction_snapshots(root, run_id) if folder.exists() else []
    if any(store._run_invariants(p) != expected for p in existing):
        raise store.IntegrityError('Run invariant conflict')
    store.store_parse_selection(root, run_id, selection)
    stored = {(p.receipt_id, p.ocr_snapshot_id) for p in existing}
    result = dict(run_id=run_id, selected=len(selection.cases), parsed_new=0, existing=0, failed=0, cases=[])
    for case in selection.cases:
        row = case.model_dump(mode='json')
        if (case.receipt_id, case.snapshot_id) in stored:
            row['status'] = 'existing'
            result['existing'] += 1
        else:
            try:
                runner.run_receipt_parser(root, case.receipt_id, engine=case.engine,
                    snapshot_id=case.snapshot_id, requested_context=requested_context,
                    fallback_date=fallback_date, run_id=run_id)
            except Exception as exc:
                row.update(status='failed', error=str(exc))
                result['failed'] = 1
                result['cases'].append(row)
                return result
            row['status'] = 'parsed'
            result['parsed_new'] += 1
        result['cases'].append(row)
    return result
