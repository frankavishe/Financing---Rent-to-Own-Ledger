# Tasks: Co-Buying Cap Table

**Input**: Design documents from `specs/006-co-buying-cap-table/`
**Prerequisites**: plan.md, spec.md, research.md, data-model.md, contracts/api.md, quickstart.md

**Tests**: Included. Constitution IV requires tests first for splitting, attribution, the cap
table maths, ending settlement and the DB-level guarantees.

## Format: `[ID] [P?] [Story] Description`

---

## Phase 1: Setup

- [ ] T001 Confirm the Phase 005 baseline is green: the DB is up, `uv run pytest` and `uv run ruff check .` pass in `backend/`, and `npm test` passes in `frontend/`. There are no new dependencies or env vars.

---

## Phase 2: Foundational (blocks all stories)

- [ ] T002 Write the migration `backend/alembic/versions/0006_co_buyers.py` (revises `0005_late_rules`) per data-model.md:
  - `rto_co_buyers` with:
    - its CHECKs: `(left_at IS NULL) = (left_reason IS NULL)`, `left_reason IN ('removed','ended')`, the removed_* and `remove_reason` columns set only when removed, `remove_reason` 3–500 characters, and `NOT (is_lead AND left_reason = 'removed')`;
    - the partial unique indexes `uq_rto_co_buyers_live_user` on `(user_id) WHERE left_at IS NULL` and `uq_rto_co_buyers_lead` on `(agreement_id) WHERE is_lead`;
    - an index on `(agreement_id, joined_at)`;
    - the trigger `rto_co_buyers_guard()`: DELETE raises; UPDATE is allowed only when `OLD.left_at IS NULL` and only the leave columns change, from NULL; TRUNCATE uses `forbid_mutation()`.
  - The backfill: one lead row per agreement (`user_id = tenant_user_id`, `joined_at = created_at`, actor copied from `created_by_*`). Agreements with an ending also get `left_at = ending.created_at` and `left_reason = 'ended'`.
  - `rto_splits.payer_user_id` (uuid FK → users): add it, backfill it from the agreement tenant, then make it NOT NULL. Drop and recreate `rto_splits_no_update_delete` around this, as 0005 did. Add an index on `(agreement_id, payer_user_id)`.
  - `rto_ending_returns` (id, ending_id FK, user_id FK, `amount > 0`, created_at), with UNIQUE `(ending_id, user_id)` and the `forbid_mutation()` row and TRUNCATE triggers. Backfill one row per ending with `to_tenant > 0`, for the agreement's tenant.
  - A downgrade that reverses all of the above.
- [ ] T003 [P] Update the models in `backend/app/models/rto.py`:
  - add `RtoCoBuyer` and `RtoEndingReturn`;
  - add `RtoSplit.payer_user_id` and a `payer` relationship;
  - add `RtoAgreement.co_buyers` (selectin, ordered by joined_at, id) and `RtoAgreementEnding.returns`;
  - export them from `backend/app/models/__init__.py`.
- [ ] T004 [P] Extend the schemas in `backend/app/schemas/rto.py` per contracts/api.md:
  - new: `CoBuyerOut`, `CapTableRowOut`, `CapTableOut`, `AddCoBuyerIn` (phone), `RemoveCoBuyerIn` (reason), `ApplyCreditIn` (optional `user_id`) and `EndingReturnOut`;
  - `co_buyer_count` on `AgreementSummary`;
  - `co_buyers` and `cap_table` on `AgreementDetail` and the landlord items;
  - `payer` on `SplitOut`;
  - `returns` on `EndingOut`.
- [ ] T005 Update the service routing in `backend/app/services/rto.py` (research R6):
  - `active_agreement`, `active_agreement_for_update`, `my_agreement`, `last_agreement` and `visible_agreement` resolve through `rto_co_buyers`. `last_agreement` uses any membership. `active_agreement_for_update` re-checks the live membership after taking the lock.
  - `create_agreement` inserts the lead membership in the same transaction. A live membership elsewhere maps to `AgreementExistsError`.
  - `split_credit` takes a required `payer_user_id`, stores it, and adds it to the `rto.split_posted` audit. `split_for_event` passes `tenant_id`.
- [ ] T006 Update `backend/tests/conftest.py`: `make_agreement` creates the lead through the service, and a new helper `make_co_buyer(db, agreement, phone, name)` adds a co-buyer.
- [ ] T007 [P] Write DB integration tests in `backend/tests/integration/test_co_buyers_db.py` (raw SQL). They check that each of these fails:
  - a second live membership for one user;
  - a second lead;
  - DELETE or TRUNCATE on `rto_co_buyers`;
  - changing `user_id`;
  - setting `left_at` twice;
  - a NULL `payer_user_id`;
  - UPDATE or DELETE on `rto_ending_returns`.

  The backfill test downgrades to 0005, seeds an agreement with a split and an ending, and upgrades again. It then checks that there is one lead, that `left_reason='ended'`, that the payer equals the tenant, and that the return row equals `to_tenant`.
