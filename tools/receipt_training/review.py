"""Local human receipt review over exact stored artifacts; no execution pipeline."""
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

from . import store, splits
from categories import CANONICAL_CATEGORIES
from .contracts import ReceiptGold, PredictionSnapshot, FrozenOCRSnapshot
from .batch_contracts import BatchParseCase
from .evaluation_contracts import FIELDS, EvaluationSelection
from .semantics import prediction_abstained


@dataclass(frozen=True)
class ReviewCase:
    address: BatchParseCase
    prediction: PredictionSnapshot | None
    source: store.ReceiptSource
    snapshot: FrozenOCRSnapshot
    gold: ReceiptGold | None
    split: str = "development"

    @property
    def state(self):
        return review_state(self.gold)


def review_state(gold):
    if gold is None:
        return 'unreviewed'
    return 'reviewed' if all(getattr(gold, f).state != 'unreviewed' for f in FIELDS) else 'incomplete'


def load_review_run(dataset_root, run_id, split_id=None):
    """Preflight the entire selection before exposing any write action."""
    selection = store.load_parse_selection(dataset_root, run_id)
    predictions = store.list_prediction_snapshots(dataset_root, run_id)
    by_address = {(p.receipt_id, p.ocr_snapshot_id): p for p in predictions}
    missing = [c for c in selection.cases if (c.receipt_id, c.snapshot_id) not in by_address]
    if missing:
        raise ValueError(f'Run incomplete: {len(missing)} predictions missing')
    result = []
    if split_id is not None:
        splits.load_split_policy(dataset_root, split_id)
    for c in selection.cases:
        group = splits.classify_receipt_split(dataset_root, c.receipt_id, split_id) if split_id else 'development'
        result.append(ReviewCase(c, by_address[c.receipt_id, c.snapshot_id] if group == 'development' else None,
            store.load_receipt_source(dataset_root, c.receipt_id),
            store.load_ocr_snapshot(dataset_root, c.receipt_id, c.engine, c.snapshot_id),
            store.load_latest_gold(dataset_root, c.receipt_id), group))
    return result


def progress(cases):
    return dict(selected=len(cases), reviewed=sum(c.state == 'reviewed' for c in cases),
                incomplete=sum(c.state == 'incomplete' for c in cases),
                unreviewed=sum(c.state == 'unreviewed' for c in cases))


def queue(cases, filter_name='Unreviewed', split_filter='All'):
    if split_filter not in ('Development', 'Holdout', 'All'):
        raise ValueError('Invalid split filter')
    if filter_name not in ('Unreviewed', 'Reviewed', 'All'):
        raise ValueError('Invalid review filter')
    return [c for c in cases if (split_filter == 'All' or c.split == split_filter.lower()) and
            (filter_name == 'All' or (c.state == 'reviewed') == (filter_name == 'Reviewed'))]


def next_address(cases, current=None):
    """Next in supplied stable queue, without writes; None means end."""
    if current is None:
        return cases[0].address if cases else None
    for index, case in enumerate(cases):
        if case.address == current:
            return cases[index + 1].address if index + 1 < len(cases) else None
    return cases[0].address if cases else None


def prediction_fields(prediction):
    fields = {}
    for field in FIELDS:
        value = getattr(prediction, field)
        if prediction_abstained(field, value):
            fields[field] = dict(state='unknown', value=None)
        else:
            fields[field] = dict(state='value', value=format(Decimal(str(value)), 'f') if field == 'total' else value)
    return fields


def initial_fields(case):
    fields = ({f: dict(state="value", value=None) for f in FIELDS} if case.split == "holdout"
              else prediction_fields(case.prediction.prediction))
    if case.gold is not None:
        for f in FIELDS:
            gold = getattr(case.gold, f)
            if gold.state != 'unreviewed':
                fields[f] = gold.model_dump()
    return fields


def category_options():
    return CANONICAL_CATEGORIES


def category_warning(fields):
    category = fields['category']
    if category['state'] == 'value' and category['value'] is not None and category['value'] not in category_options():
        return f"Category {category['value']!r} is outside current production taxonomy. Select a category or UNKNOWN."
    return None


def can_accept_prediction(case):
    return case.split == 'development' and case.prediction is not None and not category_warning(prediction_fields(case.prediction.prediction))


def semantic_fields(gold):
    result = {}
    for field in FIELDS:
        value = getattr(gold, field)
        result[field] = (value.state, Decimal(value.value) if field == 'total' and value.state == 'value' else value.value)
    return result


def save_review(dataset_root, run_id, address, fields, reviewer=None):
    cases = load_review_run(dataset_root, run_id)
    case = next((c for c in cases if c.address == address), None)
    if case is None:
        raise ValueError('Case is outside run selection')
    category = fields.get("category", {})
    if category.get("state") == "value" and category.get("value") not in category_options():
        raise ValueError("Select a canonical production category or UNKNOWN")
    now = datetime.now(timezone.utc)
    gold = ReceiptGold(receipt_id=case.address.receipt_id,
        gold_revision=case.gold.gold_revision + 1 if case.gold else 1,
        source_image_sha256=case.source.source_image_sha256,
        created_at=now, reviewed_at=now, reviewer=reviewer, **fields)
    if review_state(gold) != 'reviewed':
        raise ValueError('All four receipt fields must be VALUE or UNKNOWN')
    if case.gold and semantic_fields(gold) == semantic_fields(case.gold):
        return case.gold, False
    return store.store_gold_revision(dataset_root, gold), True


def make_eval_selection(dataset_root, run_id, output, split_id=None, split=None):
    if split not in (None, 'development', 'holdout') or (split is not None and split_id is None):
        raise ValueError('A valid split requires --split-id')
    cases = load_review_run(dataset_root, run_id, split_id)
    if split is not None:
        cases = [c for c in cases if c.split == split]
    pending = [c.address.receipt_id + ' (' + c.state + ')' for c in cases if c.state != 'reviewed']
    if pending:
        raise ValueError('Missing/incomplete GOLD: ' + ', '.join(pending))
    selection = EvaluationSelection(cases=[dict(receipt_id=c.address.receipt_id,
        snapshot_id=c.address.snapshot_id, gold_revision=c.gold.gold_revision) for c in cases])
    path = Path(output).expanduser().absolute()
    store._write_once(path.parent.resolve() / path.name, store._bytes(selection)[1])
    return selection
