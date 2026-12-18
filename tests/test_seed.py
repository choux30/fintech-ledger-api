from sqlalchemy import select

from app.db import Session
from app.models import ApiKey, Entry
from scripts.seed import READER, seed
from tests.helpers import counts


def test_month_seed_is_repeatable_and_has_no_active_writer():
    with Session.begin() as db:
        assert seed(db)
    before = counts()
    assert before[:3] == (6, 30, 60)
    with Session.begin() as db:
        assert not seed(db)
        key = db.scalars(select(ApiKey)).one()
        assert key.role == "reader" and key.key_hash != READER
        assert {d.day for d in db.scalars(select(Entry.posted_at))} == set(range(1, 31))
    assert counts() == before