- [ ] T008 Run the whole 004/005 suite against the migrated schema. Nothing may change behavior (SC-005). Fix only helper signatures.

---

## Phase 3: User Story 1 – Admin adds co-buyers to an agreement (P1)

**Goal**: An admin can add co-buyers to an active agreement, and remove a co-buyer who has not contributed.

**Independent Test**: Create an agreement for one tenant and add two co-buyers. Three appear, with the original tenant as lead. Adding someone who is already on another active agreement is refused.

- [ ] T009 [P] [US1] Unit tests in `backend/tests/unit/test_cap_table_rules.py`: `MAX_CO_BUYERS == 10`, and the removal reason reuses `validate_reason` (3–500 characters).
- [ ] T010 [P] [US1] Integration tests in `backend/tests/integration/test_co_buyers.py`:
  - Adding a co-buyer works.
  - These are refused: someone already on any live agreement, a non-tenant, the agreement's landlord, an ended agreement, and an 11th co-buyer.
  - Removing a non-lead with zero contribution works. Removing the lead, or a co-buyer who has contributed, is refused.
  - A removed person can be added again, as a new row.
  - The `rto.co_buyer_added` and `rto.co_buyer_removed` audits contain no phone digits.
- [ ] T011 [P] [US1] API tests in `backend/tests/integration/test_co_buyers.py`:
  - `POST /rto/agreements/{id}/co-buyers` returns 201, 404, 409 and 422 with the contract messages.
  - `POST /rto/agreements/{id}/co-buyers/{user_id}/remove` returns 200, 404, 409 and 422.
  - Landlord and tenant callers get 403.
- [ ] T012 [US1] Implement:
  - `MAX_CO_BUYERS` in `backend/app/domain/rto.py`;
  - `add_co_buyer` and `remove_co_buyer` in `backend/app/services/rto.py`, under the agreement row lock (research R8, R9);
  - the errors `AlreadyCoBuyerError`, `CoBuyerLimitError`, `LeadRemovalError`, `ContributedError` and `NotCoBuyerError`.

  Until T020 provides `cap_table`, the zero-contribution check uses the payer's split escrow credits.
- [ ] T013 [US1] Add the endpoints to `backend/app/api/rto.py`: `POST /agreements/{id}/co-buyers`, which looks up the person with `_user_by_phone`, and `POST /agreements/{id}/co-buyers/{user_id}/remove`. Add the CLI commands `add-co-buyer` and `remove-co-buyer` to `backend/app/cli.py`; they print counts only. Add tests to `backend/tests/integration/test_cli.py`: exit 0 on success, exit 1 on refusal, and no phone digits in the output.

---

## Phase 4: User Story 2 – Each co-buyer's payments are split and attributed (P1)

**Goal**: Any live co-buyer's payment is split under the shared agreement (fees → rent → equity) and attributed to them.

**Independent Test**: With rent of 200,000 owed and two co-buyers, B pays 500,000, which splits into rent 200,000 and equity 300,000 credited to B. Then A pays 100,000, all of which is equity credited to A.

- [ ] T014 [P] [US2] Integration tests in `backend/tests/integration/test_co_buyers.py`:
  - B pays 500,000 → rent 200,000, equity 300,000, payer B.
  - A pays 100,000 → all equity, payer A.
  - A suspense allocation to a co-buyer is attributed to them.
  - A replayed notification does not split twice.
  - When escrow is full, the remainder stays in the payer's own receipts.
  - A removed co-buyer's payment stays unsplit.
  - Apply-credit with `user_id` uses that co-buyer's receipts. Without it, it uses the lead's. A non-member gets 404.
- [ ] T015 [P] [US2] Concurrency test in `backend/tests/integration/test_co_buyers.py`: payments from two co-buyers run in threads on separate connections. Rent is covered exactly once, and Σ (fee + rent + equity + unapplied) = Σ amounts. Reuse the 004/005 race-test pattern.
- [ ] T016 [US2] Add `apply_unapplied(..., user_id=None)` to `backend/app/services/rto.py`. It defaults to the lead and refuses a user who is not a live member with `NotCoBuyerError`. Add the optional `ApplyCreditIn` body to `apply-credit` in `backend/app/api/rto.py`. Add `payer_user_id` to the `rto.credit_applied` audit.

---

## Phase 5: User Story 3 – Co-buyers see the cap table (P1)

**Goal**: A cap table computed from the ledger, with contributed amount, share of equity and share of the property per co-buyer.

**Independent Test**: Price 60,000,000, with A contributing 300,000 and B 100,000. A shows 75.00% of equity and 0.50% of the property; B shows 25.00% and 0.16%. Totals are 400,000 and 0.66%.

