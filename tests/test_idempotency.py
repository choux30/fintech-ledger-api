from sqlalchemy import text

from app.db import Session
from tests.helpers import counts, payment, reverse_path


def test_replay_returns_identical_bytes_and_no_new_rows(write):
    body = payment()
    first = write(body, "once")
    before = counts()
    replay = write(dict(reversed(body.items())), "once")
    assert first.status_code == replay.status_code == 201 and first.content == replay.content
    assert counts() == before


def test_reusing_key_for_other_body_or_path_conflicts(write):
    entry = write(payment(), "one").json()
    for response in (write(payment(1), "one"), write(key="one", path=reverse_path(entry))):
        assert (
            response.status_code == 409
            and response.json()["error"]["code"] == "idempotency_conflict"
        )


def test_missing_key_returns_400_on_all_mutations(client, write):
    entry = write(payment()).json()
    for path, body in [
        ("entries", payment()),
        ("accounts", {"name": "Cash", "code": "1020", "type": "asset"}),
        (reverse_path(entry), None),
    ]:
        assert client.post(path, json=body).status_code == 400


def test_actor_scopes_are_independent(write):
    assert (
        write(payment(), "shared").json()["id"]
        != write(payment(), "shared", actor="second").json()["id"]
    )


def test_expired_key_can_be_reused(write):
    first = write(payment(), "old").json()
    with Session.begin() as db:
        assert db.scalar(
            text("SELECT expires_at - created_at = interval '24 hours' FROM idempotency_keys")
        )
        db.execute(text("UPDATE idempotency_keys SET expires_at=now()-interval '1 second'"))
    assert write(payment(), "old").json()["id"] != first["id"]


def test_account_and_reversal_replay_are_safe(write):
    account = {"code": "1050", "name": "Cash drawer", "type": "asset"}
    first = write(account, "a", "accounts")
    assert first.status_code == 201 and write(account, "a", "accounts").content == first.content
    path = reverse_path(write(payment()).json())
    reversal = write(None, "r", path)
    assert reversal.status_code == 201 and write(None, "r", path).content == reversal.content


def test_original_receipt_survives_later_reversal(client, write):
    first = write(payment(), "old-payment")
    assert write(path=reverse_path(first.json())).status_code == 201
    assert write(payment(), "old-payment").content == first.content
    assert client.get("entries/" + first.json()["id"]).json()["status"] == "reversed"
