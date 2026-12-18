"""Serialize just the append step so concurrent writers share one hash chain."""

import json
from datetime import UTC, datetime
from hashlib import sha256
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.models import Audit


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def checksum(row: Audit):
    fields = {
        "id": row.id,
        "actor": row.actor,
        "action": row.action,
        "entity_type": row.entity_type,
        "entity_id": str(row.entity_id),
        "request_id": row.request_id,
        "before": row.before,
        "after": row.after,
        "created_at": row.created_at.astimezone(UTC).isoformat(),
    }
    return sha256(((row.prev_hash or "") + canonical(fields)).encode()).hexdigest()


def append(
    db: Session, actor: str, request_id: str, action: str, entity_id: UUID, after: dict, before=None
):
    # Separate lock namespace from the single-bigint idempotency locks.
    db.execute(text("SELECT pg_advisory_xact_lock(8124, 1)"))
    previous = db.scalar(select(Audit.row_hash).order_by(Audit.id.desc()).limit(1))
    row = Audit(
        id=db.scalar(text("SELECT nextval(pg_get_serial_sequence('audit_log', 'id'))")),
        actor=actor,
        request_id=request_id,
        action=action,
        entity_type=action.split(".")[0],
        entity_id=entity_id,
        before=before,
        after=after,
        prev_hash=previous,
        created_at=datetime.now(UTC),
    )
    row.row_hash = checksum(row)
    db.add(row)
    db.flush()


def verify(db: Session):
    previous = None
    count = 0
    for row in db.scalars(select(Audit).order_by(Audit.id).execution_options(yield_per=500)):
        if row.prev_hash != previous or row.row_hash != checksum(row):
            return {"valid": False, "checked": count, "first_bad_id": row.id}
        previous = row.row_hash
        count += 1
    return {"valid": True, "checked": count, "head": previous}
