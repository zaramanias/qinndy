"""Offline scoring of stored artifacts. Never executes parser, grouping or OCR."""
from .semantics import prediction_abstained
from decimal import Decimal
from uuid import uuid4
from . import store
from .evaluation_contracts import (
    FIELDS, EvaluationSelection, OCRComparisonSelection, EvaluationResult,
    ReceiptEvaluation, FieldEvaluation, FieldMetrics, Outcome, ComparisonResult,
    FieldTransition, TransitionMetrics,
)
from .hashing import content_sha256


def evaluate_field(field, gold, predicted):
    if field not in FIELDS:
        raise ValueError('Unknown receipt field')
    abstained = prediction_abstained(field, predicted)
    if gold.state == 'unreviewed':
        outcome = Outcome.UNSCORED
    elif gold.state == 'unknown':
        outcome = Outcome.CORRECT if abstained else Outcome.WRONG
    elif abstained:
        outcome = Outcome.UNKNOWN
    else:
        equal = (Decimal(str(predicted)) == Decimal(gold.value)) if field == 'total' else predicted == gold.value
        outcome = Outcome.CORRECT if equal else Outcome.WRONG
    return FieldEvaluation(gold_state=gold.state, expected=gold.value, predicted=predicted, outcome=outcome)


def aggregate(cases):
    result = {}
    for field in FIELDS:
        counts = {o: sum(getattr(c, field).outcome == o for c in cases) for o in Outcome}
        reviewed = len(cases) - counts[Outcome.UNSCORED]
        result[field] = FieldMetrics(reviewed=reviewed, correct=counts[Outcome.CORRECT],
            wrong=counts[Outcome.WRONG], unknown=counts[Outcome.UNKNOWN], unscored=counts[Outcome.UNSCORED],
            correct_rate=counts[Outcome.CORRECT] / reviewed if reviewed else None)
    return result


def _selection(value, model):
    # Revalidation also protects shallow-frozen caller models.
    return model.model_validate(value.model_dump(mode='json') if hasattr(value, 'model_dump') else value)


def _evaluate(dataset_root, run_id, selection, evaluation_id):
    store.validate_run_id(run_id)
    cases = []
    for case in selection.cases:
        prediction = store.load_prediction_snapshot(dataset_root, run_id, case.receipt_id, case.snapshot_id)
        gold = store.load_gold_revision(dataset_root, case.receipt_id, case.gold_revision)
        cases.append(ReceiptEvaluation(**case.model_dump(), run_id=run_id,
            gold_sha256=content_sha256(gold.model_dump(mode='json')),
            prediction_sha256=content_sha256(prediction.model_dump(mode='json')),
            **{f: evaluate_field(f, getattr(gold, f), getattr(prediction.prediction, f)) for f in FIELDS}))
    return EvaluationResult(evaluation_id=evaluation_id, run_id=run_id, cases=cases, metrics=aggregate(cases))


def evaluate_run(dataset_root, run_id, selection, *, evaluation_id=None):
    """Evaluate and persist one immutable report against explicitly selected revisions."""
    selection = _selection(selection, EvaluationSelection)
    evaluation_id = store.validate_run_id(evaluation_id if evaluation_id is not None else 'eval_' + uuid4().hex)
    result = _evaluate(dataset_root, run_id, selection, evaluation_id)
    return store.store_evaluation(dataset_root, selection, result)