- [ ] T017 [P] [US3] Unit tests in `backend/tests/unit/test_cap_table_rules.py`:
  - `share_pct(300, 400)` → 75.00; `share_pct(1, 3)` → 33.33; `share_pct(0, 0)` → 0.00; `share_pct(x, x)` → 100.00.
  - The existing `ownership_pct` cases are unchanged after the refactor.
- [ ] T018 [P] [US3] Integration tests in `backend/tests/integration/test_co_buyers.py`:
  - The spec example cap table.
  - An all-zero table.
  - Reversing a split entry lowers that payer's contribution.
  - A manual adjusting entry on escrow shows up as `unattributed`.
  - Seeded randomized sequences with 2–10 co-buyers and 200 steps (payments, applies, allocations): Σ contributed = escrow (SC-001), and per co-buyer, fee + rent + equity + unapplied = credited (SC-002). The trial balance stays balanced.
- [ ] T019 [P] [US3] Visibility tests in `backend/tests/integration/test_co_buyers.py`:
  - A co-buyer sees the cap table and only their own splits.
  - A non-member gets 404.
  - `/me` works for a non-lead co-buyer.
  - `unapplied_credit` is the viewer's own.
  - A single-tenant agreement shows one row at 100.00% (SC-005).
  - The cap table updates immediately after a payment (SC-004).
- [ ] T020 [US3] Implement:
  - `_floor_pct` and `share_pct` in `backend/app/domain/rto.py`, with `ownership_pct` reusing `_floor_pct`;
  - `cap_table(db, agreement)` in `backend/app/services/rto.py` (research R3): one grouped query over escrow credit postings joined to `rto_splits` by `payer_user_id`, excluding entries in `reversed_by_map`; plus the unattributed row, the totals and `shares_sum_below_100`;
  - the T012 zero-contribution check switched to `cap_table`.
- [ ] T021 [US3] Update `backend/app/api/rto.py`:
  - `_summary` gains `co_buyer_count`. Its `unapplied_credit` is the viewer's own when the viewer is a co-buyer, and the lead's otherwise.
  - `_detail` gains `co_buyers` and `cap_table`. Non-admins see only splits where they are the payer. `SplitOut.payer` is filled in.
  - The ending reason is shown to every co-buyer.

---

## Phase 6: User Story 4 – Ending settles each co-buyer's share (P2)

**Goal**: Converting or forfeiting returns the escrow left after arrears and fees to co-buyers in proportion to their contributions, in one entry.

**Independent Test**: Escrow 2,000,000 (A 1,500,000, B 500,000), with arrears and fees of 630,000. Forfeiting pays 630,000 to the landlord, 1,027,500 to A and 342,500 to B.

- [ ] T022 [P] [US4] Unit tests for `largest_remainder` in `backend/tests/unit/test_cap_table_rules.py`:
  - 1,370,000 over [1,500,000, 500,000] → [1,027,500, 342,500].
  - 10 over [1, 1, 1] → [4, 3, 3]; ties go to the earliest.
  - Zero weights get 0. When Σw = 0, everything goes to order 0 (the lead).
  - Negative input raises `ValueError`.
  - A seeded randomized property: the result sums to the total, and every part is within 1 of the exact share.
- [ ] T023 [P] [US4] Integration tests in `backend/tests/integration/test_co_buyers_end.py`:
  - The spec example is settled in one entry.
  - A co-buyer with zero contribution gets nothing.
  - Landlord + Σ returns = escrow (SC-003), and the `rto_ending_returns` rows sum to `to_tenant`.
  - All memberships become `left_reason='ended'`, and both co-buyers can join a new agreement.
  - The ended cap table is frozen.
  - The `rto.agreement_ended` audit lists the returns, without phone numbers.
- [ ] T024 [US4] Implement:
  - `largest_remainder(total, weights, order)` in `backend/app/domain/rto.py` (research R5);
  - in `end_agreement` in `backend/app/services/rto.py`: one credit line per co-buyer's receipts (`payments.ensure_receipts_account`), `RtoEndingReturn` rows, and every live membership set to `left_at` = ending time with `left_reason='ended'`.
- [ ] T025 [US4] Add `EndingOut.returns` to `backend/app/api/rto.py`: every return for admins, only their own for a co-buyer, and `[]` for landlords.

---

## Phase 7: User Story 5 – Landlords and admins see the cap table (P2)

**Goal**: A read-only cap table for landlords, and an admin co-buyer desk with the payer on each split.

**Independent Test**: A landlord sees the cap table with names only. An admin adds a co-buyer from the desk and sees them in the cap table.

- [ ] T026 [P] [US5] API tests in `backend/tests/integration/test_co_buyers.py`:
  - Landlord items include `co_buyers` and `cap_table`, for their own agreements only, with no phone digits.
  - Admins see `payer` on every split and `unapplied_credit` on each live co-buyer.
