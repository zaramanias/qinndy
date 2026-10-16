"""JSON response boundary for receipt analysis; no service imports at runtime."""
from __future__ import annotations

from typing import TYPE_CHECKING, Literal

from pydantic import StrictBool, StrictStr, BaseModel, ConfigDict, field_validator

from account_currency import ExpenseCurrencySource

if TYPE_CHECKING:
    from receipt_service import ReceiptAnalysis


class ReceiptContextResponse(BaseModel):
    language: str | None
    country: str | None


class ReceiptResultResponse(BaseModel):
    merchant: str
    category: str
    total: float
    date: str | None


class ReceiptAnalysisResponse(BaseModel):
    receipt: ReceiptResultResponse
    context: ReceiptContextResponse
    merchant_lookup_status: str | None
    merchant_sources: list[str]


def to_receipt_analysis_response(analysis: ReceiptAnalysis) -> ReceiptAnalysisResponse:
    """Copy domain values into the API contract without changing the analysis."""
    return ReceiptAnalysisResponse(
        receipt=ReceiptResultResponse(
            merchant=analysis.receipt.merchant,
            category=analysis.receipt.category,
            total=analysis.receipt.total,
            date=analysis.receipt.date,
        ),
        context=ReceiptContextResponse(
            language=analysis.context.language,
            country=analysis.context.country,
        ),
        merchant_lookup_status=analysis.merchant_lookup_status,
        merchant_sources=list(analysis.merchant_sources),
    )


class LoginRequest(BaseModel):
    email: str
    password: str


class LoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int


class CurrentUserResponse(BaseModel):
    id: int
    email: str
    name: str | None
    primary_currency: str | None
    currency_selection_required: bool
    # A different selection is allowed only without expenses. Initial selection
    # and same-value PUT retries remain allowed even when this is false.
    currency_change_allowed: bool


class SetAccountCurrencyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    currency: StrictStr

    @field_validator('currency')
    @classmethod
    def supported_currency(cls, value):
        from account_currency import validate_currency
        return validate_currency(value)


class ExpenseResponse(BaseModel):
    id: int
    date: str
    merchant: str
    category: str
    total: float
    filename: str
    currency: str | None = None
    currency_source: ExpenseCurrencySource | None = None


def to_expense_responses(frame) -> list[ExpenseResponse]:
    """Adapt the existing user-scoped expense frame without modifying it."""
    return [ExpenseResponse(
        id=row["id"], date=row["Дата"], merchant=row["Организация"],
        category=row["Категория"], total=row["Сумма (€)"], filename=row["Файл"],
        currency=row.get('currency'), currency_source=row.get('currency_source'),
    ) for row in frame.to_dict(orient="records")]


class PreparedReceiptResponse(BaseModel):
    pending_receipt_id: str
    analysis: ReceiptAnalysisResponse
    duplicate_status: Literal["exact_duplicate"] | None = None
    duplicate_reason: str | None = None


class ConfirmReceiptRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    confirm_duplicate: StrictBool = False
    merchant: str
    category: str
    total: float
    date: str | None


class ConfirmedReceiptResult(BaseModel):
    merchant: str
    category: str
    total: float
    date: str | None


class ConfirmReceiptResponse(BaseModel):
    status: str
    duplicate_purchase: bool
    receipt: ConfirmedReceiptResult
    duplicate_reason: str | None = None


class UpdateExpenseRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    merchant: str | None = None
    category: str | None = None
    total: float | None = None
    date: str | None = None


class DeleteExpenseResponse(BaseModel):
    status: str
    expense_deleted: bool
    file_deleted: bool | None


class CreateExpenseRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    merchant: str
    category: str
    total: float
    date: str
    confirm_duplicate: bool = False


class CategoryLabels(BaseModel):
    ru: str
    en: str
    es: str


class CategoryMetadata(BaseModel):
    id: str
    labels: CategoryLabels


class RegistrationStartRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str


class RegistrationStartResponse(BaseModel):
    challenge_id: str
    expires_in: int
    resend_after: int


class RegistrationVerifyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    challenge_id: str
    code: str
    name: str
    password: str


class RegistrationVerifyResponse(BaseModel):
    status: str


class PasswordResetStartRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str


class PasswordResetStartResponse(BaseModel):
    challenge_id: str
    expires_in: int


class PasswordResetVerifyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    challenge_id: str
    code: str
    new_password: str


class PasswordResetVerifyResponse(BaseModel):
    status: str
