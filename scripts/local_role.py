"""Configure the limited HTTP service role for local Compose only."""

from sqlalchemy import text

from app.db import Session

if __name__ == "__main__":
    with Session.begin() as db:
        if not db.scalar(text("SELECT 1 FROM pg_roles WHERE rolname='ledger_api'")):
            db.execute(text("CREATE ROLE ledger_api LOGIN PASSWORD 'local-runtime-only'"))
        for statement in [
            "GRANT USAGE ON SCHEMA public TO ledger_api",
            "GRANT SELECT ON api_keys, accounts, postings, journal_entries, audit_log, idempotency_keys TO ledger_api",
            "GRANT INSERT ON accounts, postings, journal_entries, audit_log, idempotency_keys TO ledger_api",
            "GRANT UPDATE (cached_balance_cents, updated_at) ON accounts TO ledger_api",
            "GRANT UPDATE (status) ON journal_entries TO ledger_api",
            "GRANT UPDATE ON idempotency_keys TO ledger_api",
            "GRANT USAGE ON SEQUENCE audit_log_id_seq TO ledger_api",
        ]:
            db.execute(text(statement))
