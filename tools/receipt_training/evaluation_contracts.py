"""RH-4 report contracts, downstream of predictions and human GOLD only."""
from enum import Enum
from typing import Annotated, Literal
from pydantic import Field, StrictInt, StrictStr, model_validator
from .contracts import Contract, PositiveInt, SHA256

SafeID = Annotated[StrictStr, Field(pattern=r'^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$')]
ReceiptID = Annotated[StrictStr, Field(pattern=r'^r_[0-9]{6}$')]
SnapshotID = Annotated[StrictStr, Field(pattern=r'^ocr_[0-9a-f]{64}$')]
Count = Annotated[StrictInt, Field(ge=0)]
FIELDS = ('merchant', 'date', 'total', 'category')


class Identified(Contract):
    @model_validator(mode='after')
    def safe_ids(self):
        for name in ('evaluation_id', 'comparison_id', 'run_id', 'before_run_id', 'after_run_id'):
            value = getattr(self, name, None)
            if value is not None and '..' in value:
                raise ValueError('Unsafe ID')
        if getattr(self, 'receipt_id', None) == 'r_000000':
            raise ValueError('Invalid receipt ID')
        return self


class EvaluationCase(Identified):
    receipt_id: ReceiptID
    snapshot_id: SnapshotID
    gold_revision: PositiveInt


class OCRComparisonCase(Identified):
    receipt_id: ReceiptID
    before_snapshot_id: SnapshotID
    after_snapshot_id: SnapshotID
    gold_revision: PositiveInt


class EvaluationSelection(Contract):
    schema_version: Literal[1] = 1
    cases: Annotated[list[EvaluationCase], Field(min_length=1)]

    @model_validator(mode='after')
    def unique_receipts(self):
        if len({c.receipt_id for c in self.cases}) != len(self.cases):
            raise ValueError('Select each receipt exactly once')
        return self


class OCRComparisonSelection(EvaluationSelection):
    cases: Annotated[list[OCRComparisonCase], Field(min_length=1)]


class Outcome(str, Enum):
    CORRECT = 'CORRECT'
    WRONG = 'WRONG'
    UNKNOWN = 'UNKNOWN'
    UNSCORED = 'UNSCORED'


class FieldEvaluation(Contract):
    gold_state: Literal['unreviewed', 'value', 'unknown']
    expected: StrictStr | None
    predicted: StrictStr | float | None
    outcome: Outcome

    @model_validator(mode='after')
    def state_shape(self):
        if (self.gold_state == 'value') != (self.expected is not None):
            raise ValueError('Expected value/GOLD state mismatch')
        if (self.gold_state == 'unreviewed') != (self.outcome == Outcome.UNSCORED):
            raise ValueError('Unreviewed/UNSCORED mismatch')
        if self.gold_state == 'unknown' and self.outcome == Outcome.UNKNOWN:
            raise ValueError('Reviewed unknown must score CORRECT or WRONG')
        return self


class FieldMetrics(Contract):
    reviewed: Count
    correct: Count
    wrong: Count
    unknown: Count
    unscored: Count
    correct_rate: float | None

    @model_validator(mode='after')
    def counts(self):
        if self.reviewed != self.correct + self.wrong + self.unknown:
            raise ValueError('Invalid reviewed count')
        rate = self.correct / self.reviewed if self.reviewed else None
        if self.correct_rate != rate:
            raise ValueError('Invalid correct_rate')
        return self


class ReceiptEvaluation(EvaluationCase):
    run_id: SafeID
    gold_sha256: SHA256
    prediction_sha256: SHA256
    merchant: FieldEvaluation
    date: FieldEvaluation
    total: FieldEvaluation
    category: FieldEvaluation


class EvaluationResult(Identified):
    schema_version: Literal[1] = 1
    evaluation_id: SafeID
    run_id: SafeID
    cases: Annotated[list[ReceiptEvaluation], Field(min_length=1)]
    metrics: dict[Literal['merchant', 'date', 'total', 'category'], FieldMetrics]

    @model_validator(mode='after')
    def structure(self):
        if set(self.metrics) != set(FIELDS):
            raise ValueError('All field metrics required')
        if any(c.run_id != self.run_id for c in self.cases):
            raise ValueError('Case run binding mismatch')
        EvaluationSelection(cases=[EvaluationCase(**c.model_dump(include={'receipt_id','snapshot_id','gold_revision'})) for c in self.cases])
        for field in FIELDS:
            m = self.metrics[field]
            counts = {o: sum(getattr(c, field).outcome == o for c in self.cases) for o in Outcome}
            if (m.correct, m.wrong, m.unknown, m.unscored) != tuple(counts[o] for o in Outcome):
                raise ValueError('Case/metric count mismatch')
        return self


