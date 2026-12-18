from uuid import UUID

from fastapi import APIRouter, Query, Request
from sqlalchemy import select

from app.deps import DB, Key, Reader, Writer
from app.models import Account, Entry, Posting
from app.schemas import EntryIn, EntryOut, Model, Status
from app.services import idempotency, ledger

router = APIRouter(prefix="/entries", tags=["Journal"])


@router.post("", response_model=EntryOut, status_code=201)
def post_entry(body: EntryIn, request: Request, db: DB, actor: Writer, key: Key):
    """Debits must equal credits in integer USD cents. Retry with the original key within 24 hours."""
    return idempotency.execute(
        db,
        request,
        actor,
        key,
        body,
        lambda: ledger.post(db, body, actor, request.state.request_id),
    )


@router.get("", response_model=list[EntryOut])
def list_entries(
    db: DB,
    user: Reader,
    account_code: str | None = None,
    account_id: UUID | None = None,
    status: Status | None = None,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0, le=2**63 - 1),
):
    query = select(Entry)
    if status:
        query = query.where(Entry.status == status)
    if account_id is not None or account_code is not None:
        sub = select(Posting.entry_id).join(Account)
        if account_code is not None:
            sub = sub.where(Account.code == account_code)
        if account_id is not None:
            sub = sub.where(Account.id == account_id)
        query = query.where(Entry.id.in_(sub))
    return ledger.read_entries(
        db,
        db.scalars(
            query.order_by(Entry.posted_at.desc(), Entry.id.desc()).limit(limit).offset(offset)
        ),
    )


@router.get("/{id}", response_model=EntryOut)
def entry_detail(id: UUID, db: DB, user: Reader):
    return ledger.read_entries(db, [ledger.get_entry(db, id)])[0]


@router.post("/{id}/reverse", response_model=EntryOut, status_code=201)
def reverse_entry(
    id: UUID, request: Request, db: DB, actor: Writer, key: Key, body: Model | None = None
):
    """Create a linked opposite entry. No request body is necessary."""
    return idempotency.execute(
        db,
        request,
        actor,
        key,
        body,
        lambda: ledger.reverse(db, id, actor, request.state.request_id),
    )