def _compatibility(dataset_root, before, after, mode):
    reasons = []
    for b, a in zip(before.cases, after.cases):
        prefix = b.receipt_id + ': '
        if b.receipt_id != a.receipt_id or b.gold_revision != a.gold_revision or b.gold_sha256 != a.gold_sha256:
            reasons.append(prefix + 'receipt/GOLD mismatch')
        bp = store.load_prediction_snapshot(dataset_root, b.run_id, b.receipt_id, b.snapshot_id)
        ap = store.load_prediction_snapshot(dataset_root, a.run_id, a.receipt_id, a.snapshot_id)
        br, ar = bp.run, ap.run
        if mode == 'parser_ab':
            if b.snapshot_id != a.snapshot_id:
                reasons.append(prefix + 'parser_ab requires the same OCR snapshot')
        else:
            if br.source.bundle_sha256 != ar.source.bundle_sha256:
                reasons.append(prefix + 'parser source bundle changed')
            # Compare processed image identity without preprocessing/recognition execution.
            root = store._open(dataset_root)
            bo = store._prediction_ocr(root, bp)
            ao = store._prediction_ocr(root, ap)
            if bo.processed_image_sha256 != ao.processed_image_sha256:
                reasons.append(prefix + 'processed image changed')
            if br.preprocessing != ar.preprocessing:
                reasons.append(prefix + 'preprocessing changed')
        if br.runtime != ar.runtime:
            reasons.append(prefix + 'runtime changed')
        for field in ('requested_context', 'fallback_date', 'resolver_mode'):
            if getattr(br.inputs, field) != getattr(ar.inputs, field):
                reasons.append(prefix + field + ' changed')
        if mode == 'parser_ab' and br.inputs.effective_context != ar.inputs.effective_context:
            reasons.append(prefix + 'effective context changed')
    return reasons


def transition_metrics(transitions):
    pairs = [(b, a) for b in Outcome for a in Outcome if Outcome.UNSCORED not in (b, a)]
    counts = {b.value + '->' + a.value: sum(t.before == b and t.after == a for t in transitions) for b, a in pairs}
    def ids(pairs):
        return [t.receipt_id for t in transitions if (t.before, t.after) in pairs]
    C, W, U = Outcome.CORRECT, Outcome.WRONG, Outcome.UNKNOWN
    return TransitionMetrics(transitions=counts,
        improved=len(ids({(W,C),(U,C)})), regressed=len(ids({(C,W),(C,U)})),
        safer_abstention=len(ids({(W,U)})), unsafe_regression=len(ids({(U,W)})),
        changed=sum(t.before != t.after for t in transitions),
        improved_receipts=ids({(W,C),(U,C)}),
        regressed_receipts=ids({(C,W),(C,U)}), safer_abstention_receipts=ids({(W,U)}),
        unsafe_regression_receipts=ids({(U,W)}),
        changed_receipts=[t.receipt_id for t in transitions if t.before != t.after])


def compare_runs(dataset_root, before_run_id, after_run_id, selection, mode, *, comparison_id=None):
    """Persist explicit parser or OCR A/B; incompatible runs have no transitions."""
    if mode not in ('parser_ab', 'ocr_ab'):
        raise ValueError('Expected parser_ab or ocr_ab')
    model = EvaluationSelection if mode == 'parser_ab' else OCRComparisonSelection
    selection = _selection(selection, model)
    comparison_id = store.validate_run_id(comparison_id if comparison_id is not None else 'compare_' + uuid4().hex)
    if mode == 'parser_ab':
        before_selection = after_selection = selection
    else:
        def side(which):
            return EvaluationSelection(cases=[dict(receipt_id=c.receipt_id, snapshot_id=getattr(c, which + '_snapshot_id'),
                gold_revision=c.gold_revision) for c in selection.cases])
        before_selection, after_selection = side('before'), side('after')
    before = _evaluate(dataset_root, before_run_id, before_selection, comparison_id)
    after = _evaluate(dataset_root, after_run_id, after_selection, comparison_id)
    reasons = _compatibility(dataset_root, before, after, mode)
    fields, metrics = {}, {}
    if not reasons:
        for f in FIELDS:
            fields[f] = [FieldTransition(receipt_id=b.receipt_id, before_snapshot_id=b.snapshot_id,
                after_snapshot_id=a.snapshot_id, before=getattr(b,f).outcome, after=getattr(a,f).outcome)
                for b,a in zip(before.cases,after.cases) if getattr(b,f).outcome != Outcome.UNSCORED and getattr(a,f).outcome != Outcome.UNSCORED]
            metrics[f] = transition_metrics(fields[f])
    result = ComparisonResult(comparison_id=comparison_id, before_run_id=before_run_id, after_run_id=after_run_id,
        mode=mode, status='NOT_COMPARABLE' if reasons else 'COMPARABLE', reasons=reasons,
        before=before, after=after, fields=fields, metrics=metrics)
    return store.store_evaluation(dataset_root, selection, result)
