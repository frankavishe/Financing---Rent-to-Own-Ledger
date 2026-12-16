# Tasks: Missed-Payment Rules

**Input**: Design documents from `specs/005-missed-payment-rules/`
**Prerequisites**: plan.md, spec.md, research.md, data-model.md, contracts/api.md, quickstart.md

**Tests**: Included. Constitution IV requires tests first for lateness, fees, splitting,
settlement and the DB-level guarantees.

## Format: `[ID] [P?] [Story] Description`

---

## Phase 1: Setup

- [X] T001 Confirm the Phase 004 baseline is green: the DB is up, `uv run pytest` and `uv run ruff check .` pass in `backend/`, and `npm test` passes in `frontend/`. There are no new dependencies or env vars.

## Phase 2: Foundational (Blocking Prerequisites)

- [X] T002 Write the migration `backend/alembic/versions/0005_late_rules.py` (revises `0004_rto`) per data-model.md:
  - `rto_agreements`: add `grace_days`, `late_fee_bps`, `default_after_months` with defaults and CHECKs, and `fees_from` (added nullable, backfilled to the Dar date of `now()`, then set NOT NULL). Replace `rto_agreements_guard()` so the four new columns are immutable as well.
  - `rto_splits`: add `fee` (default 0, CHECK ≥ 0) and `effective_at` (backfilled from `created_at`, NOT NULL). The guard trigger needs to be disabled only for the backfill: drop it, update, recreate.
  - Create `rto_late_fees` and `rto_agreement_endings` with their CHECKs, unique keys and index, and `forbid_mutation()` row and TRUNCATE triggers.
  - Recreate `ck_journal_entries_source_type` with `rto_settlement`.
  - Write a full downgrade.
- [X] T003 [P] Add `RTO_SETTLEMENT = "rto_settlement"` to `SourceType` in `backend/app/domain/ledger.py`.
- [X] T004 [P] Update the models in `backend/app/models/rto.py`:
  - add the new `RtoAgreement` columns and the `RtoSplit.fee` and `RtoSplit.effective_at` columns
  - add the `RtoLateFee` and `RtoAgreementEnding` models, and the `ending` relationship (uselist=False) on `RtoAgreement`
  - export them from `backend/app/models/__init__.py`
- [X] T005 [P] Extend the schemas in `backend/app/schemas/rto.py` per contracts/api.md:
  - `CreateAgreementIn`: the optional `grace_days`, `late_fee_pct` and `default_after_months`
  - `AgreementSummary`: the terms, `status`, `late_months`, `days_late`, `fees_owed`, `next_due_date`, `next_grace_deadline` and `ending`
  - `SplitOut.fee`
  - `AgreementDetail.late_fees`
  - new: `LateFeeOut`, `EndingOut`, `EndAgreementIn` and `LateCheckOut`
  - a `Status` literal
- [X] T006 Extend the helpers in `backend/tests/conftest.py`:
  - `make_agreement(..., grace_days=7, late_fee_bps=0, default_after_months=3, fees_from=None)` (research R9)
  - a helper `split_at(db, agreement, amount, as_of)` that credits receipts and calls `split_credit` at a chosen time, for date-driven tests
- [X] T007 [P] DB integration tests in `backend/tests/integration/test_late_rules_db.py` (raw SQL):
  - changing `grace_days`, `late_fee_bps`, `default_after_months` or `fees_from` raises, while toggling `is_active` still succeeds
  - the CHECK bounds on the three terms
  - `rto_late_fees`: UPDATE, DELETE and TRUNCATE raise; a duplicate (agreement, due_date) is rejected; amount ≤ 0 is rejected
  - `rto_agreement_endings`: append-only; a second ending for the same agreement is rejected; the equalities (to_landlord + to_tenant = escrow, and the shortfall) are enforced; an entry is required exactly when escrow > 0
  - `rto_splits.fee < 0` is rejected
  - `journal_entries` accepts `rto_settlement`
- [X] T008 Run the whole 004 suite against the migrated schema. Fix any 004 test that a crossed grace deadline now affects, per research R9 (helper default `late_fee_bps=0`, or `late_fee_pct: "0.00"` in API tests). No 004 behavior changes when the fee is 0.

