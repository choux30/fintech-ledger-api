"""Run against a quiet, locally seeded API. The temporary writer is revoked on exit."""

import json
import os
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4

from app.db import Session
from app.services.audit import verify
from scripts.create_key import issue, revoke

URL = "http://api:8000/api/v1" if os.getenv("COMPOSE_DEMO") else "http://127.0.0.1:8000/api/v1"
payment = {
    "description": "Customer payment for invoice 1042",
    "postings": [
        {"account_code": "1010", "direction": "debit", "amount_cents": 125000},
        {"account_code": "4010", "direction": "credit", "amount_cents": 125000},
    ],
}


def run(token):
    def call(path, body=None, key=None, expected=200):
        headers = {"Authorization": f"Bearer {token}"}
        data = None
        if key:
            data = json.dumps(body).encode() if body is not None else b""
            headers.update({"Idempotency-Key": key, "Content-Type": "application/json"})
        try:
            response = urlopen(Request(URL + path, data, headers), timeout=15)
        except HTTPError as error:
            response = error
        with response:
            result = json.load(response)
            assert response.status == expected, (response.status, result)
            return result

    def count(path):
        n = 0
        while True:
            rows = call(f"{path}?limit=200&offset={n}")
            n += len(rows)
            if len(rows) < 200:
                return n

    def balances():
        return {a["code"]: a["cached_balance_cents"] for a in call("/accounts")}

    initial = balances()
    print("1. Starting balances in USD cents", initial)
    key = str(uuid4())
    entry = call("/entries", payment, key, 201)
    after = balances()
    assert after["1010"] == initial["1010"] + 125000 and after["4010"] == initial["4010"] + 125000
    print("2. Posted", entry["id"], "Cash", after["1010"], "Sales", after["4010"])
    counts = count("/entries"), count("/audit")
    replay = call("/entries", payment, key, 201)
    assert (
        replay == entry and balances() == after and counts == (count("/entries"), count("/audit"))
    )
    print("3. Replay returned the same entry. Balances and row counts stayed fixed.")
    invalid = json.loads(json.dumps(payment))
    invalid["postings"][1]["amount_cents"] = 120000
    error = call("/entries", invalid, str(uuid4()), 422)
    assert error["error"]["code"] == "unbalanced_entry"
    assert counts == (count("/entries"), count("/audit"))
    print("4. Rejected with 422. Unchanged entry and audit counts", counts)
    path = "/entries/" + entry["id"]
    reversal = call(path + "/reverse", key=str(uuid4()), expected=201)
    assert reversal["reverses_entry_id"] == entry["id"] and call(path)["status"] == "reversed"
    assert call("/entries/" + reversal["id"]) == reversal and balances() == initial
    rows = call("/audit?entity_id=" + entry["id"])
    assert [r["action"] for r in rows] == ["entry.reversed", "entry.posted"]
    print("5. Reversed by", rows[0]["actor"], "at", rows[0]["created_at"], "Balances restored.")
    report = call("/reconciliation")
    assert report["net_cents"] == 0 and report["cache_matches"]
    print("6. Trial balance net 0 cents. All caches match.")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without Python optimization so the checks execute.")
    name = "demo-" + str(uuid4())
    with Session.begin() as db:
        token = issue(db, name, "writer")
    try:
        run(token)
    finally:
        with Session.begin() as db:
            revoke(db, name)
    with Session() as db:
        proof = verify(db)
        assert proof["valid"]
        print(
            "7. Audit chain verified through", proof["checked"], "rows. Temporary writer revoked."
        )
