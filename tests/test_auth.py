from uuid import uuid4

from app.db import Session
from scripts.create_key import revoke
from tests.helpers import payment, reverse_path


def test_missing_or_unknown_token_returns_401(client):
    for value in ("Bearer invalid", ""):
        assert client.get("accounts", headers={"Authorization": value}).status_code == 401
    client.headers.pop("Authorization")
    assert client.get("accounts").status_code == 401
    assert client.get("health").json() == {"status": "ok"}


def test_reader_can_read_but_cannot_mutate(client, write):
    first = write(payment()).json()
    for route in ("accounts", "entries", "audit", "reconciliation"):
        assert client.get(route, headers={"Authorization": "Bearer reader"}).status_code == 200
    for path, body in [
        ("entries", payment()),
        ("accounts", {"code": "1020", "name": "Petty cash", "type": "asset"}),
        (reverse_path(first), None),
    ]:
        assert write(body, path=path, actor="reader").status_code == 403


def test_revoked_credentials_stop_working(client):
    with Session.begin() as db:
        revoke(db, "writer")
    assert client.get("entries").status_code == 401


def test_unknown_entities_return_consistent_404(client, write):
    unknown = str(uuid4())
    for path in ("accounts/" + unknown, "accounts/" + unknown + "/balance", "entries/" + unknown):
        response = client.get(path)
        assert response.status_code == 404
        assert set(response.json()["error"]) == {"code", "message", "details"}
    assert write(path=f"entries/{unknown}/reverse").status_code == 404


def test_openapi_marks_write_header_required_and_includes_examples(client):
    doc = client.get("http://testserver/openapi.json").json()
    for path in doc["paths"].values():
        if "post" in path:
            assert any(
                p["name"] == "Idempotency-Key" and p["required"] for p in path["post"]["parameters"]
            )
    assert (
        doc["components"]["schemas"]["EntryIn"]["examples"][0]["postings"] == payment()["postings"]
    )


def test_writer_required_even_when_key_header_is_valid(client):
    client.headers.pop("Authorization")
    response = client.post("entries", json=payment(), headers={"Idempotency-Key": "operation-1"})
    assert response.status_code == 401 and response.headers["www-authenticate"] == "Bearer"
