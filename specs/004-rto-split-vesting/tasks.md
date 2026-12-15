# Tasks: Rent-to-Own Split and Equity Vesting

**Input**: Design documents from `specs/004-rto-split-vesting/`
**Prerequisites**: plan.md, spec.md, research.md, data-model.md, contracts/api.md, quickstart.md

**Tests**: Included. Constitution IV requires tests first for splitting, vesting, idempotency and
DB-level guarantees.

## Format: `[ID] [P?] [Story] Description`

---

## Phase 1: Setup

- [ ] T001 Confirm the Phase 003 baseline is green: the DB is up, `uv run pytest` and `uv run ruff check .` pass in `backend/`, and `npm test` passes in `frontend/`. There are no new dependencies and no new env vars.

## Phase 2: Foundational (Blocking Prerequisites)

- [ ] T002 Add a keyword `commit: bool = True` to `post_entry` in `backend/app/services/ledger.py` (research R1). With `False` it flushes and records audit but does not commit. Add a test in `backend/tests/integration/test_ledger_db.py` showing that `commit=False` followed by `db.rollback()` leaves no entry.
- [ ] T003 Switch `_post_receipt` and `allocate_suspense` in `backend/app/services/payments.py` to `post_entry(commit=False)`, so that each function's single final `db.commit()` covers the receipt, the event or allocation, and the audit rows. All 001–003 tests must still pass.
- [ ] T004 Write the migration `backend/alembic/versions/0004_rto.py` (revises `0003_payments`) per data-model.md:
  - `rto_agreements`: CHECKs, the partial unique index `uq_rto_agreements_active_tenant`, a landlord index, and the `rto_agreements_guard()` trigger (only `is_active` may change, DELETE is blocked) plus a TRUNCATE `forbid_mutation()` trigger
  - `rto_splits`: CHECKs, UNIQUE on `payment_event_id` and `journal_entry_id`, an index on (agreement_id, created_at), and `forbid_mutation()` row and TRUNCATE triggers
  - recreate `ck_journal_entries_source_type` with `rto_split`
  - a full downgrade
- [ ] T005 [P] Add `RTO_SPLIT = "rto_split"` to `SourceType` in `backend/app/domain/ledger.py`
- [ ] T006 [P] Write the SQLAlchemy models `RtoAgreement` and `RtoSplit` in `backend/app/models/rto.py`, with relationships to users, accounts, the event and the entry. Export them from `backend/app/models/__init__.py`.
- [ ] T007 [P] Write the Pydantic schemas in `backend/app/schemas/rto.py`, reusing `Money` from `app/schemas/ledger.py`: `CreateAgreementIn` (StrictInt money, a trimmed label), `PartyOut`, `AgreementSummary`, `SplitOut`, `AgreementDetail`, `AgreementPage` and `LandlordAgreements`. Add `split_entry_no: int | None` to `IngestResult` and `PaymentEventOut` in `backend/app/schemas/payments.py`.
- [ ] T008 Add test helpers to `backend/tests/conftest.py`: `make_landlord(db, phone)`, `make_agreement(db, tenant, landlord, price=…, rent=…, start=…)` and `simulate(client_or_db, number, amount, txn_id)`
- [ ] T009 [P] DB integration tests in `backend/tests/integration/test_rto_db.py` (raw SQL):
  - `rto_agreements`: DELETE raises; changing price, rent, start date, tenant or landlord raises; toggling `is_active` succeeds; TRUNCATE raises
  - a second active agreement for the same tenant violates the unique index, while an inactive one plus an active one is allowed
  - the CHECKs: tenant = landlord, rent ≥ price, price ≤ 0 and a label shorter than 3 characters are each rejected
  - `rto_splits`: UPDATE, DELETE and TRUNCATE raise `is append-only`; `kind='payment'` without an event and `kind='apply'` with one are both rejected; a duplicate `payment_event_id` is rejected
  - `journal_entries` accepts `rto_split` and still rejects unknown source types

**Checkpoint**: Migrations apply from empty, models import, and the 003 suite is still green after the refactor.

## Phase 3: User Story 1 – Admin sets up an agreement (P1)

**Goal**: Agreements with immutable terms, plus the escrow and rent payable accounts.
**Independent Test**: Quickstart scenario 2.

