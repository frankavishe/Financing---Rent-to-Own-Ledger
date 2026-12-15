# Tasks: Payments Intake (Mocked Mobile Money + Control Numbers)

**Input**: Design documents from `specs/003-payments-intake/`
**Prerequisites**: plan.md, spec.md, research.md, data-model.md, contracts/api.md, quickstart.md

**Tests**: Included. Constitution IV requires tests first for intake, idempotency and DB-level
guarantees.

## Format: `[ID] [P?] [Story] Description`

---

## Phase 1: Setup

- [X] T001 Confirm the Phase 002 baseline is green: DB up, `uv run pytest` in `backend/`, `npm test` in `frontend/`. There are no new dependencies.
- [X] T002 [P] Add settings to `backend/app/core/config.py`:
  - `app_env` (default `development`)
  - `mock_provider_secret` (min length 16)
  - `payment_simulator_enabled` (default True)
  - the property `simulator_enabled`, which is the flag AND `app_env != "production"`

  Document `APP_ENV`, `MOCK_PROVIDER_SECRET` and `PAYMENT_SIMULATOR_ENABLED` in `.env.example`, and make sure the test env provides a secret.

## Phase 2: Foundational (Blocking Prerequisites)

- [X] T003 Write migration `backend/alembic/versions/0003_payments.py` (revises `0002_ledger`) per data-model.md:
  - the tables `control_numbers`, `payment_events` and `suspense_allocations`, with their constraints and indexes
  - the partial unique index on the active tenant
  - the `control_numbers_guard()` trigger, plus `forbid_mutation()` row and TRUNCATE triggers on events and allocations
  - recreate `ck_journal_entries_source_type` with `mobile_money_receipt` and `suspense_allocation`
  - seed account `2900` Unallocated receipts (liability)
  - a full downgrade
- [X] T004 [P] Write the pure domain module `backend/app/domain/payments.py`:
  - `luhn_check_digit`, `generate_control_number` (`9` + 10 digits from `secrets` + Luhn), `normalize_control_number`, `is_valid_control_number`
  - `mask_msisdn` (uses `normalize_tz_phone`; returns `unknown` on failure)
  - the frozen dataclass `InboundPayment`, the `InvalidPayment` exception and the `Outcome` StrEnum

  Also add `MOBILE_MONEY_RECEIPT` and `SUSPENSE_ALLOCATION` to `SourceType` in `backend/app/domain/ledger.py`.
- [X] T005 [P] Write the SQLAlchemy models `ControlNumber`, `PaymentEvent` and `SuspenseAllocation` in `backend/app/models/payments.py`, and export them from `backend/app/models/__init__.py`
- [X] T006 [P] Write the adapter package `backend/app/adapters/payments/`:
  - `base.py`: the `PaymentProvider` Protocol (`name`, `verify(raw, headers)`, `parse(raw) -> InboundPayment`)
  - `mock.py`: `MockMobileMoneyProvider` (HMAC-SHA256 over the raw body, header `X-Mock-Signature`, `compare_digest`, a `sign(raw)` helper, strict parsing that raises `InvalidPayment`, and masking of the MSISDN)
  - `__init__.py`: `get_provider("mock")`
- [X] T007 [P] Write the Pydantic schemas in `backend/app/schemas/payments.py`, reusing `Money` from `app/schemas/ledger.py`: `IssueControlNumberIn`, `ControlNumberOut`, `PaymentEventOut`, `PaymentEventPage`, `IngestResult`, `AllocateIn`, `SimulateIn` (StrictInt amount)
- [X] T008 Add test helpers to `backend/tests/conftest.py`: `make_tenant(db, phone)`, `signed_webhook(client, payload, secret=…)` and `mock_payload(**overrides)`

**Checkpoint**: The schema migrates, and the domain, adapter and models import cleanly.

## Phase 3: User Story 1 – A tenant's payment lands in the ledger (P1) 🎯 MVP

**Goal**: Issue control numbers. Verified, idempotent, matched receipts post D 1100 / C tenant receipts.
**Independent Test**: Quickstart scenarios 2–4.

- [X] T009 [P] [US1] Unit tests in `backend/tests/unit/test_payments_rules.py`:
  - known Luhn vectors
  - generated numbers are 12 digits, start with `9` and validate
  - a single-digit typo fails validation
  - normalize strips spaces and dashes
  - mask: `255712345123` → `+255 7•• ••• 123`; garbage → `unknown`
  - mock adapter: the right signature verifies; a wrong, missing or one-byte-altered one fails
  - parse: float, bool, string, 0, negative and over-max amounts, a non-TZS currency and a missing reference each raise `InvalidPayment` with the txn id kept; a missing txn id raises with `provider_txn_id=None`
