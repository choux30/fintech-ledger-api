"""Issue or revoke one key. A generated token is shown only on issue."""

import argparse
from datetime import UTC, datetime
from secrets import token_urlsafe
from uuid import uuid4

from sqlalchemy import select

from app.db import Session
from app.deps import digest
from app.models import ApiKey
from app.services import audit


def summary(key):
    return {
        "name": key.name,
        "role": key.role,
        "revoked_at": key.revoked_at.isoformat() if key.revoked_at else None,
    }


def issue(db, name, role, token=None):
    token = token or token_urlsafe(32)
    key = ApiKey(name=name, role=role, key_hash=digest(token))
    db.add(key)
    db.flush()
    audit.append(db, "system:cli", str(uuid4()), "api_key.created", key.id, summary(key))
    return token


def revoke(db, name):
    key = db.scalar(select(ApiKey).where(ApiKey.name == name).with_for_update())
    if not key or key.revoked_at:
        raise ValueError("No active key with that name.")
    before = summary(key)
    key.revoked_at = datetime.now(UTC)
    audit.append(db, "system:cli", str(uuid4()), "api_key.revoked", key.id, summary(key), before)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["reader", "writer", "revoke"])
    parser.add_argument("name")
    args = parser.parse_args()
    if not args.name.strip() or len(args.name) > 80 or args.name.startswith("system:"):
        parser.error("Choose a unique name of 1 to 80 characters outside the system: namespace.")
    with Session.begin() as db:
        if args.action == "revoke":
            revoke(db, args.name)
            return
        if db.scalar(select(ApiKey).where(ApiKey.name == args.name)):
            parser.error("That name is already in use. Choose a new name.")
        token = issue(db, args.name, args.action)
    print(token)


if __name__ == "__main__":
    main()
