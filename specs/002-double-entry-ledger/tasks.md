# Tasks: Immutable Double-Entry Ledger

**Input**: Design documents from `specs/002-double-entry-ledger/`
**Prerequisites**: plan.md, spec.md, research.md, data-model.md, contracts/api.md, quickstart.md

**Tests**: Included. Constitution IV requires tests first for ledger posting and DB-level
guarantees.

## Format: `[ID] [P?] [Story] Description`

---

## Phase 1: Setup

- [X] T001 Confirm the Phase 001 baseline is green: DB up, `uv run pytest` in `backend/`, `npm test` in `frontend/`. There are no new dependencies.

## Phase 2: Foundational (Blocking Prerequisites)

- [X] T002 Write migration `backend/alembic/versions/0002_ledger.py` (revises `0001_users_audit`), creating:
  - the tables `ledger_accounts`, `journal_entries` and `postings`, with their constraints and indexes per data-model.md
  - the functions `check_entry_balanced(uuid)` and `ledger_accounts_guard()`
  - the deferred constraint triggers `journal_entries_balanced` and `postings_balanced`
  - `forbid_mutation()` row and TRUNCATE triggers on entries and postings, plus a TRUNCATE trigger on accounts
  - the seed accounts `1100` and `3000`
  - a full downgrade
- [X] T003 [P] Implement the pure rules in `backend/app/domain/ledger.py`:
  - `AccountType` and `Side` StrEnums
  - `DEBIT_NORMAL`
  - `signed_balance(type, debits, credits)`
  - `Line` dataclass
  - `validate_lines(lines)`, which raises `LedgerRuleError` for fewer than 2 or more than 50 lines, a non-int or out-of-range amount, or unbalanced lines, with the message `Debits (x) must equal credits (y)`
  - `mirror(lines)`
  - `CURRENCY = "TZS"` and `MAX_AMOUNT`
- [X] T004 [P] Create the SQLAlchemy models `LedgerAccount`, `JournalEntry` (with a `postings` relationship ordered by id) and `Posting` in `backend/app/models/ledger.py`, and export them from `backend/app/models/__init__.py`
- [X] T005 [P] Create the Pydantic schemas in `backend/app/schemas/ledger.py`: `Money`, `AccountIn`, `AccountOut`, `LineIn` (StrictInt amount), `EntryIn`, `PostingOut`, `EntryOut`, `EntryPage`, `ReverseIn`, `StatementLine`, `StatementOut`, `TrialBalanceRow`, `TrialBalanceOut`
- [X] T006 Add test helpers to `backend/tests/conftest.py`: `make_user(db, roles, phone)`, `admin_headers(client, db)` and `create_account(client, headers, code, type, owner)`

## Phase 3: User Story 1 – Admin records a balanced adjusting entry (P1) 🎯 MVP

**Goal**: An admin creates accounts and posts balanced, idempotent entries, and sees balances and the trial balance.
**Independent Test**: Quickstart scenarios 2–3.

- [X] T007 [P] [US1] Unit tests in `backend/tests/unit/test_ledger_rules.py`:
  - balanced lines pass
  - unbalanced lines fail with the right message
  - 1 line and 51 lines fail
  - 0, negative, float, bool and over-max amounts fail
  - `signed_balance` is correct for each type
  - `mirror` swaps the sides
- [X] T008 [P] [US1] Integration tests in `backend/tests/integration/test_ledger_api.py` (accounts and posting):
  - a tenant gets 403 on `POST /ledger/accounts` and `POST /ledger/entries`, and there's 401 without a token
  - an admin creates an account → 201 with a balance of `{0,"TZS"}`; a duplicate code → 409; an unknown owner → 422
  - post → 201 with `entry_no`; the balances of the debit and credit accounts update with the correct sign
  - unbalanced → 422 and nothing persists
  - a float amount → 422
  - an inactive or unknown account → 422
  - an identical replay → 200 with the same id; a different payload with the same reference → 409
  - the trial balance is balanced
  - the audit rows `ledger.account_created` and `ledger.entry_posted` are written and contain no phone numbers
  - every money field has `currency`
- [X] T009 [US1] Implement `create_account` (audited) in `backend/app/services/ledger.py`. Its errors are `DuplicateAccountCodeError` and `OwnerNotFoundError`.
- [X] T010 [US1] Implement `post_entry(db, *, lines, description, source_type, source_ref, actor_type, actor_id) -> tuple[JournalEntry, bool]` in `backend/app/services/ledger.py`. It:
  - runs `validate_lines` and checks that the accounts are active
  - looks up the idempotency key, returning a replay or raising `IdempotencyConflictError`
  - sets the balance constraints DEFERRED, inserts in a savepoint, flushes, then sets them IMMEDIATE
  - writes the audit row and commits