- [ ] T010 [P] [US1] Unit tests in `backend/tests/unit/test_rto_rules.py` for `validate_terms`: price or rent of 0, negative or above 9e15; rent equal to or above the price; and labels shorter than 3 characters, longer than 120, or only whitespace → `InvalidTerms` with a readable reason. Valid terms pass.
- [ ] T011 [P] [US1] API tests in `backend/tests/integration/test_rto_api.py`:
  - an admin creates → 201 `AgreementDetail` with ownership `"0.00"`; the `2200-<hex12>` escrow is owned by the tenant with balance 0; the `2300-<hex12>` rent payable is owned by the landlord
  - a second agreement for the same landlord reuses its `2300-` account
  - a second active agreement for the tenant → 409
  - unknown tenant or landlord phone → 404; a non-tenant, a non-landlord or the same person → 422; rent ≥ price or a float amount → 422
  - a tenant or landlord calling it → 403
  - the audit row `rto.agreement_created` is written with the terms
- [ ] T012 [US1] Write `backend/app/domain/rto.py` with `InvalidTerms` and `validate_terms(price, rent, label)`
- [ ] T013 [US1] Implement `create_agreement(db, *, tenant, landlord, property_label, purchase_price, monthly_rent, start_date, actor_type, actor_id)` in `backend/app/services/rto.py`:
  - role checks; errors `NotATenantError`, `NotALandlordError`, `SamePartyError` and `AgreementExistsError`
  - an app-generated `uuid4()` id
  - `_ensure_account` for escrow and rent payable, following `ensure_receipts_account` in `services/payments.py`
  - insert the agreement in a savepoint; an IntegrityError on the partial index maps to `AgreementExistsError`
  - audit and commit
- [ ] T014 [US1] Implement `POST /rto/agreements` in `backend/app/api/rto.py`. Users are looked up by phone via `normalize_tz_phone` and the users service, and errors are mapped per contracts/api.md. Register the router in `backend/app/main.py`.

**Checkpoint**: Agreements can be created. Payments are not split yet.

## Phase 4: User Story 2 – Automatic split on receipt (P1) 🎯 MVP

**Goal**: Every credited payment for a tenant with an active agreement is split rent-first, in the same transaction.
**Independent Test**: Quickstart scenarios 3–6.

- [ ] T015 [P] [US2] Unit tests in `backend/tests/unit/test_rto_rules.py`:
  - `due_date`: a start on the 31st → Feb 28 (2027) and Feb 29 (2028), Apr 30; a start on the 15th → the 15th
  - `months_due`: the day before the start → 0; the start date → 1; the day before next month's due date → 1; on it → 2; across a year boundary
  - `rent_owed`: never negative
  - `split`: rent first; equity capped by its room; the remainder is unapplied; amount ≤ 0 → ValueError
  - `dar_date`: 2026-12-31T21:00Z → 2027-01-01
  - SC-001: a seeded randomized loop of 1,000 sequences, where Σ rent + equity + unapplied = Σ amounts, equity ≤ price, and rent ≤ months × rent
- [ ] T016 [P] [US2] Integration tests in `backend/tests/integration/test_rto_split.py`:
  - US2 scenario 1: 500,000 with 200,000 owed → one `rto_split` entry with D receipts 500,000 / C rent payable 200,000 / C escrow 300,000, source_ref `split:<event_id>`, actor `system`, and `split_entry_no` in the webhook response
  - scenario 2: a second payment in the same month goes all to equity
  - scenario 3: 150,000 → all rent, with 50,000 still owed
  - scenario 4: two months due (a start date 1 month and 1 day ago) and 500,000 → 400,000 rent / 100,000 equity
  - scenario 5: a suspense payment allocated to the tenant → split with the allocating admin as actor
  - scenario 6: the same webhook 10 times → one receipt, one split (SC-002)
  - scenario 7: no agreement → no split, and the receipt stays in `2100-`
  - escrow full: rent is covered, the rest stays unapplied, and escrow equals the price; with no rent owed and escrow full → no entry and an `rto.split_skipped` audit row
  - a payment before the start date → all equity
  - the trial balance stays balanced after a mixed sequence (SC-003)
  - a forced split failure (monkeypatched `post_entry` raising) rolls back the receipt entry and the event, and the webhook returns 500
  - a reversed split entry (002 reversal) reduces `rent_applied` again, so the next payment pays rent first
- [ ] T017 [P] [US2] Concurrency test in `test_rto_split.py`: two payments of 200,000 for the same tenant run in threads on separate engine connections, outside the rollback fixture, with cleanup through a dedicated DB. Exactly 200,000 goes to rent and 200,000 to equity in total (FR-008). Reuse the pattern of the 003 concurrent-allocation test.
- [ ] T018 [US2] Add the domain functions to `backend/app/domain/rto.py`: `DAR`, `dar_date`, `due_date`, `months_due`, `rent_owed`, the frozen dataclass `SplitParts` and `split`
- [ ] T019 [US2] Implement the following in `backend/app/services/rto.py`:
  - `active_agreement_for_update(db, tenant_id)` (`with_for_update()`)
  - `rent_applied(db, agreement)`: net C − D postings on rent payable across this agreement's split entries and the entries that reverse them
  - `equity_of(db, agreement)` via `ledger_service.balances_for`
  - `split_credit(db, *, agreement, kind, amount, as_of, payment_event_id, source_ref, actor_type, actor_id) -> RtoSplit | None`: no commit; `post_entry(commit=False, source_type=RTO_SPLIT)` with zero lines left out; inserts the `RtoSplit`; audits `rto.split_posted` or `rto.split_skipped`
  - `split_for_event(db, event, tenant_id, as_of, actor_type, actor_id)`
