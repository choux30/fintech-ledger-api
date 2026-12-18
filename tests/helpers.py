from sqlalchemy import func, select

from app.db import Session
from app.models import Account, Audit, Entry, Posting, Receipt


def payment(amount=125000, debit="1010", credit="4010"):
    return {
        "description": "Invoice 1042",
        "postings": [
            {"account_code": debit, "direction": "debit", "amount_cents": amount},
            {"account_code": credit, "direction": "credit", "amount_cents": amount},
        ],
    }


def counts():
    with Session() as db:
        return tuple(
            db.scalar(select(func.count()).select_from(table))
            for table in [Account, Entry, Posting, Audit, Receipt]
        )


def balances(client):
    return {a["code"]: a["cached_balance_cents"] for a in client.get("accounts").json()}


def reverse_path(entry):
    return "entries/" + entry["id"] + "/reverse"
