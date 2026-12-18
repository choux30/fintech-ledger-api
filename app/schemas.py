from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.config import MAX_CENTS

AccountType = Literal["asset", "liability", "equity", "revenue", "expense"]
Status = Literal["posted", "reversed"]
Code = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{1,32}$")]
Name = Annotated[str, StringConstraints(min_length=1, max_length=200, pattern=r"^[^\x00]+$")]


class Model(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid", str_strip_whitespace=True)


class AccountIn(Model):
    code: Code = Field(examples=["1020"])
    name: Name = Field(examples=["Petty cash"])
    type: AccountType = Field(examples=["asset"])
    currency: Literal["USD"] = "USD"
    allow_negative: bool = Field(False, strict=True)


class AccountOut(AccountIn):
    id: UUID
    cached_balance_cents: int
    created_at: datetime
    updated_at: datetime


class Line(Model):
    account_code: Code
    direction: Literal["debit", "credit"]
    amount_cents: int = Field(strict=True, gt=0, le=MAX_CENTS)


class EntryIn(Model):
    description: Name
    postings: list[Line] = Field(min_length=2, max_length=500)
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "description": "Customer payment for invoice 1042",
                    "postings": [
                        {"account_code": "1010", "direction": "debit", "amount_cents": 125000},
                        {"account_code": "4010", "direction": "credit", "amount_cents": 125000},
                    ],
                }
            ]
        }
    )


class EntryOut(Model):
    id: UUID
    description: str
    status: Status
    posted_at: datetime
    created_by: str
    reverses_entry_id: UUID | None
    postings: list[Line]


class Recent(Model):
    id: UUID
    entry_id: UUID
    direction: str
    amount_cents: int
    posted_at: datetime
    description: str


class Detail(AccountOut):
    recent_postings: list[Recent]


class Balance(Model):
    id: UUID
    code: str
    currency: str
    type: AccountType
    cached_balance_cents: int
    derived_balance_cents: int
    matches: bool


class Trial(Model):
    currency: str
    debit_total_cents: int
    credit_total_cents: int
    net_cents: int
    balanced: bool
    cache_matches: bool
    accounts: list[Balance]


class AuditOut(Model):
    id: int
    actor: str
    action: str
    entity_type: str
    entity_id: UUID
    before: dict | None
    after: dict
    request_id: str
    created_at: datetime
    prev_hash: str | None
    row_hash: str


class ErrorBody(Model):
    code: str
    message: str
    details: dict


class Error(Model):
    error: ErrorBody
