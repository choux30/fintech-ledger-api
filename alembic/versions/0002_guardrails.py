"""Enforce append-only history and balanced entries at the database boundary."""

from alembic import op

revision = "0002"
down_revision = "0001"


def upgrade():
    op.execute("""
    CREATE FUNCTION reject_edit() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
        RAISE EXCEPTION 'History is append-only' USING ERRCODE = '23514';
    END $$""")
    for table in ("postings", "audit_log"):
        op.execute(f"""CREATE TRIGGER immutable BEFORE UPDATE OR DELETE ON {table}
                       FOR EACH ROW EXECUTE FUNCTION reject_edit()""")
    op.execute("""
    CREATE FUNCTION check_open_entry() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
        IF NOT EXISTS (SELECT 1 FROM journal_entries WHERE id = NEW.entry_id
                       AND creation_xid = pg_current_xact_id()::text) THEN
            RAISE EXCEPTION 'Entry is closed' USING ERRCODE = '23514';
        END IF;
        RETURN NEW;
    END $$""")
    op.execute("""CREATE TRIGGER open_entry BEFORE INSERT ON postings
                  FOR EACH ROW EXECUTE FUNCTION check_open_entry()""")
    op.execute("""
    CREATE FUNCTION check_balanced() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
        IF EXISTS (
            SELECT 1 FROM postings WHERE entry_id = NEW.id
            HAVING count(*) < 2 OR sum(CASE WHEN direction = 'debit'
                                     THEN amount_cents ELSE -amount_cents END) <> 0
        ) THEN
            RAISE EXCEPTION 'Missing or unbalanced postings' USING ERRCODE = '23514';
        END IF;
        RETURN NULL;
    END $$""")
    op.execute("""CREATE CONSTRAINT TRIGGER balanced AFTER INSERT ON journal_entries
                  DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION check_balanced()""")
    op.execute("""
    CREATE FUNCTION guard_entry() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
        IF TG_OP = 'UPDATE' AND OLD.status = 'posted' AND NEW.status = 'reversed'
           AND (to_jsonb(NEW) - 'status') = (to_jsonb(OLD) - 'status')
           AND EXISTS (SELECT 1 FROM journal_entries WHERE reverses_entry_id = OLD.id)
        THEN RETURN NEW;
        END IF;
        RAISE EXCEPTION 'Only a linked reversal can change an entry' USING ERRCODE = '23514';
    END $$""")
    op.execute("""CREATE TRIGGER entry_history BEFORE UPDATE OR DELETE ON journal_entries
                  FOR EACH ROW EXECUTE FUNCTION guard_entry()""")


def downgrade():
    for trigger, table, function in [
        ("entry_history", "journal_entries", "guard_entry"),
        ("balanced", "journal_entries", "check_balanced"),
        ("open_entry", "postings", "check_open_entry"),
        ("immutable", "postings", None),
        ("immutable", "audit_log", "reject_edit"),
    ]:
        op.execute(f"DROP TRIGGER {trigger} ON {table}")
        if function:
            op.execute(f"DROP FUNCTION {function}()")