- [ ] T020 [US2] Hook the split into `backend/app/services/payments.py`:
  - in `ingest`, after the matched event is flushed, call `rto_service.split_for_event(..., as_of=event.received_at, actor system)`
  - in `allocate_suspense`, after the allocation is flushed, call it with `as_of=now` and the allocating actor
  - both calls run before the existing commit
  - expose `split_entry_no` (a lookup through `rto_splits` by event) in `IngestResult`/`PaymentEventOut` in `backend/app/api/payments.py`

**Checkpoint (MVP)**: Payments split automatically and the ledger proves it.

## Phase 5: User Story 3 – Tenant sees their equity (P1)

**Goal**: The tenant's "My home" page with ownership %, figures and split history.
**Independent Test**: Quickstart scenario 7.

- [ ] T021 [P] [US3] Unit tests for `ownership_pct`: 0 → `0.00`; 1 shilling of 60,000,000 → `0.00`; 300,000 of 60,000,000 → `0.50`; 59,999,999 of 60,000,000 → `99.99` (rounded down, not up); equity = price → `100.00`; equity > price is capped at `100.00`; a price of 9e15 stays exact
- [ ] T022 [P] [US3] API tests in `test_rto_api.py`:
  - `GET /rto/agreements/me` → 200 with equity, remaining, ownership_pct, rent_applied, months_due, rent_owed_now, unapplied_credit and splits (with rent/equity/unapplied per split, newest first)
  - no agreement → 404
  - `GET /rto/agreements/{id}`: 200 for an admin, the agreement's tenant or the agreement's landlord; 404 for another tenant or another landlord
  - the figures match the ledger balances
- [ ] T023 [US3] Add `ownership_pct` to `backend/app/domain/rto.py` (research R4)
- [ ] T024 [US3] Implement `agreement_summary(db, agreement, now)`, `split_history(db, agreement, limit=200)` (per-split portions read from postings, plus a `reversed` flag via `ledger_service.reversed_by_map`) and `my_agreement(db, user)` in `backend/app/services/rto.py`
- [ ] T025 [US3] Implement `GET /rto/agreements/me` and `GET /rto/agreements/{id}` in `backend/app/api/rto.py`. Declare `/me` before `/{id}`.
- [ ] T026 [P] [US3] Add the server-only typed wrappers and types in `frontend/src/lib/rto.ts` and `frontend/src/lib/rto-types.ts`, following `lib/payments.ts`; 404 → null
- [ ] T027 [US3] Build `frontend/src/components/rto/OwnershipCard.tsx` (big %, a progress bar, equity, remaining, rent owed, unapplied credit) with `OwnershipCard.test.tsx` covering the `"0.50"` and `"100.00"` renders. Build `SplitHistory.tsx`, which shows TZS and Dar es Salaam dates.
- [ ] T028 [US3] Build `frontend/src/app/home/page.tsx`, including the "no rent-to-own agreement yet" state. Add `/home/:path*` to the `frontend/src/proxy.ts` matcher, and a "My home" link for tenants on `frontend/src/app/dashboard/page.tsx`.

## Phase 6: User Story 4 – Landlord view (P2)

**Goal**: A read-only list of the landlord's agreements.
**Independent Test**: Quickstart scenario 8.

- [ ] T029 [P] [US4] API tests: `GET /rto/landlord/agreements` returns only the caller's agreements, active first; a tenant → 403; the response body contains no phone digits of any party; a landlord calling `POST /rto/agreements` → 403
- [ ] T030 [US4] Implement `landlord_agreements(db, landlord)` in the service and `GET /rto/landlord/agreements` in the API (requires the `landlord` role)
- [ ] T031 [US4] Build `frontend/src/components/rto/AgreementsTable.tsx`, shared with US5, and `frontend/src/app/landlord/page.tsx`. Add `/landlord/:path*` to the `proxy.ts` matcher and a landlord link on the dashboard.

## Phase 7: User Story 5 – Admin desk, CLI and applying unapplied credit (P2)