**Checkpoint**: The migration upgrades and downgrades cleanly, the models import, and the 001–004 suites are green.

## Phase 3: User Story 1 – Late months and status (P1) 🎯 MVP

**Goal**: A deterministic lateness and status figure on every agreement, with the new terms set at creation.
**Independent Test**: Quickstart scenario 1.

- [X] T009 [P] [US1] Unit tests in `backend/tests/unit/test_late_rules.py` (SC-003):
  - `grace_deadline` and `deadline_cutoff`: grace 0/7/28; a start on the 31st (Feb deadline); a deadline crossing into the next month and year; the cutoff is 21:00Z the day after the deadline
  - `late_month_indices(start, rent, grace, applied_now, today)`: on the deadline day → not late; the next day → late; a partly paid month is still late; months are covered oldest first
  - `days_late`: counted from the oldest late month
  - `status`: current, late, and in_default at exactly the threshold
  - `next_due`: the oldest uncovered month, or the next month to come due
  - `parse_fee_pct`: "5", "5.0", "5.00" → 500; "0.01" → 1; "25.00" → 2500; "25.01", "-1", "5.001", "abc" and "" → `InvalidTerms`
  - `validate_late_terms`: the bounds
- [X] T010 [P] [US1] API tests in `backend/tests/integration/test_rto_api.py`:
  - create with no late terms → the response has the defaults 7, `"5.00"` and 3
  - create with explicit terms → they are echoed back
  - grace 29, fee "30", or default 0 → 422 with a readable detail
  - an agreement whose start date is 3 months and 3 days ago with nothing paid → `status: "in_default"`, `late_months: 3`, `rent_owed_now` 800,000
  - after a payment that covers everything (fee 0) → `status: "current"`
- [X] T011 [US1] Implement the pure rules in `backend/app/domain/rto.py`: `grace_deadline`, `deadline_cutoff`, `month_unpaid`, `late_month_indices`, `days_late`, `status`, `next_due`, `parse_fee_pct`, `format_fee_pct` and `validate_late_terms`. Reuse `due_date`, `months_due`, `dar_date` and `DAR`.
- [X] T012 [US1] Update `backend/app/services/rto.py`:
  - `create_agreement` takes the three terms (validated) and sets `fees_from = start_date`
  - `rent_applied(db, agreement, as_of=None)` filters on `RtoSplit.effective_at` and the reversal's `posted_at`, and subtracts the `fee` of non-reversed splits (R3)
  - `agreement_figures` gains `status`, `late_months`, `days_late`, `next_due_date` and `next_grace_deadline`
- [X] T013 [US1] Wire the new fields into `POST /rto/agreements` and `_summary` in `backend/app/api/rto.py`, mapping `InvalidTerms` to 422. Add `--grace-days`, `--late-fee-pct` and `--default-after` to `create-agreement` in `backend/app/cli.py`.

**Checkpoint**: Every agreement reports a correct status. No fees exist yet.

## Phase 4: User Story 2 – Late fees charged once per month (P1)

**Goal**: Idempotent fee charges based on what was unpaid at the cutoff, plus the admin check and the CLI check.
**Independent Test**: Quickstart scenarios 2 and 4.

- [X] T014 [P] [US2] Unit tests: `late_fee(unpaid, bps)` gives 200,000 × 500 → 10,000; 150,000 × 500 → 7,500; 1 × 500 → 0; 0 bps → 0; 9e15 × 2500 is exact.
- [X] T015 [P] [US2] Integration tests in `backend/tests/integration/test_late_fees.py`:
  - US2 scenario 1: nothing paid → one fee of 10,000
  - scenario 2: 50,000 paid before the cutoff and 150,000 after it → a fee of 7,500, whether the check runs before or after the second payment
  - scenario 3: `assess_agreement` × 10 → one row (SC-005)
  - scenario 4: a 0% rate → no row, but the month is still late
  - scenario 5: the audit row `rto.late_fee_charged` has the details and no phone digits
  - `fees_from` after a month's deadline → no fee for that month
  - a reversed split restores the unpaid amount for later months only, not for fee rows already charged
  - views include pending fees without writing: a GET leaves the `rto_late_fees` count unchanged
