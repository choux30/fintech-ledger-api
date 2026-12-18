from hashlib import sha256
from typing import Annotated

from fastapi import Depends, Header, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.errors import Problem
from app.models import ApiKey

DB = Annotated[Session, Depends(get_db)]
bearer = HTTPBearer(auto_error=False)


def digest(token: str):
    return sha256(token.encode()).hexdigest()


def authenticated(
    db: DB, credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]
):
    if credentials:
        key = db.scalar(
            select(ApiKey).where(
                ApiKey.key_hash == digest(credentials.credentials), ApiKey.revoked_at.is_(None)
            )
        )
        if key:
            return key
    raise Problem(401, "unauthorized", "A valid API key is required.")


Reader = Annotated[ApiKey, Depends(authenticated)]


def writer(key: Reader):
    if key.role != "writer":
        raise Problem(403, "forbidden", "A writer key is required.")
    return key.name


Writer = Annotated[str, Depends(writer)]


def operation_key(
    request: Request, key: Annotated[str | None, Header(alias="Idempotency-Key")] = None
):
    if (
        not key
        or len(request.headers.getlist("Idempotency-Key")) != 1
        or len(key) > 128
        or not all(33 <= ord(c) <= 126 for c in key)
    ):
        raise Problem(
            400,
            "invalid_idempotency_key",
            "Send one Idempotency-Key (1 to 128 visible ASCII characters).",
        )
    return key


Key = Annotated[str, Depends(operation_key)]
