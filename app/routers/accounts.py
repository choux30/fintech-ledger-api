from uuid import UUID

from fastapi import APIRouter, Query, Request
from sqlalchemy import select

from app.deps import DB, Key, Reader, Writer
from app.errors import Problem
from app.models import Account, Entry, Posting
from app.schemas import AccountIn, AccountOut, Balance, Detail
from app.services import idempotency, ledger

router = APIRouter(prefix="/accounts", tags=["Accounts"])


@router.post("", response_model=AccountOut, status_code=201)
def create_account(body: AccountIn, request: Request, db: DB, actor: Writer, key: Key):
    return idempotency.execute(
        db,
        request,
        actor,
        key,
        body,
        lambda: ledger.create_account(db, body, actor, request.state.request_id),
    )


@router.get("", response_model=list[AccountOut])
def list_accounts(
    db: DB,
    user: Reader,
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0, le=2**63 - 1),
):
    return db.scalars(select(Account).order_by(Account.code).limit(limit).offset(offset)).all()


@router.get("/{id}", response_model=Detail)
def account_detail(id: UUID, db: DB, user: Reader):
    """Show the account and its 20 most recent postings, including reversals."""
    query = (
        select(Account, Posting, Entry)
        .outerjoin(Posting, Posting.account_id == Account.id)
        .outerjoin(Entry, Posting.entry_id == Entry.id)
        .where(Account.id == id)
        .order_by(Entry.posted_at.desc(), Entry.id.desc(), Posting.position)
        .limit(20)
    )
    rows = db.execute(query).all()
    if not rows:
        raise Problem(404, "account_not_found", "No account has that ID.")
    recent = [
        dict(
            id=p.id,
            entry_id=e.id,
            posted_at=e.posted_at,
            description=e.description,
            direction=p.direction,
            amount_cents=p.amount_cents,
        )
        for _, p, e in rows
        if p
    ]
    return Detail(**AccountOut.model_validate(rows[0][0]).model_dump(), recent_postings=recent)


@router.get("/{id}/balance", response_model=Balance)
def account_balance(id: UUID, db: DB, user: Reader):
    result = ledger.balances(db, id)
    if not result:
        raise Problem(404, "account_not_found", "No account has that ID.")
    return result[0]
