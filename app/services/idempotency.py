from collections.abc import Callable
from datetime import timedelta
from hashlib import sha256

from fastapi import Request, Response
from pydantic import BaseModel
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.errors import Problem
from app.models import Receipt
from app.services.audit import canonical


def execute(
    db: Session,
    request: Request,
    actor: str,
    key: str,
    body: BaseModel | None,
    operation: Callable[[], BaseModel],
):
    payload = body.model_dump(mode="json") if body else None
    fingerprint = sha256(
        canonical([request.method, request.url.path, payload]).encode()
    ).hexdigest()
    # Serialize competing first uses before any ledger side effects. A hash collision
    # only makes unrelated callers wait. The lookup still compares the full pair.
    db.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:scope, 0))"),
        {"scope": canonical([actor, key])},
    )
    stored = db.get(Receipt, (actor, key), with_for_update=True)
    now = db.scalar(select(func.clock_timestamp()))
    if stored and stored.expires_at > now:
        if stored.request_fingerprint != fingerprint:
            raise Problem(409, "idempotency_conflict", "This key was used for a different request.")
        result, status = stored.response_body, stored.response_status
    else:
        result, status = operation().model_dump(mode="json"), 201
        record = stored or Receipt(actor=actor, key=key)
        record.created_at = db.scalar(select(func.clock_timestamp()))
        record.expires_at = record.created_at + timedelta(hours=24)
        record.response_status = status
        record.response_body = result
        record.request_fingerprint = fingerprint
        db.add(record)
    response = Response(canonical(result), status_code=status, media_type="application/json")
    db.commit()  # Includes the ledger, audit chain and receipt. Never reply before commit.
    return response
