"""Owner-scoped expense editing using the existing snapshot persistence logic."""
from dataclasses import dataclass

import pandas as pd
import db
from account_currency import ExpenseCurrencySource

UNSET = object()


class ExpenseNotFoundError(Exception):
    pass


class ExpenseValidationError(ValueError):
    pass


class ExpenseUpdateConflictError(Exception):
    pass


@dataclass(frozen=True)
class ExpenseResult:
    id: int
    merchant: str
    category: str
    total: float
    date: str
    filename: str
    currency: str | None = None
    currency_source: ExpenseCurrencySource | None = None


def update_api_expense(user_id, expense_id, *, merchant=UNSET, category=UNSET,
                       total=UNSET, date=UNSET) -> ExpenseResult:
    row = db.get_user_expense(user_id, expense_id)
    if row is None:
        raise ExpenseNotFoundError()
    changes = {key: value for key, value in (
        ('Организация', merchant), ('Категория', category), ('Сумма (€)', total), ('Дата', date)
    ) if value is not UNSET}
    if not changes:
        raise ExpenseValidationError('No editable fields supplied')
    original = {'id': row['id'], 'Дата': row['date'], 'Организация': row['company'],
                'Категория': row['category'], 'Сумма (€)': row['amount'], 'Файл': row['filename']}
    updated = dict(original, **changes)
    try:
        # Keep validation and normalization identical to the existing editor.
        db.expense_values(updated)
        db.sync_user_expenses(user_id, pd.DataFrame([updated]), pd.DataFrame([original]))
    except db.ExpenseConflictError as exc:
        raise ExpenseUpdateConflictError() from exc
    except ValueError as exc:
        raise ExpenseValidationError('Invalid expense fields') from exc
    current = db.get_user_expense(user_id, expense_id)
    if current is None:
        raise ExpenseNotFoundError()
    return ExpenseResult(current['id'], current['company'], current['category'],
                         current['amount'], current['date'], current['filename'], current['currency'], current['currency_source'])


@dataclass(frozen=True)
class ExpenseDeletionResult:
    expense_deleted: bool
    file_deleted: bool | None  # None: no receipt file applies (manual expense).


class ExpenseFileCleanupError(Exception):
    """DB deletion succeeded; file cleanup needs separate recovery."""
    def __init__(self):
        self.result = ExpenseDeletionResult(expense_deleted=True, file_deleted=False)
        super().__init__('Expense deleted, but receipt file cleanup failed')


def _expense_file_path(storage_root, filename):
    from pathlib import Path

    root = Path(storage_root).resolve()
    relative = Path(filename)
    candidate = (root / relative).resolve()
    try:
        candidate.relative_to(root)
    except ValueError:
        raise ExpenseValidationError('Invalid receipt file path') from None
    if relative.is_absolute() or candidate == root:
        raise ExpenseValidationError('Invalid receipt file path')
    return candidate


def delete_api_expense(user_id, expense_id, storage_root) -> ExpenseDeletionResult:
    row = db.get_user_expense(user_id, expense_id)
    if row is None:
        raise ExpenseNotFoundError()
    filename = row['filename']
    has_file = bool(filename) and not filename.startswith('manual ')
    if has_file:
        _expense_file_path(storage_root, filename)
    original = pd.DataFrame([{
        'id': row['id'], 'Дата': row['date'], 'Организация': row['company'],
        'Категория': row['category'], 'Сумма (€)': row['amount'], 'Файл': filename,
    }])
    try:
        db.sync_user_expenses(row['user_id'], original.iloc[:0].copy(), original)
    except db.ExpenseConflictError as exc:
        raise ExpenseUpdateConflictError() from exc
    if not has_file:
        return ExpenseDeletionResult(True, None)
    try:
        if filename in set(db.get_user_expenses(row['user_id'])['Файл']):
            return ExpenseDeletionResult(True, False)
        # Recheck containment after DB deletion before touching the filesystem.
        path = _expense_file_path(storage_root, filename)
        try:
            path.unlink()
        except FileNotFoundError:
            return ExpenseDeletionResult(True, False)
        return ExpenseDeletionResult(True, True)
    except Exception as exc:
        raise ExpenseFileCleanupError() from exc


class ExpenseDuplicateError(Exception):
    pass


def create_api_expense(user_id, *, merchant, category, total, date,
                       confirm_duplicate=False) -> ExpenseResult:
    from categories import CANONICAL_CATEGORIES

    try:
        receipt_date, company, canonical, amount, filename = db.expense_values({
            'Дата': date, 'Организация': merchant, 'Категория': category, 'Сумма (€)': total,
        })
        raw_amount = float(total)
        if raw_amount < 0.01 or canonical not in CANONICAL_CATEGORIES:
            raise ValueError()
    except (ValueError, TypeError):
        raise ExpenseValidationError('Invalid manual expense fields') from None
    # Match the manual form: duplicate checking precedes storage rounding.
    if db.is_expense_duplicate(user_id, receipt_date, company, raw_amount) and not confirm_duplicate:
        raise ExpenseDuplicateError()
    expense_id = db.add_expense(user_id, receipt_date, company, canonical, amount, filename)
    row = db.get_user_expense(user_id, expense_id)
    return ExpenseResult(row['id'], row['company'], row['category'], row['amount'], row['date'], row['filename'], row['currency'], row['currency_source'])


class ReceiptImageNotFoundError(Exception):
    pass


@dataclass(frozen=True)
class ExpenseReceiptImage:
    content: bytes
    media_type: str


def get_api_expense_receipt(user_id, expense_id, storage_root) -> ExpenseReceiptImage:
    from pathlib import Path

    row = db.get_user_expense(user_id, expense_id)
    if row is None:
        raise ReceiptImageNotFoundError()
    filename = row['filename']
    if not filename or filename.startswith('manual '):
        raise ReceiptImageNotFoundError()
    media_type = {'.jpg': 'image/jpeg', '.jpeg': 'image/jpeg',
                  '.png': 'image/png', '.webp': 'image/webp'}.get(Path(filename).suffix.lower())
    if media_type is None:
        raise ReceiptImageNotFoundError()
    try:
        path = _expense_file_path(storage_root, filename)
        if not path.is_file():
            raise ReceiptImageNotFoundError()
        content = path.read_bytes()
    except (ExpenseValidationError, FileNotFoundError, NotADirectoryError):
        raise ReceiptImageNotFoundError() from None
    return ExpenseReceiptImage(content, media_type)
