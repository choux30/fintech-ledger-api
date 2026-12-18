import os
from uuid import uuid4

import pytest
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.engine import make_url

from alembic import command

url = os.environ.get("TEST_DATABASE_URL", "")
if (
    not url
    or make_url(url).database != "ledger_test"
    or make_url(url).drivername != "postgresql+psycopg"
):
    raise pytest.UsageError(
        "Set TEST_DATABASE_URL to a disposable PostgreSQL database named ledger_test."
    )
os.environ["DATABASE_URL"] = url

from app.db import Session, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.schemas import AccountIn  # noqa: E402
from app.services.audit import verify  # noqa: E402
from app.services.ledger import create_account, reconcile  # noqa: E402
from scripts.create_key import issue  # noqa: E402
from scripts.seed import CHART  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def migrated():
    with engine.connect() as conn:
        if conn.scalar(text("SELECT current_database()")) != "ledger_test":
            raise RuntimeError("Refusing to reset any other database.")
    command.upgrade(Config("alembic.ini"), "head")
    yield
    engine.dispose()


@pytest.fixture(autouse=True)
def clean(migrated):
    with Session.begin() as db:
        db.execute(
            text(
                "TRUNCATE audit_log, idempotency_keys, accounts, postings, journal_entries, api_keys RESTART IDENTITY"
            )
        )
    yield
    with Session() as db:
        report = reconcile(db)
        assert report.net_cents == 0 and report.cache_matches
        assert verify(db)["valid"]


@pytest.fixture
def client(clean):
    with Session.begin() as db:
        for name, role in [("writer", "writer"), ("second", "writer"), ("reader", "reader")]:
            issue(db, name, role, name)
        for code, name, kind in CHART:
            create_account(db, AccountIn(code=code, name=name, type=kind), "setup", str(uuid4()))
    with TestClient(
        app, base_url="http://testserver/api/v1/", headers={"Authorization": "Bearer writer"}
    ) as api:
        yield api


@pytest.fixture
def write(client):
    def send(body=None, key=None, path="entries", actor="writer"):
        return client.post(
            path,
            json=body,
            headers={"Idempotency-Key": key or str(uuid4()), "Authorization": "Bearer " + actor},
        )

    return send
