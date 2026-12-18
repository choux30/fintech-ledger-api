"""Bootstrap a fresh synthetic ledger exactly once. No persistent demo writer."""

from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import select, text

from app.db import Session
from app.models import Account, ApiKey
from app.schemas import AccountIn, EntryIn, Line
from app.services.ledger import create_account, post
from scripts.create_key import issue

CHART = [
    ("1010", "Cash", "asset"),
    ("1200", "Accounts Receivable", "asset"),
    ("2010", "Accounts Payable", "liability"),
    ("3010", "Owner Equity", "equity"),
    ("4010", "Sales Revenue", "revenue"),
    ("5010", "Rent Expense", "expense"),
]
READER = "synthetic-demo-reader"
ACTOR = "system:seed"


def month():
    yield 1, "Owner contribution", "1010", "3010", 1250000
    yield 2, "November studio rent invoiced", "5010", "2010", 180000
    yield 3, "Rent paid", "2010", "1010", 180000
    for day in range(4, 31):
        amount = 12500 + day * 375
        if day % 3 == 1:
            yield day, f"Design invoice {1100 + day}", "1200", "4010", amount
        elif day % 3 == 2:
            yield day, f"Workshop receipts, November {day}", "1010", "4010", amount
        else:
            yield day, f"Receipt for invoice {1098 + day}", "1010", "1200", amount - 750


def seed(db):
    db.execute(text("SELECT pg_advisory_xact_lock(8124, 2)"))
    if db.scalar(select(ApiKey).where(ApiKey.name == "system:demo-reader")):
        return False
    if db.scalar(select(Account.id).limit(1)):
        raise RuntimeError("Seed requires a fresh ledger.")
    issue(db, "system:demo-reader", "reader", READER)
    for code, name, kind in CHART:
        create_account(db, AccountIn(code=code, name=name, type=kind), ACTOR, str(uuid4()))
    for day, description, debit, credit, amount in month():
        body = EntryIn(
            description=description,
            postings=[
                Line(account_code=debit, direction="debit", amount_cents=amount),
                Line(account_code=credit, direction="credit", amount_cents=amount),
            ],
        )
        post(db, body, ACTOR, str(uuid4()), posted_at=datetime(2026, 11, day, 15, tzinfo=UTC))
    return True


if __name__ == "__main__":
    with Session.begin() as db:
        created = seed(db)
    print("Seeded 6 accounts and 30 entries." if created else "Demo already seeded.")