- [X] T016 [P] [US2] Concurrency test in `test_late_fees.py`: `assess_all` and a payment webhook for the same agreement run in threads on separate connections. There is exactly one fee row, and the payment covers it or leaves it owed consistently. Reuse the 004 race-test pattern.
- [X] T017 [US2] Add `late_fee(unpaid, bps)` to `backend/app/domain/rto.py`.
- [X] T018 [US2] Implement the following in `backend/app/services/rto.py`:
  - `fees_charged`, `fees_paid` and `fees_owed`
  - `due_fees(db, agreement, now) -> list[DueFee]` (pure computation, R5)
  - `assess_agreement(db, agreement, now, trigger, actor_type, actor_id)`: the caller holds the lock; each insert runs in `begin_nested`; an IntegrityError on the unique key is skipped; the audit is written
  - `assess_all(db, now, trigger, actor)`: per agreement, lock → assess → commit; returns the counts and audits `rto.late_check_run`
  - `agreement_figures.fees_owed` includes the pending `due_fees`
  - `late_fee_history(db, agreement)`
- [X] T019 [US2] Add `POST /rto/late-check` (admin) and `late_fees` in `_detail` to `backend/app/api/rto.py`. Add the `assess-late` CLI subcommand, which prints counts only, with tests in `backend/tests/integration/test_cli.py`: exit 0, a second run charges 0, and the output has no phone digits.
- [X] T020 [US2] Add a dev-only `received_at` to `simulate()` in `backend/app/services/payments.py` (it must be timezone-aware and not in the future; the simulator must be enabled) and `--received-at` to the `simulate-payment` CLI command. Add tests: a future time → exit 1, and the webhook schema still rejects or ignores `received_at`.

**Checkpoint**: Fees are charged exactly once with deterministic amounts.

## Phase 5: User Story 3 – Fees first, then rent, then equity (P1)

**Goal**: The split covers fees owed first, in the same single entry.
**Independent Test**: Quickstart scenario 3.

- [X] T021 [P] [US3] Unit tests: `split(amount, rent_owed, equity_room, fee_owed=0)` covers fee first, a partial fee, fee + rent + equity + unapplied = amount, and negative inputs raising ValueError. Extend the SC-001 randomized loop with fees: Σ fee + rent + equity + unapplied = Σ amounts, and fee paid ≤ fees charged.
- [X] T022 [P] [US3] Integration tests in `test_late_fees.py`:
  - US3 scenario 1: 10,000 fee + 200,000 rent and a payment of 300,000 → one entry crediting rent payable 210,000 and escrow 90,000, with `fee` 10,000 on the split and in `SplitOut`
  - scenario 2: a 6,000 payment → fee only, 4,000 still owed
  - scenario 3: the fee is charged lazily by the payment and the same payment covers it (`trigger: payment`)
  - scenario 4: apply-credit uses the same order (`trigger: apply`)
  - scenario 5: 10 webhook replays → one split and one fee
  - `rent_applied` excludes the fee portions
  - the trial balance stays balanced
  - SC-002: over a randomized sequence of dated payments and checks, fees paid + rent + equity + unapplied = Σ credited
- [X] T023 [US3] Change `split()` / `SplitParts` in `backend/app/domain/rto.py` to fee → rent → equity. Done backward-compatibly: `fee_owed` is a trailing parameter defaulting to 0 and `SplitParts.fee` defaults to 0, so the 004 unit tests in `backend/tests/unit/test_rto_rules.py` stay unchanged.
- [X] T024 [US3] Update `split_credit` in `backend/app/services/rto.py`:
  - call `assess_agreement(now=as_of, trigger=payment|apply)` first
  - pass `fees_owed` into `split()`
  - credit rent payable with fee + rent in one line
  - store `fee` and `effective_at=as_of`
  - add `fee` to the `rto.split_posted` / `rto.credit_applied` audit details
  - the skip rule becomes fee + rent + equity == 0
  - `SplitView` gains `fee`, and `rent` = the credit − fee

