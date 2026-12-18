# Direct Python development

Use Python 3.12, PostgreSQL 16 and two fresh databases. The following commands assume a local PostgreSQL server with a role authorized to create databases and connect through the default local socket. If your server requires passwords, set the two environment variables to your own SQLAlchemy connection URLs outside source control. The driver prefix is `postgresql+psycopg://`.

```sh
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install '.[test]'
createdb ledger
createdb ledger_test
export DATABASE_URL=postgresql+psycopg:///ledger
export TEST_DATABASE_URL=postgresql+psycopg:///ledger_test
python -m alembic upgrade head
python -m alembic check
python -m scripts.seed
python -m pytest -q
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

The direct setup above uses your development role. Compose provides a separate, limited HTTP role by running `scripts/local_role.py` once per startup. That script contains a fixed local password and belongs only in a disposable local environment.

In a second terminal in the project directory, activate the same virtual environment and export DATABASE_URL again. Then use the following commands.

```sh
source .venv/bin/activate
export DATABASE_URL=postgresql+psycopg:///ledger
python -m scripts.demo
python -m scripts.verify_audit
ruff check .
ruff format --check .
```

The demo expects the API and its key CLI to share the same demo database. It always attempts to revoke the temporary writer on exit. If interrupted forcibly, list active writer names as the database owner and revoke any orphaned demo writer with `python -m scripts.create_key revoke NAME`. The command `python -m scripts.create_key reader NAME` issues a new reader. Replace reader with writer for a private writer. Each generated token is printed once. Names are unique across active and revoked keys.

## Test isolation

The suite uses a dedicated database called ledger_test. It applies Alembic migrations, truncates all six application tables between cases and checks the trial balance, cached balances and audit chain after each scenario. A single test run controls the database. Do not run independent pytest processes on the same database at once. The concurrency cases synchronize multiple HTTP requests within a single test.

## Before any hosted release

Use a separate synthetic database and new credentials. Keep owner credentials outside the HTTP process. Grant only required runtime privileges, using the local role script as a reference for grants. Use TLS, rate limits and a secret store. Keep public access read-only. Review the API documentation and audit output for sensitive fields before allowing visitors. Never put real personal or financial information in demo descriptions. Configure backups, verify restoration and retain a trusted audit head outside the database before relying on tamper evidence.
