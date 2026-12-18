from collections import defaultdict
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import case, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.config import MAX_CENTS
from app.errors import Problem
from app.models import Account, Entry, Posting
from app.schemas import AccountIn, AccountOut, Balance, EntryIn, EntryOut, Line, Trial
from app.services import audit

DEBIT_NORMAL = ("asset", "expense")


def validate_totals(lines: list[Line]):
    if len(lines) < 2:
        raise Problem(422, "too_few_postings", "At least two postings are required.")
    debit = sum(p.amount_cents for p in lines if p.direction == "debit")
    credit = sum(p.amount_cents for p in lines if p.direction == "credit")
    if debit != credit:
        raise Problem(
            422,
            "unbalanced_entry",
            f"Debits ({debit}) do not equal credits ({credit}).",
            debit_total_cents=debit,
            credit_total_cents=credit,
        )


def create_account(db: Session, body: AccountIn, actor: str, rid: str):
    row = db.scalar(
        insert(Account)
        .values(**body.model_dump())
        .on_conflict_do_nothing(index_elements=[Account.code])
        .returning(Account)
    )
    if not row:
        raise Problem(409, "duplicate_account", "This account code already exists.")
    result = AccountOut.model_validate(row)
    audit.append(db, actor, rid, "account.created", row.id, result.model_dump(mode="json"))
    return result


def snapshot(entry: Entry, lines: list[Line]):
    return EntryOut(
        id=entry.id,
        description=entry.description,
        status=entry.status,
        posted_at=entry.posted_at,
        created_by=entry.created_by,
        reverses_entry_id=entry.reverses_entry_id,
        postings=lines,
    )


def read_entries(db: Session, rows):
    entries = list(rows)
    if not entries:
        return []
    lines = defaultdict(list)
    query = (
        select(Posting, Account.code)
        .join(Account)
        .where(Posting.entry_id.in_([e.id for e in entries]))
        .order_by(Posting.entry_id, Posting.position)
    )
    for posting, code in db.execute(query):
        lines[posting.entry_id].append(
            Line(account_code=code, direction=posting.direction, amount_cents=posting.amount_cents)
        )
    return [snapshot(e, lines[e.id]) for e in entries]


def get_entry(db: Session, entry_id: UUID, lock=False):
    entry = db.get(Entry, entry_id, with_for_update=lock)
    if not entry:
        raise Problem(404, "entry_not_found", "No entry has that ID.")
    return entry


def post(
    db: Session,
    body: EntryIn,
    actor: str,
    rid: str,
    *,
    original: Entry | None = None,
    posted_at: datetime | None = None,
):
    validate_totals(body.postings)
    codes = {p.account_code for p in body.postings}
    # Acquire all account locks in a single global order, even for a reversal.
    query = select(Account).where(Account.code.in_(codes)).order_by(Account.id).with_for_update()
    accounts = {a.code: a for a in db.scalars(query.execution_options(populate_existing=True))}
    if missing := codes - accounts.keys():
        raise Problem(422, "unknown_account", "Unknown account code.", codes=sorted(missing))

    deltas = defaultdict(int)
    for line in body.postings:
        account = accounts[line.account_code]
        increases = (account.type in DEBIT_NORMAL) == (line.direction == "debit")
        deltas[account.code] += line.amount_cents if increases else -line.amount_cents

    changes = []
    now = datetime.now(UTC)
    for code, account in accounts.items():
        before = AccountOut.model_validate(account).model_dump(mode="json")
        balance = account.cached_balance_cents + deltas[code]
        if account.type == "asset" and not account.allow_negative and balance < 0:
            raise Problem(
                422, "negative_balance", "This posting would overdraw an asset.", account_code=code
            )
        if not -MAX_CENTS - 1 <= balance <= MAX_CENTS:
            raise Problem(
                422, "balance_overflow", "Balance exceeds the database range.", account_code=code
            )
        account.cached_balance_cents = balance
        account.updated_at = now
        changes.append(
            (account.id, before, AccountOut.model_validate(account).model_dump(mode="json"))
        )

    entry = Entry(
        description=body.description,
        created_by=actor,
        posted_at=posted_at or now,
        reverses_entry_id=original.id if original else None,
    )
    db.add(entry)
    db.flush()
    for position, line in enumerate(body.postings):
        db.add(
            Posting(
                entry_id=entry.id,
                account_id=accounts[line.account_code].id,
                position=position,
                direction=line.direction,
                amount_cents=line.amount_cents,
            )
        )
    db.flush()
    result = snapshot(entry, body.postings)
    audit.append(db, actor, rid, "entry.posted", entry.id, result.model_dump(mode="json"))
    for account_id, before, after in changes:
        audit.append(db, actor, rid, "account.balance_changed", account_id, after, before)
    return result


def reverse(db: Session, entry_id: UUID, actor: str, rid: str):
    entry = get_entry(db, entry_id, lock=True)
    if entry.status == "reversed":
        raise Problem(409, "already_reversed", "This entry has already been reversed.")
    before = read_entries(db, [entry])[0]
    lines = [
        Line(
            account_code=p.account_code,
            amount_cents=p.amount_cents,
            direction="credit" if p.direction == "debit" else "debit",
        )
        for p in before.postings
    ]
    result = post(
        db,
        EntryIn(description=f"Reversal of {entry.id}", postings=lines),
        actor,
        rid,
        original=entry,
    )
    entry.status = "reversed"
    audit.append(
        db,
        actor,
        rid,
        "entry.reversed",
        entry.id,
        snapshot(entry, before.postings).model_dump(mode="json"),
        before.model_dump(mode="json"),
    )
    return result


def balances(db: Session, account_id: UUID | None = None):
    # One statement reads postings and cache from the same PostgreSQL snapshot.
    signed = case((Posting.direction == "debit", Posting.amount_cents), else_=-Posting.amount_cents)
    query = (
        select(Account, func.coalesce(func.sum(signed), 0))
        .outerjoin(Posting)
        .group_by(Account.id)
        .order_by(Account.code)
    )
    if account_id is not None:
        query = query.where(Account.id == account_id)
    result = []
    for a, net in db.execute(query):
        derived = int(net) if a.type in DEBIT_NORMAL else -int(net)
        result.append(
            Balance(
                id=a.id,
                code=a.code,
                currency=a.currency,
                type=a.type,
                cached_balance_cents=a.cached_balance_cents,
                derived_balance_cents=derived,
                matches=a.cached_balance_cents == derived,
            )
        )
    return result


def reconcile(db: Session):
    rows = balances(db)
    signed = [a.derived_balance_cents * (1 if a.type in DEBIT_NORMAL else -1) for a in rows]
    debit = sum(max(v, 0) for v in signed)
    credit = sum(max(-v, 0) for v in signed)
    return Trial(
        currency="USD",
        debit_total_cents=debit,
        credit_total_cents=credit,
        net_cents=debit - credit,
        balanced=debit == credit,
        cache_matches=all(r.matches for r in rows),
        accounts=rows,
    )