- [X] T010 [P] [US1] Integration tests in `backend/tests/integration/test_payments_api.py` (issue and ingest):
  - an admin issues for a tenant → 201 and a receipts account exists with a 0 balance; issuing again → 200 with the same number
  - unknown phone → 404; non-tenant → 422; a tenant calling it → 403
  - a matched webhook → 200 `matched`, with the entry lines D 1100 / C receipts, the source `mobile_money_receipt` / `mock:<txn>` and actor `system`
  - bad or missing signature → 401, with no event and no entry
  - malformed JSON or a missing txn id → 400
  - the same webhook 10 times → exactly one entry and one event, with `duplicate` true after the first (SC-001)
  - a replay with a different amount → `mismatch: true`, no new entry, and an audit row `payments.duplicate_mismatch`
  - an invalid amount with a valid signature → `rejected`, the event is stored, no entry, and a replay → duplicate
  - audit rows `payments.control_number_issued` and `payments.received` are written
- [X] T011 [US1] Implement in `backend/app/services/payments.py`:
  - `ensure_receipts_account(db, user, actor)`, which uses `ledger_service.get_account_by_code` / `create_account` with the code `2100-<hex12>`
  - `issue_control_number(db, *, tenant, actor_type, actor_id) -> (ControlNumber, created)`, which checks the tenant role, retries on a collision and writes an audit row
- [X] T012 [US1] Implement `ingest(db, provider, raw_body, headers) -> IngestResult` in `backend/app/services/payments.py`:
  - verify the signature: failure writes the audit row `signature_rejected`, commits and raises `InvalidSignatureError`
  - parse
  - dedupe by (provider, txn_id), detecting a mismatch
  - match an active control number
  - `post_entry` (D 1100 / C receipts or 2900)
  - insert the event in a savepoint; an IntegrityError is treated as a duplicate
  - write the audit row and commit

  No phone numbers go in logs.
- [X] T013 [US1] Implement `POST /payments/webhooks/mock` (reads the raw body) and `POST /payments/control-numbers` in `backend/app/api/payments.py`, and register the router in `backend/app/main.py`

**Checkpoint**: A signed webhook posts to the ledger exactly once.

## Phase 4: User Story 2 – Unmatched payments go to suspense; admins allocate (P1)

**Goal**: Unknown, mistyped and inactive references → D 1100 / C 2900. A one-time allocation → D 2900 / C receipts.
**Independent Test**: Quickstart scenario 5.

- [X] T014 [P] [US2] DB integration tests in `backend/tests/integration/test_payments_db.py` (raw SQL):
  - UPDATE, DELETE and TRUNCATE on `payment_events` and `suspense_allocations` raise `is append-only`
  - `control_numbers`: DELETE raises, changing `number` or `tenant_user_id` raises, and toggling `is_active` succeeds
  - a second active number for the same tenant violates the unique index
  - the outcome/entry consistency checks hold
  - `journal_entries` accepts the new source types and still rejects unknown ones
  - a second allocation row for the same event violates its unique constraint
- [X] T015 [P] [US2] API tests in `backend/tests/integration/test_payments_api.py`:
  - unknown number, Luhn-invalid number and deactivated number each → `suspense`, with D 1100 / C 2900
  - allocate → 201 `allocated`, with D 2900 / C receipts, source `suspense_allocation` / `alloc:<id>` and the actor recorded
  - allocating again → 409
  - allocating a matched event → 409; an unknown event → 404; a non-tenant target → 422
  - allocating to a tenant with no receipts account creates one
  - a concurrent double allocation on two real connections → exactly one succeeds (SC-006)
  - the trial balance stays balanced, and the 1100 balance equals the sum of valid payments (SC-004)
  - the audit row `payments.suspense_allocated` is written
- [X] T016 [US2] Implement `allocate_suspense(db, *, event_id, tenant, note, actor_type, actor_id)` in `backend/app/services/payments.py`. Its errors are `PaymentNotFoundError`, `NotInSuspenseError` and `AlreadyAllocatedError`, and a race on the unique constraint maps to `AlreadyAllocatedError`. Also implement `list_events(db, status, limit, offset)`, which derives `allocated`.
- [X] T017 [US2] Implement `GET /payments/events` and `POST /payments/events/{id}/allocate` in `backend/app/api/payments.py`

## Phase 5: User Story 3 – Tenant sees how to pay and their receipts (P2)

**Goal**: A tenant `/payments` page.
**Independent Test**: Quickstart scenario 6.

- [X] T018 [P] [US3] API tests:
  - `GET /payments/control-numbers/me` → 200 for the owner, 404 when not issued
  - `GET /payments/receipts/me` lists matched and allocated receipts for the caller only; an unallocated suspense receipt is hidden from everyone; after allocation it is visible to the allocated tenant
  - a tenant gets 403 on events, allocate and simulate
