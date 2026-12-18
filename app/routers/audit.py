from uuid import UUID

from fastapi import APIRouter, Query
from sqlalchemy import select

from app.deps import DB, Reader
from app.models import Audit
from app.schemas import AuditOut

router = APIRouter(tags=["Audit"])


@router.get("/audit", response_model=list[AuditOut])
def history(
    db: DB,
    user: Reader,
    entity_id: UUID | None = None,
    entity_type: str | None = None,
    actor: str | None = None,
    request_id: str | None = None,
    action: str | None = None,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0, le=2**63 - 1),
    before_id: int | None = Query(None, ge=1, le=2**63 - 1),
):
    """Newest first. Pass the last ID as before_id for the next page."""
    query = select(Audit)
    for column, value in [
        (Audit.entity_id, entity_id),
        (Audit.entity_type, entity_type),
        (Audit.actor, actor),
        (Audit.request_id, request_id),
        (Audit.action, action),
    ]:
        if value is not None:
            query = query.where(column == value)
    if before_id is not None:
        query = query.where(Audit.id < before_id)
    return db.scalars(query.order_by(Audit.id.desc()).limit(limit).offset(offset)).all()
