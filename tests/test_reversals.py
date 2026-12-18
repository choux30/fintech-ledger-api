import pytest

from tests.helpers import balances, counts, payment, reverse_path


def test_reversal_restores_balances_and_preserves_history(client, write):
    initial = balances(client)
    first = write(payment()).json()
    reversal = write(path=reverse_path(first)).json()
    assert reversal["reverses_entry_id"] == first["id"]
    assert balances(client) == initial
    original = client.get("entries/" + first["id"]).json()
    assert original == dict(first, status="reversed")
    assert [p["direction"] for p in reversal["postings"]] == ["credit", "debit"]
    assert len(client.get("entries").json()) == 2


def test_already_reversed_returns_conflict(write):
    path = reverse_path(write(payment()).json())
    assert write(path=path).status_code == 201
    before = counts()
    assert write(path=path).status_code == 409 and counts() == before


def test_overdraft_on_reversal_leaves_original_posted(write, client):
    first = write(payment(100)).json()
    write(payment(90, "5010", "1010"))
    before = counts()
    assert write(path=reverse_path(first)).status_code == 422
    assert client.get("entries/" + first["id"]).json() == first and counts() == before


@pytest.mark.parametrize("method", ["PUT", "DELETE", "PATCH"])
def test_no_history_edit_routes(method, client, write):
    entry = write(payment()).json()
    for prefix in ("entries/", "postings/", "audit/"):
        assert client.request(method, prefix + entry["id"]).status_code in (404, 405)