- [X] T019 [US3] Implement `my_control_number` and `my_receipts` in the service, and the `GET /payments/control-numbers/me` and `GET /payments/receipts/me` endpoints
- [X] T020 [P] [US3] Add the server-only typed wrappers and types in `frontend/src/lib/payments.ts` and `frontend/src/lib/payments-types.ts`, following the `lib/ledger.ts` pattern; 404 → null
- [X] T021 [US3] Build the `ControlNumberCard` component (the number grouped in fours, a "how to pay" list, and a "not issued yet" state) with a `ControlNumberCard.test.tsx` render test. Build `frontend/src/app/payments/page.tsx`, a receipts table with TZS and Dar es Salaam times.
- [X] T022 [US3] Add `/payments/:path*` to the `frontend/src/proxy.ts` matcher. Add links on `frontend/src/app/dashboard/page.tsx` to Payments (everyone) and the Payments desk (platform_admin).

## Phase 6: User Story 4 – Admin payments desk and simulator (P2)

**Goal**: `/admin/payments` with issue, list/filter, allocate and simulate.
**Independent Test**: Quickstart scenarios 2, 3, 5 and 8.

- [X] T023 [P] [US4] API tests for `POST /payments/simulate`:
  - matched and suspense outcomes go through the webhook path, with the same events and entries
  - the same `transaction_id` twice → duplicate
  - when disabled (by overriding settings with `app_env=production`) → 404, and `GET /payments/events` reports `simulator_enabled: false`
  - a float amount → 422
- [X] T024 [US4] Implement `simulate(db, *, control_number, amount, txn_id|None)` in the service (builds the body and signs it with the adapter) and `POST /payments/simulate` in the API
- [X] T025 [US4] Write the server actions `issueControlNumberAction`, `simulatePaymentAction` and `allocatePaymentAction` in `frontend/src/app/admin/payments/actions.ts`, using the same error mapping and revalidation as `admin/ledger/actions.ts`
- [X] T026 [US4] Build the client components `IssueForm`, `SimulateForm` (amount via `parseTzsInput`; submit disabled until the number and amount are valid; `SimulateForm.test.tsx`), `AllocateForm` and `EventsTable` (a status filter via the `?status=` search param) in `frontend/src/components/payments/`
- [X] T027 [US4] Build the page `frontend/src/app/admin/payments/page.tsx`: forbidden for non-admins; the simulator form hidden when the `simulator_enabled` field of the `GET /payments/events` response is false (add that field to `PaymentEventPage` in T007/T017; covered by a T023 assertion)

## Phase 7: User Story 5 – Operator commands (P3)

**Goal**: `issue-control-number` and `simulate-payment` CLI commands.
**Independent Test**: Quickstart scenario 7.

- [X] T028 [P] [US5] CLI tests in `backend/tests/integration/test_cli.py`:
  - issue prints the number and not the phone; issuing again prints `already issued`
  - an unknown phone or non-tenant → exit 1
  - simulate → 0 and prints the outcome and entry number; the same `--txn-id` → duplicate
  - the simulator disabled → 1
  - audit `actor_type=operator`
- [X] T029 [US5] Implement the `issue-control-number` and `simulate-payment` subcommands in `backend/app/cli.py`, and update the module docstring

## Phase 8: Polish & Cross-Cutting Concerns

- [X] T030 [P] Privacy test (SC-007) in `test_payments_api.py`: after issue, ingest, mismatch, signature reject and allocate, no `audit_log.details`, `payment_events` column or captured log record (`caplog`) contains the tenant's or payer's phone digits
- [X] T031 [P] Update the `README.md` phase table (003 → done), add a payments section with the CLI commands, and add the new env vars
- [X] T032 Run every check: backend `uv run ruff check .`, `uv run pytest` and alembic downgrade 0002 / upgrade; frontend `npm run lint`, `npm run typecheck`, `npm test` and `npm run build`. Fix any failures.
- [X] T033 Run quickstart scenarios 1–10 against the running stack

## Dependencies & Execution Order

- T001–T002 → Foundational (T003–T008) → US1 → US2 (reuses ingest) → US3 → US4 (reuses the US3 frontend lib) → US5 → Polish.
- Within each story, tests come first (they should fail), then the implementation.

## Parallel Examples

- Foundational: T004, T005, T006 and T007 touch different files.
- US1: T009 and T010 can start together. US3: T020 can run alongside T018/T019.

## Implementation Strategy

MVP = Phases 1–4 (US1 + US2: every payment is recorded). Stop after Phase 8 for owner review and commit.