**Checkpoint (MVP)**: Statuses, fees and collection work end to end.

## Phase 6: User Story 4 – Convert or forfeit an agreement in default (P2)

**Goal**: The admin ends an agreement in default with one settlement entry.
**Independent Test**: Quickstart scenarios 7–8.

- [X] T025 [P] [US4] Integration tests in `backend/tests/integration/test_rto_end.py`:
  - US4 scenario 1: equity 2,000,000, arrears 600,000 and fees 30,000 → an `rto_settlement` entry `end:<id>` with D escrow 2,000,000 / C rent payable 630,000 / C receipts 1,370,000; escrow 0; `is_active` false; status `forfeited`
  - scenario 2: escrow 400,000 below 630,000 owed → shortfall 230,000 and to_tenant 0
  - scenario 3: current or late → `NotInDefaultError`
  - scenario 4: a second end → `AgreementEndedError`
  - scenario 5: escrow 0 → no entry and the ending row is written
  - scenario 6: the next payment is not split and stays in receipts
  - a new agreement can then be created for the tenant
  - fees due at the moment of ending are charged first (`trigger: ending`)
  - `rto.agreement_ended` is audited with no phone digits
  - the trial balance stays balanced (SC-004)
- [X] T026 [P] [US4] API tests in `test_rto_api.py`:
  - `POST /rto/agreements/{id}/end` → 200 with `ending` filled in; 409 for each refusal; 404 for an unknown id; 403 for a tenant or landlord
  - a reason that is too short → 422
  - `GET /rto/agreements/me/last` returns the ended agreement while `/me` gives 404
  - landlord responses have `ending.reason` set to null
- [X] T027 [US4] Implement `end_agreement(db, *, agreement_id, outcome, reason, actor_type, actor_id)` in `backend/app/services/rto.py` (R6), with the errors `NotInDefaultError` and `AgreementEndedError`, and `last_agreement(db, user)`. Use `payments.ensure_receipts_account` for the tenant's credit.
- [X] T028 [US4] Add `POST /rto/agreements/{id}/end` and `GET /rto/agreements/me/last` to `backend/app/api/rto.py`. Declare `/me/last` before `/{id}`. Map `ending` in `_summary`, and blank out `reason` for non-admin callers.

## Phase 7: User Story 5 – Views (P2)

**Goal**: Tenant, landlord and admin screens show status, lateness, fees and ending.
**Independent Test**: Quickstart scenarios 2, 5, 6 and 9.

- [X] T029 [P] [US5] API tests: `GET /rto/agreements?status=late` returns only late agreements, with `total` filtered; an invalid status → 422; the landlord list shows status, rent owed and fees for their own agreements only.
- [X] T030 [US5] Add `list_agreements(db, *, status=None, limit, offset)` with in-memory filtering (R8) and the `status` query parameter in `backend/app/api/rto.py`.
- [X] T031 [P] [US5] Frontend types and calls in `frontend/src/lib/rto-types.ts` and `frontend/src/lib/rto.ts`: the new fields, `LateFee`, `Ending`, `endAgreement`, `runLateCheck`, `myLastAgreement`, and `listAgreements(status?)`.
- [X] T032 [P] [US5] Build `frontend/src/components/rto/StatusBadge.tsx` (Current / Late / In default / Converted / Forfeited, with an accessible label) and `StatusBadge.test.tsx`.
- [X] T033 [US5] Extend `OwnershipCard.tsx`: status, days late, rent owed, fees owed, the next due date and grace deadline, and an ended-outcome panel with the credit returned. Extend `OwnershipCard.test.tsx` with late and forfeited renders. Add a Fee column to `SplitHistory.tsx`. Add a `LateFeesTable.tsx`.
- [X] T034 [US5] `frontend/src/app/home/page.tsx`: fall back to `myLastAgreement` when there is no active agreement, to show the outcome. `frontend/src/app/landlord/page.tsx` and `AgreementsTable.tsx`: status badge, rent owed and fees columns.
- [X] T035 [US5] Admin:
  - `AgreementForm.tsx` gets the three optional terms with their defaults shown, and `AgreementForm.test.tsx` is updated
  - `admin/agreements/page.tsx` gets a status filter (searchParams) and a "Check lateness now" button that shows the counts
  - `admin/agreements/[id]/page.tsx` gets `LateFeesTable` and `EndAgreementForm.tsx`: outcome radio, reason, confirm step, rendered only when the status is `in_default`
  - `EndAgreementForm.test.tsx`
  - the server actions `endAgreementAction` and `runLateCheckAction` in `actions.ts`, with the same error mapping and revalidation as the existing actions

