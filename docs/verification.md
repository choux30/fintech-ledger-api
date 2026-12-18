# Verification record and five-minute walkthrough

**Local run on December 18, 2026** · Python 3.12.16 · PostgreSQL 16.2 · FastAPI 0.141.1 · SQLAlchemy 2.1.10 · pytest 9.2.0

| Check | Observation |
|---|---|
| Fresh installation of the project and test dependencies | pip reported no broken requirements |
| Alembic | Upgraded two fresh databases, exercised downgrade and upgrade, and checked for schema drift |
| Automated tests | 60 passed in 12.52 seconds, including parameterized cases |
| Ruff | Lint passed and 37 Python files passed the format check |
| Runtime privileges | Uvicorn served the API as the limited PostgreSQL role. The owner ran setup and key administration. |
| Seed and restart | Repeated seed calls added no records |
| End-to-end HTTP demo | Completed twice on the same ledger. Each run restored all six starting balances. |
| Deployment | No public environment. The YAML files were parsed locally. Docker builds, Compose startup and hosted GitHub Actions still need to run. |

## Demonstration

Start the stack using the README. With the local API running, use the following command in a separate terminal.

```sh
docker compose run --rm --no-deps setup python -m scripts.demo
```

The sample ledger is a fictional design studio in November 2026. Posting dates reflect the sample month. Audit timestamps reflect actual insertions. The following numbers come from the first run on a fresh database. They change if you post additional entries.

| Time | What to show | Expected evidence |
|---|---|---|
| 0:00 | GET accounts | Cash starts at 1,406,375 cents. Sales Revenue starts at 336,375. |
| 0:40 | Post the invoice payment | Debit Cash 125,000 and credit Sales Revenue 125,000. New balances are 1,531,375 and 461,375. |
| 1:20 | Retry using the same key | Same entry ID. The journal still has 31 entries. |
| 2:00 | Try a 120,000 credit against a 125,000 debit | HTTP 422. The journal stays at 31 entries and the audit log stays at 101 rows. |
| 2:40 | Reverse the successful payment | Two journal records remain linked. The original status is reversed. Starting balances return. |
| 3:30 | GET reconciliation | Debits and credits are each 1,586,375 cents. Net is 0. All six caches match. |
| 4:00 | Verify the chain | 106 rows pass after the temporary writer is revoked. A second successful run brings the total to 115. |
| 4:30 | Show the concurrency and audit tests | Eight identical concurrent requests create one entry. A simulated audit failure rolls back every write. |

The first run produced entry `67b66411-6463-477d-9c6a-9a53587574a9`. Local IDs, actors and hashes will differ. After the second run, the observed chain head was `3843fd04db8514c0455f41ca6c0028c89f790b72b695a768ad44c23849fdfc28`. This is a record of the test run, not an expected constant.

## Show the tamper test in isolation

```sh
docker compose --profile test run --rm --build tests python -m pytest -p no:cacheprovider -v tests/test_audit.py -k tamper
```

This test temporarily disables the update trigger inside a transaction on the disposable test database. It changes the actor on row 3, checks that verification flags row 3 and rolls back the edit and the trigger change. No demo history is modified. The complete suite also checks that ordinary edits fail while triggers are active.

Verification checks the chain and reconciliation separately. A ledger can balance even when the wrong account was used. A valid hash chain alone cannot establish that all real-world events were recorded.