- [ ] T027 [US5] Add co-buyers and the cap table to the landlord items in `backend/app/api/rto.py` (`/landlord/agreements`).
- [ ] T028 [P] [US5] Frontend types and calls in `frontend/src/lib/rto-types.ts` and `frontend/src/lib/rto.ts`: `CoBuyer`, `CapTable`, `CapTableRow`, `EndingReturn`, `payer` and `co_buyer_count`; the calls `addCoBuyer`, `removeCoBuyer` and `applyCredit(id, userId?)`.
- [ ] T029 [P] [US5] Build `frontend/src/components/rto/CapTable.tsx` and `CapTable.test.tsx`, covering the 75/25 example, the rounding note when `shares_sum_below_100`, an all-zero table, the unattributed row, and the "Lead" and "Removed" tags.
- [ ] T030 [P] [US5] Build `frontend/src/components/rto/CoBuyersPanel.tsx` and `CoBuyersPanel.test.tsx`, covering the add-by-phone form, the remove button with a reason (only on removable rows), and API error messages shown.
- [ ] T031 [US5] Wire up the pages:
  - `frontend/src/app/home/page.tsx`: the cap table, and the viewer's own return on an ended agreement, in `OwnershipCard.tsx`.
  - `frontend/src/app/landlord/page.tsx`: a cap table per agreement.
  - `frontend/src/app/admin/agreements/[id]/page.tsx`: the CoBuyersPanel, the cap table, and apply-credit per co-buyer.
  - `frontend/src/app/admin/agreements/actions.ts`: `addCoBuyer` and `removeCoBuyer`.
  - `frontend/src/components/rto/SplitHistory.tsx`: a Payer column when `payer` is present.

---

## Phase 8: Polish & cross-cutting

- [ ] T032 [P] Privacy test (SC-007) in `backend/tests/integration/test_co_buyers.py`: after adding, paying, removing, ending and the landlord view, no `rto.*` audit details, captured log, CLI output, co-buyer response or landlord response contains any party's phone digits.
- [ ] T033 [P] Update `README.md` (the phase table with 006 → done, a co-buying section, and the `add-co-buyer` / `remove-co-buyer` commands) and `ROADMAP.md` (006 → done, 007 next).
- [ ] T034 Run every check. Backend: `uv run ruff check .`, `uv run pytest`, and alembic downgrade to `0005_late_rules` and upgrade. Frontend: `npm run lint`, `npm run typecheck`, `npm test` and `npm run build`. Fix any failures.
- [ ] T035 Run quickstart scenarios 1–8 against the running stack on a scratch DB. Note the results in `specs/006-co-buying-cap-table/checklists/requirements.md`.

---

## Dependencies & Execution Order

- T001 → T002 → (T003, T004 and T007 in parallel) → T005 → T006 → T008 → US1 → US2 → US3 → US4 → US5 → Polish.
- Each story needs the one before it:
  - US2 needs membership routing (T005) and the co-buyers from US1.
  - US3 needs payer attribution (US2).
  - US4 needs the cap table (US3).
  - US5's views need every field.
- The frontend tasks T028–T030 can start any time after T004.
- Within each story, tests come first (they should fail), then the implementation.

## Parallel Examples

- Foundational: T003, T004 and T007 once T002 exists.
- US1: T009, T010 and T011 together, then T012 → T013.
- US2: T014 and T015 together, then T016.
- US3: T017, T018 and T019 together, then T020 → T021.
- US4: T022 and T023 together, then T024 → T025.
- US5: T026, T028, T029 and T030 together, then T027 and T031.
- Polish: T032 and T033 together, then T034 → T035.

## Requirement Coverage

| Requirement | Tasks |
|---|---|
| FR-001 | T002, T005, T008 |
| FR-002, FR-003 | T009–T013 |
| FR-004, FR-005, FR-007 | T005, T014–T016 |
| FR-006 | T014, T018 |
| FR-008 | T017–T020 |
| FR-009 | T014, T016 |
| FR-010 | T022–T025 |
| FR-011 | T019, T021, T025, T031 |
| FR-012 | T026, T027, T031 |
| FR-013 | T011, T013, T026, T030, T031 |
| FR-014 | T010, T013, T032 |
| FR-015 | T021, T029 |
| SC-001, SC-002 | T018 |
| SC-003 | T022, T023 |
| SC-004 | T019 |
| SC-005 | T008, T019 |
| SC-006 | T035 |
| SC-007 | T013, T032 |

## Implementation Strategy

The MVP is Phases 1–5 (US1–US3: co-buyers, attributed splits and the cap table). Then US4
(ending returns) and US5 (screens). Stop after Phase 8 for owner review and commit.