## Phase 8: Polish & Cross-Cutting Concerns

- [X] T036 [P] Privacy test (SC-007) in `test_rto_api.py`: after charging, checking, splitting, ending and the landlord view, no `rto.*` audit details, captured log, CLI output or landlord response contains any party's phone digits.
- [X] T037 [P] Update `README.md`: the phase table (005 → done), a missed-payment rules section, the daily `assess-late` command with a Task Scheduler example, and the `rto_settlement` entries.
- [X] T038 Run every check: backend `uv run ruff check .`, `uv run pytest` and alembic downgrade `0004_rto` / upgrade; frontend `npm run lint`, `npm run typecheck`, `npm test` and `npm run build`. Fix any failures.
- [X] T039 Run quickstart scenarios 1–9 against the running stack on a scratch DB. Note the results in `checklists/requirements.md`.

## Dependencies & Execution Order

- T001 → Foundational (T002 first; T003–T005 and T007 in parallel after it; T006 → T008) → US1 → US2 → US3 → then US4 and US5 in either order → Polish.
- US2 needs the lateness rules from US1. US3 needs the fee rows from US2. US4 needs the status (US1) and fees owed (US2). US5 views need every field, but T031–T032 can start after Foundational.
- Within each story, tests come first (they should fail), then the implementation.

## Parallel Examples

- Foundational: T003, T004, T005 and T007 once T002 exists.
- US1: T009 and T010 together, then T011 → T012 → T013.
- US2: T014, T015 and T016 together, then T017 → T018 → T019; T020 is independent.
- Frontend T031–T032 alongside the US3/US4 backend work.

## Requirement Coverage

| Requirement | Tasks |
|---|---|
| FR-001 | T002, T009, T010, T012, T013, T035 |
| FR-002, FR-003 | T009–T012 |
| FR-004–FR-006 | T002, T014–T018 |
| FR-007 | T015, T016, T018, T019, T024 |
| FR-008 | T021–T024 |
| FR-009–FR-011 | T025–T028, T035 |
| FR-012 | T026, T033, T034 |
| FR-013 | T026, T029, T034 |
| FR-014 | T019, T029, T030, T035 |
| FR-015 | T019 |
| FR-016 | T015, T025, T036 |
| FR-017 | T005, T033 |
| SC-001 | T015, T021 · SC-002 T022 · SC-003 T009 · SC-004 T025 · SC-005 T015, T019 · SC-006 T039 · SC-007 T036 |

## Implementation Strategy

MVP = Phases 1–5 (US1–US3: status, fees and fee-first collection). Then US4 (ending) and US5
(screens). Stop after Phase 8 for owner review and commit.

## Implementation notes (2026-12-16)

- Tests are in these files:
  - `tests/unit/test_late_rules.py`
  - `tests/integration/test_late_rules_db.py`
  - `tests/integration/test_late_fees.py`
  - `tests/integration/test_rto_end.py`
  - `tests/integration/test_late_api.py` (the new API, privacy and status-filter tests, kept apart from `test_rto_api.py`)
  - `tests/integration/test_cli.py`
- The domain rules and their unit tests were written together, in the same step.
- Extra component: `frontend/src/components/rto/LateCheckButton.tsx`, for "Check lateness now".
- The ending reason is shown to admins and to the tenant concerned, but not to landlords (contract: null for landlords).
- Results:
  - backend: 374 tests passed, ruff clean, alembic down/up OK;
  - frontend: 59 tests, lint, typecheck and build all clean;
  - quickstart: scenarios 1–9 passed, 26/26 checks, against a live API on a scratch DB, through the API and CLI. The browser UI was not clicked through.
