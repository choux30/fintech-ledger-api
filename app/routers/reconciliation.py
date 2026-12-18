from fastapi import APIRouter

from app.deps import DB, Reader
from app.schemas import Trial
from app.services.ledger import reconcile

router = APIRouter(tags=["Reconciliation"])


@router.get("/reconciliation", response_model=Trial)
def trial_balance(db: DB, user: Reader):
    """Compare the cache with all postings. Opposite entries offset the originals."""
    return reconcile(db)
