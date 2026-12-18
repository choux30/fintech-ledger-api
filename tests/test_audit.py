import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.db import Session
from app.services.audit import verify
from tests.helpers import balances, counts, payment, reverse_path


def test_audit_attributes_full_snapshots_and_groups_by_request(client, write):
    result = write(payment())
    rid = result.headers["X-Request-ID"]
    rows = client.get("audit?request_id=" + rid).json()
    assert len(rows) == 3
    assert all(row["actor"] == "writer" for row in rows)
    assert rows[-1]["action"] == "entry.posted" and rows[-1]["after"] == result.json()
    assert rows[-1]["before"] is None
    for row in rows[:2]:
        assert row["before"]["cached_balance_cents"] == 0
        assert row["after"]["cached_balance_cents"] == 125000


def test_audit_cursor_and_actor_filter(client, write):
    write(payment())
    first = client.get("audit?actor=writer&limit=2").json()
    second = client.get(f"audit?actor=writer&before_id={first[-1]['id']}").json()
    assert len(first) == 2 and len(second) == 1
    assert first[0]["id"] > first[1]["id"] > second[0]["id"]


def test_reversal_audit_links_to_original(client, write):
    original = write(payment()).json()
    result = write(path=reverse_path(original))
    rows = client.get("audit?entity_id=" + original["id"]).json()
    assert rows[0]["action"] == "entry.reversed"
    assert rows[0]["before"] == original and rows[0]["after"]["status"] == "reversed"
    reverse = client.get("audit?entity_id=" + result.json()["id"]).json()[0]
    assert reverse["after"]["reverses_entry_id"] == original["id"]
    assert rows[0]["request_id"] == reverse["request_id"]


def test_failed_audit_insert_rolls_back_everything(client, write):
    before = counts()
    with Session.begin() as db:
        db.execute(
            text(
                "ALTER TABLE audit_log ADD CONSTRAINT test_failure CHECK (action <> 'account.balance_changed')"
            )
        )
    try:
        response = write(payment(), "retry")
        assert response.status_code == 500
        assert counts() == before and balances(client)["1010"] == 0
    finally:
        with Session.begin() as db:
            db.execute(text("ALTER TABLE audit_log DROP CONSTRAINT test_failure"))
    assert write(payment(), "retry").status_code == 201


def test_tamper_detection_locates_modified_row_without_committing(write):
    write(payment())
    with Session() as db:
        assert verify(db)["valid"]
        db.execute(text("ALTER TABLE audit_log DISABLE TRIGGER immutable"))
        db.execute(text("UPDATE audit_log SET actor='changed' WHERE id=3"))
        assert verify(db) == {"valid": False, "checked": 2, "first_bad_id": 3}
        # Session close rolls back both the DDL and the test edit.


@pytest.mark.parametrize("table", ["postings", "audit_log"])
@pytest.mark.parametrize("action", ["DELETE FROM {}", "UPDATE {} SET created_at=now()"])
def test_direct_history_edits_are_blocked(write, table, action):
    write(payment())
    with pytest.raises(IntegrityError, match="append-only"), Session.begin() as db:
        db.execute(text(action.format(table)))


def test_database_rejects_empty_entry_on_commit():
    with pytest.raises(IntegrityError, match="unbalanced"), Session.begin() as db:
        db.execute(
            text(
                "INSERT INTO journal_entries (id,description,created_by) VALUES (gen_random_uuid(),'x','test')"
            )
        )


def test_database_rejects_late_postings(write):
    write(payment())
    with pytest.raises(IntegrityError, match="closed"), Session.begin() as db:
        db.execute(
            text("""INSERT INTO postings(id,entry_id,account_id,position,direction,amount_cents)
            SELECT gen_random_uuid(),entry_id,account_id,40,'credit',1 FROM postings LIMIT 1""")
        )


def test_database_rejects_unbalanced_direct_sql_even_with_two_lines(client):
    with pytest.raises(IntegrityError, match="unbalanced"), Session.begin() as db:
        entry = db.scalar(
            text(
                "INSERT INTO journal_entries (id,description,created_by) VALUES (gen_random_uuid(),'x','test') RETURNING id"
            )
        )
        for position, code, direction, amount in [
            (1, "1010", "debit", 50),
            (2, "4010", "credit", 49),
        ]:
            db.execute(
                text("""INSERT INTO postings(id,entry_id,account_id,position,direction,amount_cents)
                 SELECT gen_random_uuid(),:entry,id,:position,:direction,:amount FROM accounts WHERE code=:code"""),
                dict(entry=entry, position=position, direction=direction, amount=amount, code=code),
            )