class FieldTransition(Contract):
    receipt_id: ReceiptID
    before_snapshot_id: SnapshotID
    after_snapshot_id: SnapshotID
    before: Outcome
    after: Outcome


class TransitionMetrics(Contract):
    improved: Count
    regressed: Count
    safer_abstention: Count
    unsafe_regression: Count
    changed: Count
    transitions: dict[StrictStr, Count]
    improved_receipts: list[ReceiptID]
    regressed_receipts: list[ReceiptID]
    safer_abstention_receipts: list[ReceiptID]
    unsafe_regression_receipts: list[ReceiptID]
    changed_receipts: list[ReceiptID]

    @model_validator(mode='after')
    def bucket_counts(self):
        for name in ('improved', 'regressed', 'safer_abstention', 'unsafe_regression', 'changed'):
            if getattr(self, name) != len(getattr(self, name + '_receipts')):
                raise ValueError('Bucket count/receipt IDs mismatch')
        return self


class ComparisonResult(Identified):
    schema_version: Literal[1] = 1
    comparison_id: SafeID
    before_run_id: SafeID
    after_run_id: SafeID
    mode: Literal['parser_ab', 'ocr_ab']
    status: Literal['COMPARABLE', 'NOT_COMPARABLE']
    reasons: list[StrictStr]
    before: EvaluationResult
    after: EvaluationResult
    fields: dict[Literal['merchant', 'date', 'total', 'category'], list[FieldTransition]]
    metrics: dict[Literal['merchant', 'date', 'total', 'category'], TransitionMetrics]

    @model_validator(mode='after')
    def structure(self):
        if self.before.run_id != self.before_run_id or self.after.run_id != self.after_run_id:
            raise ValueError('Comparison run binding mismatch')
        if self.before.evaluation_id != self.comparison_id or self.after.evaluation_id != self.comparison_id:
            raise ValueError('Comparison ID binding mismatch')
        if self.status == 'NOT_COMPARABLE':
            if not self.reasons or self.fields or self.metrics:
                raise ValueError('Incompatible comparisons cannot have transition metrics')
        elif self.reasons or set(self.fields) != set(FIELDS) or set(self.metrics) != set(FIELDS):
            raise ValueError('Invalid comparable report')
        if len(self.before.cases) != len(self.after.cases):
            raise ValueError('Comparison case length mismatch')
        for b, a in zip(self.before.cases, self.after.cases):
            if (b.receipt_id, b.gold_revision, b.gold_sha256) != (a.receipt_id, a.gold_revision, a.gold_sha256):
                raise ValueError('Comparison GOLD binding mismatch')
            if self.mode == 'parser_ab' and b.snapshot_id != a.snapshot_id:
                raise ValueError('parser_ab snapshot mismatch')
        if self.status == 'COMPARABLE':
            C, W, U = Outcome.CORRECT, Outcome.WRONG, Outcome.UNKNOWN
            pairs = [(b,a) for b in (C,W,U) for a in (C,W,U)]
            for f in FIELDS:
                expected = [FieldTransition(receipt_id=b.receipt_id, before_snapshot_id=b.snapshot_id,
                    after_snapshot_id=a.snapshot_id, before=getattr(b,f).outcome, after=getattr(a,f).outcome)
                    for b,a in zip(self.before.cases,self.after.cases)
                    if Outcome.UNSCORED not in (getattr(b,f).outcome,getattr(a,f).outcome)]
                if self.fields[f] != expected:
                    raise ValueError('Transition/case binding mismatch')
                metric = self.metrics[f]
                counts = {b.value+'->'+a.value: sum(t.before==b and t.after==a for t in expected) for b,a in pairs}
                if metric.transitions != counts:
                    raise ValueError('Transition counts mismatch')
                buckets = {'improved_receipts': {(W,C),(U,C)}, 'regressed_receipts': {(C,W),(C,U)},
                    'safer_abstention_receipts': {(W,U)}, 'unsafe_regression_receipts': {(U,W)}}
                for name, bucket_pairs in buckets.items():
                    if getattr(metric,name) != [t.receipt_id for t in expected if (t.before,t.after) in bucket_pairs]:
                        raise ValueError('Transition bucket IDs mismatch')
                if metric.changed_receipts != [t.receipt_id for t in expected if t.before!=t.after]:
                    raise ValueError('Changed receipt IDs mismatch')
        return self