**Goal**: `/admin/agreements` create, list and detail; apply-credit; `create-agreement` CLI.
**Independent Test**: Quickstart scenarios 2, 9 and 10.

- [ ] T032 [P] [US5] API tests:
  - `GET /rto/agreements` is paginated and admin-only
  - `POST /rto/agreements/{id}/apply-credit`: 300,000 unapplied with 100,000 owed → 201 with rent 100,000 / equity 200,000 and source_ref `apply:<id>:1`; applying again → 409 "No unapplied credit"
  - nothing owed and escrow full → 409; an inactive agreement (set via SQL) → 409; an unknown id → 404; a tenant → 403
  - the audit row `rto.credit_applied` is written
- [ ] T033 [P] [US5] CLI tests in `backend/tests/integration/test_cli.py`: `create-agreement` → exit 0 and prints `agreement <id> escrow 2200-…` with no phone digits; a duplicate → exit 1; bad terms → exit 1; the audit actor is `operator`
- [ ] T034 [US5] Implement `apply_unapplied(db, agreement_id, actor_type, actor_id)` in the service (lock, receipts balance, `n` counted under the lock, `split_credit(kind=apply)`, audit, commit) and `list_agreements(db, limit, offset)`. Add `GET /rto/agreements` and `POST /rto/agreements/{id}/apply-credit` to the API.
- [ ] T035 [US5] Add the `create-agreement` subcommand to `backend/app/cli.py` (`--tenant-phone --landlord-phone --property --price --rent --start`) and update the module docstring
- [ ] T036 [US5] Write the server actions `createAgreementAction` and `applyCreditAction` in `frontend/src/app/admin/agreements/actions.ts`, using the same error mapping and revalidation as `admin/payments/actions.ts`. Build `frontend/src/components/rto/AgreementForm.tsx` (amounts via `parseTzsInput`, submit disabled until valid) with `AgreementForm.test.tsx`.
- [ ] T037 [US5] Build `frontend/src/app/admin/agreements/page.tsx` (forbidden for non-admins, the create form plus `AgreementsTable`) and `frontend/src/app/admin/agreements/[id]/page.tsx` (`OwnershipCard`, `SplitHistory`, an "Apply unapplied credit" button). Add an "Agreements desk" link for platform_admin on the dashboard.

## Phase 8: Polish & Cross-Cutting Concerns

- [ ] T038 [P] Privacy test (SC-006) in `test_rto_api.py`: after create, split, skip, apply and the landlord view, no `rto.*` `audit_log.details`, no captured log record (`caplog`) and no landlord response contains any party's phone digits
- [ ] T039 [P] Update the `README.md` phase table (004 → done) and add a rent-to-own section with the CLI command and the account codes `2200-`/`2300-`
- [ ] T040 Run every check: backend `uv run ruff check .`, `uv run pytest` and alembic downgrade `0003_payments` / upgrade; frontend `npm run lint`, `npm run typecheck`, `npm test` and `npm run build`. Fix any failures.
- [ ] T041 Run quickstart scenarios 1–10 against the running stack. Tick `checklists/requirements.md`.

## Dependencies & Execution Order

- T001 → Foundational (T002–T009; T002 before T003, T004 before T009) → US1 → US2 → then US3, US4 and US5 in any order (US4 and US5 reuse `AgreementsTable`/`OwnershipCard` from US3 if it was built first; otherwise build them there) → Polish.
- US2 depends on US1 (agreements) and on T002–T003 (single-transaction commit).
- Within each story, tests come first (they should fail), then the implementation.

## Parallel Examples

- Foundational: T005, T006, T007 and T009 touch different files once T004 exists.
- US1: T010 and T011 together. US2: T015, T016 and T017 together, then T018 → T019 → T020.
- US3: T026 (frontend lib) alongside T021–T025. US4 backend (T029–T030) alongside US5 backend (T032–T035).

## Requirement Coverage

| Requirement | Tasks |
|---|---|
| FR-001–FR-004 | T004, T010–T014 |
| FR-005–FR-008, FR-014 | T002–T003, T015–T020 |
| FR-009 | T032, T034 |
| FR-010–FR-011 | T021–T028 |
| FR-012 | T029–T031 |
| FR-013 | T032, T034, T037 |
| FR-015 | T011, T016, T032, T038 |
| FR-016 | T007, T021, T027 |
| SC-001 | T015 · SC-002 T016 · SC-003 T016 · SC-004 T021 · SC-005 T041 · SC-006 T038 |

## Implementation Strategy

MVP = Phases 1–4 (US1 + US2: payments split automatically, with ledger proof). Add US3 next
to complete the P1 set. Then US4 and US5. Stop after Phase 8 for owner review and commit.
