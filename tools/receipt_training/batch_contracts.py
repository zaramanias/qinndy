"""Explicit ordered frozen OCR selection; no evaluation inputs."""
from typing import Literal
from pydantic import Field, StrictStr, field_validator, model_validator
from .contracts import Contract


class BatchParseCase(Contract):
    receipt_id: StrictStr = Field(pattern=r'^r_[0-9]{6}$')
    engine: Literal['apple-vision', 'ml-kit']
    snapshot_id: StrictStr = Field(pattern=r'^ocr_[0-9a-f]{64}$')

    @field_validator('receipt_id')
    @classmethod
    def nonzero(cls, value):
        if value == 'r_000000':
            raise ValueError('Invalid receipt ID')
        return value


class BatchParseSelection(Contract):
    schema_version: Literal[1] = 1
    cases: tuple[BatchParseCase, ...] = Field(min_length=1)

    @model_validator(mode='after')
    def unique_cases(self):
        keys = [(case.receipt_id, case.snapshot_id) for case in self.cases]
        if len(keys) != len(set(keys)):
            raise ValueError('Duplicate receipt/snapshot case')
        return self
