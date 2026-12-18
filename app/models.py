from datetime import datetime
from typing import ClassVar
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Identity,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped
from sqlalchemy.orm import mapped_column as col


class Base(DeclarativeBase):
    type_annotation_map: ClassVar = {str: Text, datetime: DateTime(timezone=True), dict: JSONB}


class Record:
    id: Mapped[UUID] = col(primary_key=True, default=uuid4)
    created_at: Mapped[datetime] = col(server_default=func.now())


class Account(Record, Base):
    __tablename__ = "accounts"
    code: Mapped[str] = col(unique=True)
    name: Mapped[str]
    type: Mapped[str]
    currency: Mapped[str] = col(server_default="USD")
    cached_balance_cents: Mapped[int] = col(BigInteger, server_default="0")
    allow_negative: Mapped[bool] = col(server_default=text("false"))
    updated_at: Mapped[datetime] = col(server_default=func.now())
    __table_args__ = (
        CheckConstraint("type IN ('asset','liability','equity','revenue','expense')"),
        CheckConstraint("currency = 'USD'"),
        CheckConstraint("type <> 'asset' OR allow_negative OR cached_balance_cents >= 0"),
    )


class Entry(Record, Base):
    __tablename__ = "journal_entries"
    description: Mapped[str]
    status: Mapped[str] = col(server_default="posted")
    reverses_entry_id: Mapped[UUID | None] = col(ForeignKey("journal_entries.id"), unique=True)
    posted_at: Mapped[datetime] = col(server_default=func.now(), index=True)
    created_by: Mapped[str]
    # A posting can only be inserted in the transaction that created its entry.
    creation_xid: Mapped[str] = col(server_default=text("pg_current_xact_id()::text"))
    __table_args__ = (
        CheckConstraint("status IN ('posted','reversed')"),
        CheckConstraint("id <> reverses_entry_id"),
    )


class Posting(Record, Base):
    __tablename__ = "postings"
    entry_id: Mapped[UUID] = col(ForeignKey("journal_entries.id"))
    account_id: Mapped[UUID] = col(ForeignKey("accounts.id"), index=True)
    position: Mapped[int]
    direction: Mapped[str]
    amount_cents: Mapped[int] = col(BigInteger)
    __table_args__ = (
        UniqueConstraint("entry_id", "position"),
        CheckConstraint("direction IN ('debit','credit')"),
        CheckConstraint("amount_cents > 0"),
    )


class Audit(Base):
    __tablename__ = "audit_log"
    id: Mapped[int] = col(BigInteger, Identity(always=False), primary_key=True)
    actor: Mapped[str] = col(index=True)
    action: Mapped[str]
    entity_type: Mapped[str]
    entity_id: Mapped[UUID] = col(index=True)
    before: Mapped[dict | None] = col(JSONB(none_as_null=True))
    after: Mapped[dict]
    request_id: Mapped[str] = col(index=True)
    prev_hash: Mapped[str | None]
    row_hash: Mapped[str]
    created_at: Mapped[datetime] = col(server_default=func.clock_timestamp())


class Receipt(Base):
    __tablename__ = "idempotency_keys"
    actor: Mapped[str] = col(primary_key=True)
    key: Mapped[str] = col(primary_key=True)
    request_fingerprint: Mapped[str]
    response_status: Mapped[int]
    response_body: Mapped[dict]
    created_at: Mapped[datetime] = col(server_default=func.clock_timestamp())
    expires_at: Mapped[datetime] = col(index=True)


class ApiKey(Record, Base):
    __tablename__ = "api_keys"
    name: Mapped[str] = col(unique=True)
    key_hash: Mapped[str] = col(unique=True)
    role: Mapped[str]
    revoked_at: Mapped[datetime | None]
    __table_args__ = (CheckConstraint("role IN ('reader','writer')"),)
