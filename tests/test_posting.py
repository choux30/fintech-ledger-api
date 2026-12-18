import pytest

from app.errors import Problem
from app.schemas import Line
from app.services.ledger import validate_totals
from tests.helpers import balances, counts, payment, reverse_path


def test_totals_are_checked_before_accessing_database():
    lines = [Line(**p) for p in payment()["postings"]]
    validate_totals(lines)
    with pytest.raises(Problem, match="Debits"):
        validate_totals([lines[0], lines[0]])


def test_balanced_entry_increases_cash_and_revenue(client, write):
    response = write(payment())
    assert response.status_code == 201
    assert response.json()["postings"] == payment()["postings"]
    assert balances(client)["1010"] == balances(client)["4010"] == 125000
    assert client.get("entries/" + response.json()["id"]).json() == response.json()


def test_unbalanced_entry_persists_nothing(write):
    before = counts()
    body = payment()
    body["postings"][1]["amount_cents"] = 120000
    response = write(body)
    assert response.status_code == 422
    assert response.json()["error"] == {
        "code": "unbalanced_entry",
        "message": "Debits (125000) do not equal credits (120000).",
        "details": {"debit_total_cents": 125000, "credit_total_cents": 120000},
    }
    assert counts() == before


@pytest.mark.parametrize("amount", [0, -1, True, 1.25, 1.0, "125000", 2**63])
def test_only_positive_integer_cents_are_accepted(write, amount):
    before = counts()
    assert write(payment(amount)).status_code == 422
    assert counts() == before


def test_single_posting_is_rejected(write):
    body = payment()
    body["postings"].pop()
    assert write(body).status_code == 422


def test_unknown_code_persists_nothing(write):
    before = counts()
    response = write(payment(credit="unknown"))
    assert response.status_code == 422 and response.json()["error"]["code"] == "unknown_account"
    assert counts() == before


def test_split_credits_preserve_line_order_and_signs(client, write):
    body = payment(900)
    body["postings"][1:] = [payment(300, credit=c)["postings"][1] for c in ("4010", "3010", "2010")]
    assert write(body).json()["postings"] == body["postings"]
    assert balances(client) == {
        "1010": 900,
        "1200": 0,
        "4010": 300,
        "3010": 300,
        "2010": 300,
        "5010": 0,
    }


def test_mixed_entries_reversals_and_filters(client, write):
    first = write(payment(1000)).json()
    write(payment(200, "5010", "2010"))
    write(path=reverse_path(first))
    report = client.get("reconciliation").json()
    assert (
        report["net_cents"] == 0
        and report["debit_total_cents"] == report["credit_total_cents"] == 200
    )
    assert len(client.get("entries?account_code=1010").json()) == 2
    assert client.get("entries?status=reversed").json()[0]["id"] == first["id"]


def test_duplicate_account_and_foreign_currency_are_rejected(write):
    body = {"code": "1010", "name": "Cash", "type": "asset"}
    assert write(body, path="accounts").status_code == 409
    assert write(dict(body, code="EUR", currency="EUR"), path="accounts").status_code == 422


def test_malformed_json_uses_error_envelope(client):
    response = client.post(
        "entries", content="{", headers={"Content-Type": "application/json", "Idempotency-Key": "x"}
    )
    assert response.status_code == 400 and response.json()["error"]["code"] == "malformed_json"
