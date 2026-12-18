from sqlalchemy import text

from app.db import Session
from app.services.ledger import reconcile
from tests.helpers import balances, counts, payment


def test_overdrawn_asset_rolls_back_all_changes(write):
    before = counts()
    result = write(payment(1, "5010", "1010"))
    assert result.status_code == 422 and result.json()["error"]["code"] == "negative_balance"
    assert counts() == before


def test_opted_in_asset_can_go_negative(write, client):
    body = {"code": "1020", "name": "Clearing", "type": "asset", "allow_negative": True}
    assert write(body, path="accounts").status_code == 201
    assert write(payment(10, "5010", "1020")).status_code == 201
    assert balances(client)["1020"] == -10 and balances(client)["5010"] == 10


def test_account_detail_balance_and_account_id_filter(client, write):
    account = client.get("accounts").json()[0]
    path = "accounts/" + account["id"]
    assert client.get(path).json()["recent_postings"] == []
    entry = write(payment(325)).json()
    assert client.get(path).json()["recent_postings"][0]["entry_id"] == entry["id"]
    assert client.get(path + "/balance").json()["derived_balance_cents"] == 325
    assert client.get("entries?account_id=" + account["id"]).json() == [entry]


def test_reconciliation_detects_cache_drift_without_changing_postings(write):
    write(payment(500))
    with Session() as db:
        db.execute(text("UPDATE accounts SET cached_balance_cents=1 WHERE code='1010'"))
        report = reconcile(db)
        assert not report.cache_matches and report.balanced
        assert report.accounts[0].derived_balance_cents == 500


def test_large_amounts_do_not_lose_cents_or_overflow_silently(write, client):
    assert write(payment(2**63 - 1)).status_code == 201
    assert write(payment(1)).json()["error"]["code"] == "balance_overflow"
    assert balances(client)["1010"] == 2**63 - 1


def test_repeated_account_policy_uses_whole_entry_net(client, write):
    body = payment(5, "5010", "1010")
    body["postings"].extend(payment(10)["postings"])
    assert write(body).status_code == 201
    assert balances(client)["1010"] == 5
