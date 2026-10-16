"""Backend auth dependency only. No route or new public/tool contract."""
from typing import Annotated
from fastapi import Depends
from api_auth import get_current_user_id
from assistant_foundation.evidence_reader import EvidenceReader


def get_evidence_reader(user_id: Annotated[int, Depends(get_current_user_id)]):
    import db
    from runtime_paths import receipt_storage_root
    return EvidenceReader._from_authenticated_user(
        user_id, db.DB_PATH,
        storage_root=receipt_storage_root(),
    )


def get_expense_calculations(reader: Annotated[EvidenceReader, Depends(get_evidence_reader)]):
    from assistant_foundation.expense_calculations import ExpenseCalculations
    return ExpenseCalculations(reader)
