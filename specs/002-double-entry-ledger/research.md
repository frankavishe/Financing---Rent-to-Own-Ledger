# Research: Immutable Double-Entry Ledger

## Posting representation
- **Decision**: Each posting has `side` (`'D'|'C'`) and `amount BIGINT CHECK (amount > 0)`.
- **Rationale**: This mirrors accounting language. The UI and statement show debit and credit
  columns directly, and a zero or negative line is impossible by construction.
- **Alternatives**: a signed amount (fewer columns, but sign conventions leak into every query
  and display).

## Balance enforcement in the DB
- **Decision**: The plpgsql function `check_entry_balanced(entry uuid)` raises
  `journal entry % is unbalanced` (SQLSTATE `23514` check_violation) unless the entry has at least
  two postings and Σ(D) = Σ(C). It is called from two `CONSTRAINT TRIGGER ... DEFERRABLE INITIALLY
  DEFERRED FOR EACH ROW` triggers:
  - `postings_balanced`: AFTER INSERT ON postings, checks NEW.entry_id
  - `journal_entries_balanced`: AFTER INSERT ON journal_entries, checks NEW.id, which catches
    entries with no postings
- **Rationale**: The checks are deferred because an entry's lines are inserted one by one. They
  are checked at COMMIT, or earlier when the constraints are set IMMEDIATE. This satisfies
  Constitution I: "enforced in PostgreSQL (constraint or deferred trigger)".
- **Alternatives**: posting via a stored procedure taking an array (callers could bypass it with
  plain INSERTs); a statement-level trigger with transition tables (cannot be deferred).

## Surfacing DB rejections inside the request and in tests
- **Decision**: `post_entry` runs `SET CONSTRAINTS postings_balanced, journal_entries_balanced
  DEFERRED` first, inserts the entry and its postings, flushes, then runs `SET CONSTRAINTS ...
  IMMEDIATE`. That fires the pending checks before commit.
- **Rationale**: Test sessions never really commit, because the outer transaction is rolled back
  (see 001 research), so a check that only fires at COMMIT would never be exercised. Setting
  DEFERRED explicitly first matters: once a transaction has set IMMEDIATE, later inserts would
  otherwise be checked after the first line and fail. In production this also gives a clean
  error before commit.
- **Proof of the real path**: one integration test opens its own connection, inserts an
  unbalanced entry with plain SQL and calls `COMMIT`. The commit fails, so nothing persists and
  there is nothing to clean up.

## Append-only
- **Decision**: Reuse `forbid_mutation()` from 0001. Add `BEFORE UPDATE OR DELETE` row triggers
  and `BEFORE TRUNCATE` statement triggers on `journal_entries` and `postings`.
- **Accounts**: they are not fully append-only. Renaming and deactivating stay possible for
  later admin tooling. The trigger `ledger_accounts_guard` (BEFORE UPDATE OR DELETE) raises
  `ledger_accounts.<col> is immutable` when code, type, currency or owner_user_id change, and
  `ledger_accounts rows cannot be deleted` on DELETE. TRUNCATE is blocked through
  `forbid_mutation()`. Foreign keys from postings also block deletes.

## Idempotency
- **Decision**: `UNIQUE (source_type, source_ref)` on `journal_entries`. Before inserting, the
  service looks up an existing entry by the key:
  - If one exists and its normalized payload matches (description plus the sorted list of
    (account_id, side, amount)), the existing entry is returned. The API answers 200 instead
    of 201.
  - Otherwise `IdempotencyConflictError` is raised (409).
  - A concurrent race on the unique constraint (IntegrityError inside a savepoint) is
    resolved by the same lookup.
- **Rationale**: Constitution III requires idempotent ingestion on the provider reference. Phase
  003's webhooks will use `source_type='payment'` with the provider transaction id.

## Reversals
- **Decision**: A reversal is a new entry with `source_type='reversal'`,
  `source_ref='reversal-of-<entry_no>'` and `reverses_entry_id = original.id`, where
  `reverses_entry_id` is UNIQUE. Its lines are the original's with D and C swapped. Reversal
  entries cannot be reversed: the service checks this, and the API returns 409.
- **Rationale**: The UNIQUE constraint guarantees at most one reversal even under concurrency.

## Entry number
- **Decision**: `entry_no BIGINT GENERATED ALWAYS AS IDENTITY`, unique, used by humans and the CLI.
  Gaps are possible when a transaction rolls back. This is acceptable and documented. The
  number is a reference, not a gap-free legal series.

## Balances and statements
- **Decision**: The raw balance is Σ(D) − Σ(C) per account. The displayed balance is that figure
  for debit-normal types (asset, expense) and its negation for credit-normal types (liability,
  equity, income). Statements are ordered by `(posted_at, entry_no, posting id)`, with a running
  balance computed by a window function `SUM(...) OVER (ORDER BY ...)`. Pagination uses
  `limit` and `offset`, newest first, and the running balance is correct per row regardless of
  the page.
- **Trial balance**: per-account Σ(D) and Σ(C), plus grand totals and `balanced = total_debits ==
  total_credits`.

## Money in the API
- **Decision**: The input `amount` is a Pydantic `StrictInt` with `gt=0` and `le=9_000_000_000_000_000`.
  Output money is always the object `{"amount": <int>, "currency": "TZS"}`.
- **Rationale**: StrictInt rejects `1500.0` and `"1500"`, so floats never slip in. JSON numbers
  are exact for integers up to 2^53 in JavaScript. 9e15 sits just under that (≈9.007e15), and no
  realistic TZS figure gets close.

## Frontend money handling
- **Decision**:
  - `parseTzsInput` strips spaces and thousands commas, requires `^\d+$`, and returns
    `number | null`, rejecting decimals, negatives and anything above `Number.MAX_SAFE_INTEGER`.
  - `formatTzs` uses `Intl.NumberFormat("en-TZ")` with integer grouping and the prefix `TZS`.
  - `formatDarTime` uses `Intl.DateTimeFormat` with `timeZone: "Africa/Dar_es_Salaam"`.

## Authorization model
- **Decision**:
  - Writes, entry lists and the trial balance require `platform_admin`.
  - `GET /ledger/accounts` returns every account for admins and only owned accounts for others.
  - `GET /ledger/accounts/{id}` returns 404 when the caller is neither the owner nor an admin.
    This hides whether the account exists.