- [X] T011 [US1] Implement the query helpers `get_account`, `list_accounts(owner_id|None)`, `balances_for(account_ids)`, `get_entry`, `list_entries`, `reversed_by_map` and `trial_balance` in `backend/app/services/ledger.py`
- [X] T012 [US1] Implement `GET/POST /ledger/accounts`, `GET /ledger/entries`, `GET /ledger/entries/{id}`, `POST /ledger/entries` (201 on create, 200 on replay) and `GET /ledger/trial-balance` in `backend/app/api/ledger.py`, and register the router in `backend/app/main.py`
- [X] T013 [P] [US1] Write the frontend money helpers `formatTzs`, `parseTzsInput` and `formatDarTime` with unit tests, in `frontend/src/lib/money.ts` and `frontend/src/lib/money.test.ts`
- [X] T014 [P] [US1] Write the server-only typed ledger API wrapper and its types in `frontend/src/lib/ledger.ts`
- [X] T015 [US1] Write the server actions `createAccountAction` and `postEntryAction` in `frontend/src/app/admin/ledger/actions.ts`. They map errors with `errorMessage` and call `refresh`/`revalidatePath` on success.
- [X] T016 [US1] Build the client components `AccountForm` and `EntryForm` in `frontend/src/components/ledger/`. `EntryForm` has dynamic lines (account select, side, amount), live debit and credit totals, and a submit button disabled while unbalanced. Add a render test in `EntryForm.test.tsx`.
- [X] T017 [US1] Build the admin page `frontend/src/app/admin/ledger/page.tsx`. It shows a forbidden message for non-admins and has the trial balance, the create-account form, the post-entry form and recent entries.

**Checkpoint**: An admin can create accounts and post entries end to end.

## Phase 4: User Story 2 – History cannot be edited; mistakes are reversed (P1)

**Goal**: DB-level immutability and balance, plus reversals.
**Independent Test**: Quickstart scenarios 4–5.

- [X] T018 [P] [US2] DB integration tests in `backend/tests/integration/test_ledger_db.py`, using raw SQL on the test connection:
  - unbalanced, single-posting and no-posting entries are rejected once `SET CONSTRAINTS ALL IMMEDIATE` runs
  - a real COMMIT on a separate engine connection fails for an unbalanced entry, and nothing persists
  - UPDATE, DELETE and TRUNCATE on journal_entries and postings raise `is append-only`
  - an account code, type or owner change raises; a name or is_active change succeeds; DELETE raises
  - a non-TZS currency and an amount ≤ 0 violate their checks
- [X] T019 [P] [US2] Reversal API tests in `backend/tests/integration/test_ledger_api.py`:
  - reverse → 201 with mirrored lines, `reverses_entry_id` set and the balances back to 0
  - the original's `reversed_by_entry_id` is set
  - reversing again → 409
  - reversing the reversal → 409
  - an unknown id → 404
  - a tenant gets 403
  - an audit row `ledger.entry_reversed` is written
- [X] T020 [US2] Implement `reverse_entry(db, *, entry_id, reason, actor_type, actor_id)` in `backend/app/services/ledger.py`. Its errors are `EntryNotFoundError`, `AlreadyReversedError` and `CannotReverseReversalError`.
- [X] T021 [US2] Implement `POST /ledger/entries/{id}/reverse` in `backend/app/api/ledger.py`
- [X] T022 [US2] Add `reverseEntryAction` and a `ReverseButton` client component (reason input). Show reversed and reversal badges in the recent entries list on `/admin/ledger`.

## Phase 5: User Story 3 – Owners see their own balances and statements (P2)

**Goal**: Owner-scoped account list and statement.
**Independent Test**: Quickstart scenario 6.

- [X] T023 [P] [US3] Integration tests in `backend/tests/integration/test_ledger_api.py`:
  - a tenant lists only their own accounts
  - the statement shows the lines newest first with correct running balances, and pagination works
  - another tenant gets 404 on the account
  - a tenant gets 403 on entries and the trial balance
- [X] T024 [US3] Implement `account_statement(db, account, limit, offset)` with a window-function running balance in `backend/app/services/ledger.py`, and `GET /ledger/accounts/{id}` in `backend/app/api/ledger.py`
- [X] T025 [US3] Build the pages `frontend/src/app/ledger/page.tsx` (my accounts) and `frontend/src/app/ledger/accounts/[id]/page.tsx` (statement with Dar es Salaam times and not-found handling)
- [X] T026 [US3] Add links to `/ledger` (everyone) and `/admin/ledger` (platform_admin) on `frontend/src/app/dashboard/page.tsx`, and extend the `frontend/src/proxy.ts` matcher to cover `/ledger/:path*` and `/admin/:path*`

## Phase 6: User Story 4 – Operator CLI (P3)

**Goal**: Create, post and reverse from the command line.
**Independent Test**: Quickstart scenario 7.

- [X] T027 [P] [US4] CLI tests in `backend/tests/integration/test_cli.py`:
  - create-account with an owner phone, and the phone is not echoed
  - post-entry balanced → 0
  - post-entry unbalanced → 1
  - a bad `--line` format → 1
  - an unknown code → 1
  - reverse-entry → 0, and again → 1
  - audit rows have `actor_type=operator`
- [X] T028 [US4] Implement the `create-account`, `post-entry` and `reverse-entry` subcommands in `backend/app/cli.py`, and update the module docstring

## Phase 7: Polish & Cross-Cutting Concerns

- [X] T029 [P] Update the root `README.md` with a ledger section and the CLI commands
- [X] T030 Run every check: backend `uv run ruff check .`, `uv run pytest` and alembic downgrade/upgrade; frontend `npm run lint`, `npm run typecheck`, `npm test` and `npm run build`. Fix any failures.
- [X] T031 Run quickstart scenarios 1–8 against the running stack

## Dependencies & Execution Order

- T001 → Foundational (T002–T006) → US1 → US2 (reuses the US1 service and page) → US3 → US4 → Polish.
- Within each story, tests come first (they should fail), then the implementation.

## Parallel Examples

- Foundational: T003, T004 and T005 touch different files.
- US1: T007, T008, T013 and T014 can start together.

## Implementation Strategy

MVP = Phases 1–3. Stop at the end of Phase 7 so the owner can review and commit.
