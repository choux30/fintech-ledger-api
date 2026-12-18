# Fintech Ledger API

A double-entry ledger where every entry must balance, retries return the original result, and every ledger change leaves an append-only audit trail.

## Why I built it

I spent 13 years at the IRS examining financial records. If I saw the same payment twice, I needed to know whether someone paid twice or the same payment had been recorded twice. I wanted to build a system where I could answer that question by following a request from the journal to the audit trail.

This is a local portfolio project using synthetic records. It moves no money and makes no claim of regulatory compliance.

## Quick start on a Mac

Start Docker Desktop with Docker Compose v2. Open Terminal in the folder containing this README. If you unzipped the project in Downloads, use `cd ~/Downloads/fintech-ledger-api`.

```sh
docker compose up --build -d --wait
```

Compose starts PostgreSQL 16, applies both migrations and seeds 30 days of activity for a fictional design studio. The setup container should exit successfully. The API listens on the Mac's loopback interface at port 8000. PostgreSQL has no published port.

Open [interactive API docs](http://127.0.0.1:8000/docs). Click **Authorize**, enter just `synthetic-demo-reader`, then try **GET /api/v1/reconciliation**. Expect `net_cents` of 0 and `cache_matches` of true.

### Three reads to try

```sh
API=http://127.0.0.1:8000/api/v1
AUTH='Authorization: Bearer synthetic-demo-reader'
curl -fsS -H "$AUTH" "$API/accounts"
curl -fsS -H "$AUTH" "$API/entries?account_code=1010&limit=3"
curl -fsS -H "$AUTH" "$API/audit?entity_type=entry&limit=3"
```

### Run the five-minute demonstration

With the local API running and no other writers active, run the following command.

```sh
docker compose run --rm --no-deps setup python -m scripts.demo
```

The script creates a temporary writer, posts a $1,250 payment and retries it. It checks that a $50 imbalance leaves the journal and audit counts unchanged. Then it reverses the payment, checks every starting balance, revokes the writer and verifies the audit chain. A successful run leaves two additional journal entries as evidence. [See the walkthrough and observed results](docs/verification.md).

### Run the tests

```sh
docker compose --profile test run --rm --build tests
docker compose exec -T api python -m scripts.verify_audit
```

Tests use a separate PostgreSQL service with temporary storage. They truncate the six application tables in the dedicated **ledger_test** database before each case. Never point the test runner at valuable data. The test fixture verifies the database name before truncation. For a direct Python setup see [development notes](docs/development.md).

Stop the services with `docker compose --profile test down`. This keeps the demo volume. To investigate startup errors, use `docker compose logs db setup api`. Run the quick-start command again after source changes.

## What happens when something goes wrong?

| Failure | Expected behavior | Test in this repository |
|---|---|---|
| A request has unequal totals | 422 with both totals. No partial writes. | [test_unbalanced_entry_persists_nothing](tests/test_posting.py) |
| The database receives unbalanced SQL | Deferred constraint rejects the commit | [test_database_rejects_unbalanced_direct_sql_even_with_two_lines](tests/test_audit.py) |
| A client retries after a timeout | Same 201 and byte-identical response | [test_replay_returns_identical_bytes_and_no_new_rows](tests/test_idempotency.py) |
| Eight requests use the same key at once | One journal entry and one receipt | [test_concurrent_duplicates_post_exactly_once](tests/test_concurrency.py) |
| Two amounts share a key | One succeeds and one gets 409 | [test_competing_bodies_under_one_key_conflict](tests/test_concurrency.py) |
| Two withdrawals compete for the same funds | Only the affordable withdrawal succeeds | [test_only_one_competing_withdrawal_can_spend_cash](tests/test_concurrency.py) |
| An audit insert fails after posting | Entire transaction rolls back. The key is reusable. | [test_failed_audit_insert_rolls_back_everything](tests/test_audit.py) |
| Two writers reverse an entry | One reversal and one 409 | [test_concurrent_reversals_have_one_winner](tests/test_concurrency.py) |
| Someone edits history directly | PostgreSQL blocks updates and deletes | [test_direct_history_edits_are_blocked](tests/test_audit.py) |
| An administrator bypasses the trigger and alters a row | Verification identifies the changed row | [test_tamper_detection_locates_modified_row_without_committing](tests/test_audit.py) |
| The cached balance drifts | Reconciliation reports the mismatched account | [test_reconciliation_detects_cache_drift_without_changing_postings](tests/test_balances.py) |
| A reader tries to write | 403 on all three mutations | [test_reader_can_read_but_cannot_mutate](tests/test_auth.py) |

## Design

```mermaid
flowchart TD
  C["Client"] --> F["FastAPI authentication and validation"]
  F --> R["Read routes"]
  F --> K["Lock actor and retry key"]
  K -->|Replay| X["Return saved response"]
  K -->|New| L["Lock accounts and check balances"]
  L --> T["Write journal, postings, balances, audit and receipt"]
  T -->|Commit once| P[("PostgreSQL")]
  T -->|Failure| B["Rollback"]
  R --> P
```

1. **One transaction.** A successful entry changes the journal, postings, account caches, audit log and retry receipt together. The response is sent after commit. Failed requests leave no receipt.
2. **Two layers of validation.** FastAPI validates inputs and the service explains business errors. PostgreSQL checks amounts, status, uniqueness and references. A deferred trigger checks the entire entry at commit. A second trigger blocks adding lines to a closed entry.
3. **Integer cents.** One entry contains 2 to 500 positive integer amounts in USD. The direction carries the sign. The API rejects fractional amounts, numeric strings, booleans and out-of-range balances.
4. **Balances come from postings.** The account list reads the cache. The balance and reconciliation routes recompute totals and read the cache in one SQL statement. They include originals and their reversals. Ignoring a reversed original would count the correction twice.
5. **Append-only history.** Corrections post a linked, opposite entry. Only the original status changes. Database triggers block edits and deletes on postings and audit rows. The local API role cannot truncate those tables or disable the triggers.

### Sign convention

| Type | Increases with | Decreases with | Sign for trial balance |
|---|---|---|---|
| Asset | Debit | Credit | +1 |
| Expense | Debit | Credit | +1 |
| Liability | Credit | Debit | −1 |
| Equity | Credit | Debit | −1 |
| Revenue | Credit | Debit | −1 |

A debit to Cash and a credit to Sales Revenue each increase that account's normal balance by 125,000 cents. Applying the signs produces a trial balance change of zero. The trial balance compares **ending account balances**, so its debit and credit totals differ from gross transaction volume.

### Concurrency and retries

Every write needs a writer token and an `Idempotency-Key`. Use a new UUID per logical operation. The service hashes the HTTP method, path and canonical validated body. It locks the actor and key with a PostgreSQL transaction advisory lock before looking up the receipt. The composite primary key allows separate actors to reuse a key independently. A different valid request under the same live key gets 409. Concurrent identical callers wait for the winner and reuse the stored result.

A 24-hour window covers delayed retries while limiting how long old keys reserve operations. Replaying an original payment after a reversal returns the initial receipt. Use GET for current status. After expiration, a retry can post again. The same key then replaces its expired record. An owner may periodically run `DELETE FROM idempotency_keys WHERE expires_at <= clock_timestamp()` to remove unused expired receipts. No background cleanup job runs here.

Postings lock account rows with `SELECT ... FOR UPDATE` in ascending UUID order. The service groups all lines for each account and checks its final balance while locked. Assets reject negative balances unless explicitly allowed. Reversals also lock the original and follow the same overdraft rule.

### Audit and access

Every change to a ledger entity has an actor, action, entity ID, request ID, timestamp and before/after snapshots. Look up `X-Request-ID` from the first successful response in the audit route. Retry responses get fresh request IDs without adding history. CLI key changes record name and role without the token or its hash. Internal retry receipts are transaction metadata and do not generate separate audit events.

Each row hashes the previous digest and canonical contents, including its sequence ID. A short, global append lock prevents concurrent writers from forking the chain. This serializes the audit portion of each write. The verifier catches modified rows and broken links. A privileged operator could rewrite the entire chain or truncate its tail. Detecting that requires storing a trusted head outside the database.

The key CLI generates 32 random bytes per private token and stores only a SHA-256 digest. High entropy makes a fast lookup digest suitable here. The well-known demo reader is intentionally public and read-only. The default setup creates no standing writer. Local database passwords are disposable Compose defaults. Use new secrets, TLS and isolated roles for any hosted environment.

## API reference

All paths below start with `/api/v1`. The public health route reports process liveness. Every other data route requires a bearer token. List routes accept `limit` and `offset`.

| Method | Path | Result |
|---|---|---|
| GET | /health | Process status |
| POST | /accounts | Create a USD account |
| GET | /accounts | Account list with cached balances |
| GET | /accounts/{id} | Account and 20 recent postings |
| GET | /accounts/{id}/balance | Derived and cached balance |
| POST | /entries | Post a balanced entry |
| GET | /entries | Filter by account_id, account_code or status |
| GET | /entries/{id} | Entry with ordered lines |
| POST | /entries/{id}/reverse | Linked opposite entry, no body needed |
| GET | /audit | Filter by actor, action, entity_type, entity_id or request_id. Use before_id for the next page. |
| GET | /reconciliation | Trial balance and per-account cache checks |

### Post a payment manually

Use a private shell in the local project directory. The token below is captured in a shell variable. Keep it out of source control. Run the same curl command twice before revoking the key to demonstrate a replay.

```sh
NAME="local-$(uuidgen)"
WRITER=$(docker compose run --rm -T --no-deps setup python -m scripts.create_key writer "$NAME")
KEY=$(uuidgen)
curl -i http://127.0.0.1:8000/api/v1/entries \
  -H "Authorization: Bearer $WRITER" -H "Idempotency-Key: $KEY" \
  -H 'Content-Type: application/json' \
  -d '{"description":"Customer payment for invoice 1042","postings":[
    {"account_code":"1010","direction":"debit","amount_cents":125000},
    {"account_code":"4010","direction":"credit","amount_cents":125000}]}'
```

Revoke the writer when done. The manual payment remains posted until reversed.

```sh
docker compose run --rm --no-deps setup python -m scripts.create_key revoke "$NAME"
unset WRITER NAME KEY
```

Errors use the same envelope. For example, changing the credit above to 120,000 under a fresh key returns HTTP 422.

```json
{"error":{"code":"unbalanced_entry","message":"Debits (125000) do not equal credits (120000).","details":{"debit_total_cents":125000,"credit_total_cents":120000}}}
```

Malformed JSON or a missing retry key returns 400. Bad credentials return 401, insufficient privileges 403, missing entities 404, conflicts 409 and invalid data 422.

## Limits and next steps

This single-node demo uses API keys and one currency. It has no bank connections, customer identities, reporting engine or payment rails. The database owner remains trusted. Matching debits and credits alone cannot prove a payment was authorized or assigned to the right account. A real rollout would need independent audit retention, access reviews, operational controls, monitoring and recovery drills.

Next I would test per-currency balancing, then add pending holds and capture. I would measure lock contention before changing the audit design.
