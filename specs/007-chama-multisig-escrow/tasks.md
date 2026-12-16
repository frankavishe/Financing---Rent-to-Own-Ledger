# Tasks: Chama Multi-Signature Escrow

**Input**: Design documents from `specs/007-chama-multisig-escrow/`
**Prerequisites**: plan.md, spec.md, research.md, data-model.md, contracts/api.md, quickstart.md

**Tests**: Included. Constitution IV requires tests first for ledger posting, quorum and approval
rules, one-time codes and the DB-level guarantees.

## Format: `[ID] [P?] [Story] Description`

---

## Phase 1: Setup

- [ ] T001 Confirm the Phase 006 baseline is green. The DB is up, `uv run pytest` and `uv run ruff check .` pass in `backend/`, and `npm test` passes in `frontend/`.
- [ ] T002 [P] Add `otp_secret: str = Field(default=DEV_OTP_SECRET, min_length=16)` to `backend/app/core/config.py`. Extend `_no_dev_secret_in_production` so it also refuses the dev OTP secret in production. Add `OTP_SECRET=` with a comment to `.env.example`.
- [ ] T003 [P] Add `CHAMA_DISBURSEMENT = "chama_disbursement"` to `SourceType` in `backend/app/domain/ledger.py`.

---

## Phase 2: Foundational (blocks all stories)

- [ ] T004 Write the migration `backend/alembic/versions/0007_chama.py` (revises `0006_co_buyers`) per data-model.md.
  - `chamas`:
    - `name varchar(120)`, 3–120 characters, with a unique index on `lower(name)`;
    - `quorum smallint` CHECK `quorum >= 2`;
    - `pool_account_id` FK → ledger_accounts, NOT NULL UNIQUE;
    - created_at and the actor columns;
    - a guard trigger: no DELETE, and UPDATE may change only `quorum`.
  - `chama_admins` and `chama_members`:
    - id, chama_id FK (ON DELETE RESTRICT), user_id FK, added_at, added_by_*, removed_at, removed_by_*;
    - a partial unique index `(chama_id, user_id) WHERE removed_at IS NULL`;
    - CHECK `(removed_at IS NULL) = (removed_by_type IS NULL)`;
    - a guard trigger: no DELETE, and the only UPDATE allowed is the one-time removal (`OLD.removed_at IS NULL`, other columns unchanged).
  - `payees`:
    - `name varchar(120)` (3–120 characters);
    - `kind` CHECK IN (`land_seller`, `surveyor`);
    - `destination_kind` CHECK IN (`mobile_money`, `bank_account`);
    - `destination varchar(64)`, `destination_masked varchar(32)`;
    - `verified_at` and verified_by_*;
    - `revoked_at`, revoked_by_* and `revoke_reason varchar(500)`;
    - `payable_account_id` FK, NULL UNIQUE;
    - created_at and created_by_*;
    - a guard trigger: no DELETE; name, kind and the destination columns are immutable; `verified_*` and `payable_account_id` are set once; `revoked_*` are set once, and only after `verified_at`.
  - `chama_deposits`:
    - chama_id, member_user_id;
    - `payment_event_id` UNIQUE and `journal_entry_id` UNIQUE;
    - `amount bigint` CHECK > 0;
    - `via` CHECK IN (`receipt`, `allocation`);
    - created_at;
    - an index on `(chama_id, member_user_id)`;
    - `forbid_mutation()` row and TRUNCATE triggers.
  - `chama_disbursement_requests`:
    - chama_id, payee_id;
    - `amount bigint` CHECK > 0;
    - `purpose varchar(500)` (3–500 characters);
    - requested_by_id;
    - created_at, `expires_at` with CHECK `expires_at = created_at + interval '7 days'`;
    - `status` CHECK IN (`pending`, `executed`, `rejected`, `expired`, `cancelled`);
    - closed_at, and `close_reason` CHECK IN (`quorum_reached`, `quorum_unreachable`, `expired`, `requester_cancelled`, `admin_removed`, `payee_revoked`);
    - `journal_entry_id` UNIQUE NULL;
    - CHECK `(status = 'pending') = (closed_at IS NULL)` and CHECK `(status = 'executed') = (journal_entry_id IS NOT NULL)`;
    - an index on `(chama_id, status)`;
    - a guard trigger: no DELETE, and only pending rows may change, and only status, closed_at, close_reason and journal_entry_id.
  - `chama_decisions`:
    - request_id, admin_user_id;
    - `decision` CHECK IN (`approve`, `reject`);
    - `reason varchar(500)`, required (3–500 characters) when `reject`;
    - decided_at;
    - UNIQUE `(request_id, admin_user_id)`;
    - `forbid_mutation()` triggers;
    - an insert trigger that raises when `admin_user_id` equals the request's `requested_by_id`.
  - `chama_otps`:
    - request_id, admin_user_id;
    - `code_hmac char(64)`;
    - issued_at, expires_at;
    - `attempts smallint DEFAULT 0` CHECK 0–5;
    - used_at, superseded_at;
    - a partial unique index `(request_id, admin_user_id) WHERE used_at IS NULL AND superseded_at IS NULL`;
    - a guard trigger: no DELETE, `attempts` may only increase, and `used_at` and `superseded_at` are set once.
  - `control_numbers.chama_id`: a uuid NULL FK → chamas.
    - Drop `uq_control_numbers_active_tenant` and recreate it with `AND chama_id IS NULL`.
    - Add `uq_control_numbers_active_chama_member` on `(tenant_user_id, chama_id) WHERE is_active AND chama_id IS NOT NULL`.
  - `suspense_allocations.chama_id`: a uuid NULL FK. Drop and recreate the 0003 append-only trigger around the ALTER, if needed.
  - TRUNCATE guards on every new table.
  - A downgrade that reverses all of this and refuses if any `control_numbers.chama_id` is set.
- [ ] T005 [P] Write the models in `backend/app/models/chama.py`: `Chama`, `ChamaAdmin`, `ChamaMember`, `Payee`, `ChamaDeposit`, `DisbursementRequest`, `ChamaDecision` and `ChamaOtp`, with relationships (`Chama.admins` and `.members` live-only selectin, `DisbursementRequest.decisions` and `.payee`). Add `ControlNumber.chama_id` and `SuspenseAllocation.chama_id` to `backend/app/models/payments.py`. Export everything from `backend/app/models/__init__.py`.
- [ ] T006 [P] Write the unit tests first, in `backend/tests/unit/test_chama_rules.py`:
  - `validate_quorum`: (2,3) ok; (2,2), (1,3) and (3,3) refused; (3,4) ok.
  - `request_outcome(quorum, eligible, approvals, rejections)`: pending, execute and reject, including the 2-of-3 single rejection, the 2-of-4 needing two rejections, and approvals ≥ quorum taking priority.
  - `effective_status`: pending past `expires_at` becomes expired, and terminal statuses are unchanged.
  - `available_balance`: pool − Σ pending, ignoring overdue requests, never negative.
  - `hash_code` / `check_code`: bound to request and admin, constant-time, rejects a code from another request or admin.
  - `generate_code`: always 6 digits.
  - `mask_destination`: `•••• 123`; a bank account shows its last 3 characters.
  - `validate_destination`: +255/07/06 phone formats via `domain/phone.py`; a bank account is 6–34 alphanumerics.
- [ ] T007 Implement `backend/app/domain/chama.py` so T006 passes. Constants: `MIN_QUORUM = 2`, `REQUEST_TTL = timedelta(days=7)`, `OTP_TTL = timedelta(minutes=5)`, `OTP_MAX_ATTEMPTS = 5`, `POOL_PREFIX = "2500-"`, `PAYABLE_PREFIX = "2400-"`. It defines `Outcome` and `RequestStatus` StrEnums. Pure functions only: no DB, no settings (the secret is passed in).
- [ ] T008 [P] Write the SMS adapter in `backend/app/adapters/sms/{__init__,base,mock}.py`. The `SmsSender` Protocol has `send(to_phone: str, to_name: str, message: str) -> None`. `MockSmsSender` keeps an in-memory deque (max 200, newest first) of `{to_masked, to_name, message, sent_at}`. It stores the masked phone only and never logs. Add `get_sms_sender()` (a module singleton) and `clear()` for tests.
- [ ] T009 [P] Write `backend/app/schemas/chama.py` per contracts/api.md: `PartyOut`, `PayeeOut` (the `destination` field is optional and set only for platform admins), `DecisionOut`, `RequestOut`, `ChamaSummary`, `ChamaDetail`, `MyMembershipOut`, `DepositOut`, `MemberRowOut`, the inputs `CreateChamaIn`, `PhoneIn`, `QuorumIn`, `CreateRequestIn`, `CodeIn`, `RejectIn`, `CreatePayeeIn`, `RevokeIn`, `AllocateChamaIn`, and `OtpSentOut`. Money uses the existing `Money` shape.
- [ ] T010 Create the `backend/app/services/chama.py` skeleton:
  - error classes mapped in the contract (`ChamaNotFound`, `NotChamaAdmin`, `QuorumOutOfBounds`, `AlreadyAdmin`, `AlreadyMember`, `RoleMissing`, `RequesterCannotDecide`, `RequestNotPending`, `AlreadyDecided`, `InsufficientAvailable`, `PayeeNotVerified`, `InvalidCode`, `CodeLocked`, …);
  - `_lock_chama(db, chama_id)` (`select(Chama).where(...).with_for_update()`, the pattern in `services/rto.py:214`);
  - `pool_balance`, `reserved`, `available` (via `ledger.balances_for` and `domain.available_balance`);
  - `_persist_expired(db, chama, now)`, called under the lock by every write.

  Then add the core payee functions `add_payee` and `verify_payee` (creates the `2400-<hex>` liability "Payable to payee – <name>" via `ledger.create_account`, audit `payees.added` / `payees.verified` without the destination). US3 needs these before the full registry in US5.
- [ ] T011 Add the router skeleton `backend/app/api/chama.py` (`/chama` and `/payees` routers, with an error-to-HTTP mapping helper) and include it in `backend/app/main.py`. Add conftest helpers in `backend/tests/conftest.py`:
  - `make_chama(db, admins=3, quorum=2, name=...)`, which creates chama_admin users with distinct phones and returns `(chama, admin_users)`;
  - `make_chama_member(db, chama, phone, name)`, which returns `(user, control_number)`;
  - `make_payee(db, verified=True)`;
  - `fund_chama(client, number, amount, txn)`, which reuses `simulate`.
- [ ] T012 [P] Write DB integration tests in `backend/tests/integration/test_chama_db.py` (raw SQL). They check that each of these fails:
  - DELETE on chamas, admins, members, payees or requests;
  - a quorum of 1;
  - a second live admin or member row;
  - a double removal;
  - changing a payee's destination;
  - revoking before verifying;
  - an executed request without an entry;
  - changing a terminal request;
  - a decision by the requester;
  - a duplicate decision;
  - UPDATE or DELETE of deposits or decisions;
  - decreasing OTP attempts;
  - two live codes for one admin and request;
  - two active Chama numbers for one (member, chama).

  They also check that a tenant number and a Chama number can both be active for the same user. Finally, an upgrade, downgrade and upgrade on a scratch DB (`scratch_database`) succeeds.
- [ ] T013 Run the 001–006 suites against the migrated schema. Nothing may change behavior, including `issue_control_number` with the split index.

---

## Phase 3: User Story 1 – A platform admin sets up a Chama with its admins and quorum (P1)

**Goal**: Chamas with ≥ 3 admins, a 2 ≤ M ≤ admins − 1 quorum, members with their own control numbers.
**Independent test**: create a 2-of-3 Chama, add two members, check the zero pool, one control number each, and the audit rows.

- [ ] T014 [P] [US1] Write the service tests in `backend/tests/integration/test_chama_setup.py`:
  - create (pool account `2500-…` at 0, audit `chama.created`);
  - quorum and admin-count refusals;
  - an admin without `chama_admin` refused;
  - a duplicate admin phone refused;
  - a duplicate name (case-insensitive) refused;
  - add-admin, then remove-admin refused when admins − 1 < quorum + 1;
  - set-quorum bounds;
  - add-member issues exactly one Chama control number (and a member's existing tenant number stays active);
  - a duplicate member refused;
  - a member without `chama_member` or `chama_admin` refused;
  - remove-member deactivates the number and a re-add issues a new one;
  - non-admins (a member, another Chama's admin, a tenant) refused for membership changes.
- [ ] T015 [P] [US1] Write the API tests in the same file for `POST /chama`, `/admins`, `/admins/{user_id}/remove`, `/quorum`, `/members` and `/members/{user_id}/remove`: status codes and messages exactly as in contracts/api.md, 404 for a non-visible Chama, and no phone digits in any response body.
- [ ] T016 [US1] Implement the service in `backend/app/services/chama.py`:
  - `create_chama` (creates the pool account `2500-<id hex[:12]>` "Chama escrow – <name>" with no owner, and the admin rows);
  - `add_admin`, `remove_admin` (calls `_reevaluate_pending`, which US4 fills in; a no-op stub for now), `set_quorum`;
  - `add_member`, `remove_member`.

  All writes run under `_lock_chama` and write `chama.*` audits with ids, never phone numbers. `chama.quorum_changed` records `{"from": old, "to": new}`, and admin and member changes record the resulting counts (constitution III). Add `issue_chama_control_number(db, member, chama, actor)` to `backend/app/services/payments.py`, reusing `generate_control_number` and the retry loop, with `receipts_account_id = chama.pool_account_id`. Add `deactivate_chama_control_number`.
- [ ] T017 [US1] Implement the endpoints in `backend/app/api/chama.py`: `POST /chama` (platform_admin), admin and quorum changes (platform_admin), and member changes (live admins of that Chama, via a `require_chama_admin` dependency). Phone inputs are normalized with `domain/phone.py`.
- [ ] T018 [P] [US1] Add the CLI commands `chama create|add-admin|remove-admin|add-member` to `backend/app/cli.py` (an argparse subgroup `chama`). The outputs follow the contract, a refusal exits 1, and no phone number is ever printed. Add cases to `backend/tests/integration/test_cli.py`.
- [ ] T019 [P] [US1] Add `frontend/src/lib/chama-types.ts` (types mirroring contracts/api.md) and `frontend/src/lib/chama.ts` (server-side fetchers: `listChamas`, `getChama`, `listPayees`).
- [ ] T020 [US1] Add the frontend pages:
  - `frontend/src/app/admin/chamas/page.tsx` plus `actions.ts` (platform_admin): a create form (name, admin phones, quorum), the list with quorum and counts, and admin and quorum management.
  - `frontend/src/components/chama/MembersPanel.tsx` plus `MembersPanel.test.tsx` (add by phone, remove, show contribution totals, which read 0 until US2 and US6 provide them).
  - A minimal `frontend/src/app/chama/[id]/page.tsx` (name, admins, quorum, and MembersPanel for admins) plus `frontend/src/app/chama/actions.ts` (add and remove member).
  - Links on `frontend/src/app/dashboard/page.tsx`: "My Chamas" for the chama_admin and chama_member roles, and "Chamas" and "Payees" for platform_admin.

---

## Phase 4: User Story 2 – Members deposit into the pool with their control number (P1)

**Goal**: deposits through the 003 intake land in the Chama pool, attributed to the member, idempotently.
**Independent test**: simulate a payment on a member's Chama number, then replay it.

- [ ] T021 [P] [US2] Write the tests in `backend/tests/integration/test_chama_deposits.py`:
  - a matched payment produces one entry (Dr 1100 / Cr pool), one `chama_deposits` row (`via='receipt'`), a pool and contribution of 500,000, no RTO split, and audit `chama.deposit_recorded`;
  - a replay with the same txn changes nothing;
  - a bad signature records nothing;
  - a member of two Chamas credits only the referenced one;
  - a deposit via a deactivated (removed member) number goes to suspense;
  - allocating suspense to a Chama member produces Dr 2900 / Cr pool, a `via='allocation'` row, and `suspense_allocations.chama_id` set;
  - a double allocation, tenant or Chama, is refused (shared `alloc:` key);
  - allocation to a non-member is refused;
  - the pool ledger balance equals Σ deposits.
- [ ] T022 [US2] In `backend/app/services/payments.py::ingest`, after the event insert: if `control.chama_id` is set, call `chama_service.record_deposit(db, event=event, control=control)` instead of `rto_service.split_for_event`. Implement `record_deposit` in `services/chama.py`: it inserts the deposit row and the audit, without the Chama lock. Add `allocate_suspense_to_chama(db, event_id, chama, member, note, actor)` in `services/payments.py`, mirroring `allocate_suspense`: it posts Dr 2900 / Cr pool with `source_ref=f"alloc:{event.id}"`, inserts the allocation row with `chama_id`, then calls `record_deposit(via="allocation")`.
- [ ] T023 [US2] Add the endpoint `POST /payments/events/{id}/allocate-chama` (platform_admin) to `backend/app/api/payments.py` per the contract. Add an API test case in `backend/tests/integration/test_payments_api.py`.
- [ ] T024 [P] [US2] Add a "Chama member" target to the existing allocate form in `frontend/src/components/payments/AllocateForm.tsx`: pick a Chama, then a member. Wire it in the `/admin/payments` actions. Update or add a test.

---

## Phase 5: User Story 3 – Admins approve a disbursement to a verified payee by quorum (P1)

**Goal**: money leaves the pool only to a verified payee, after quorum approvals with one-time codes from admins other than the requester.
**Independent test**: with a 10,000,000 pool and 2-of-3, request 8,000,000; two other admins approve with codes; check one payout entry and a 2,000,000 pool.

- [ ] T025 [P] [US3] Write the tests in `backend/tests/integration/test_chama_disbursements.py`:
  - create reserves (available 2,000,000, pool 10,000,000);
  - over-available refused, with `available` in the body;
  - an unverified or revoked payee refused;
  - a non-admin or another Chama's admin refused;
  - the amount and purpose are validated;
  - OTP issue: refused for the requester; the mock outbox gets a code; a second issue supersedes the first;
  - approve with a wrong code decrements attempts, and the 5th failure locks (`chama.otp_failed` / `chama.otp_locked` audits);
  - an expired code is refused, by calling `decide(..., now=issued_at + 6 min)`;
  - a code reused after success is refused;
  - a code from another request or admin is refused;
  - an approval is recorded, and the second admin's approval executes: one entry Dr pool 8,000,000 / Cr payable, `source_ref='disb:<id>'`, status `executed`, `close_reason='quorum_reached'`, `entry_no` set, audits;
  - the requester's approve is refused with "You created this request; other admins must approve it";
  - a double decision by the same admin is refused.
- [ ] T026 [P] [US3] Write the race tests in the same file, using separate connections as in `test_co_buyers.py`: two admins approve at the same time when either would complete the quorum, giving exactly one entry; and two concurrent requests that together exceed the available amount, where exactly one succeeds.
- [ ] T027 [US3] Implement the service in `backend/app/services/chama.py`:
  - `create_request`: lock, persist expired, check the payee is verified, check `amount ≤ available`, insert, audit.
  - `issue_otp(db, chama_id, request_id, admin, sms)`: lock; check the request is pending, the admin is not the requester and hasn't decided; supersede any live code; generate the code; store `hash_code(settings.otp_secret, …)`; send via `SmsSender` with the message format from the contract; audit `chama.otp_issued` without the code.
  - `decide(db, chama_id, request_id, admin, decision, code, reason)`: lock; persist expired; check pending, eligible and not yet decided; verify the code (increment attempts on failure and commit the failure before raising); mark it used; insert the decision; count the approvals and rejections of live eligible admins; `domain.request_outcome` → `_execute` or `_close(rejected, 'quorum_unreachable')`.
  - `_execute`: re-check the payee is verified (otherwise close cancelled `payee_revoked` and raise) and the pool is sufficient; `ledger.post_entry(Dr pool / Cr payable, source_type=CHAMA_DISBURSEMENT, source_ref=f"disb:{id}", commit=False)`; set executed.

  Every public function here takes an optional `now: datetime | None = None` (research R8).
- [ ] T028 [US3] Implement the endpoints `POST /chama/{id}/requests`, `/requests/{rid}/otp`, `/approve` and `/reject`, plus `GET /chama/dev/sms-outbox` (any signed-in user sees the messages sent to them, and platform_admin sees all; 404 unless `settings.simulator_enabled`), in `backend/app/api/chama.py`. Add the CLI `chama list-requests` in `backend/app/cli.py`, with test cases in `test_cli.py`.
- [ ] T029 [P] [US3] Write the frontend components and tests in `frontend/src/components/chama/`:
  - `PoolCard.tsx`: pool, reserved, available and total disbursed, in TZS via `lib/money.ts`.
  - `RequestsTable.tsx`: payee, amount, purpose, status badge, approvals "1 of 2", requester and dates.
  - `DecisionForm.tsx`: "Send me a code", a 6-digit input, Approve, and Reject with a reason. It's hidden when `my_role` is `requester` or `decided`.
- [ ] T030 [US3] Extend `frontend/src/app/chama/[id]/page.tsx` and `frontend/src/app/chama/actions.ts`: PoolCard, a new-request form for admins (amount, verified payee picker with masked destinations, purpose), RequestsTable with DecisionForm, and a dev-only "SMS inbox (dev)" box showing the caller's latest code messages from `GET /chama/dev/sms-outbox`.

---

## Phase 6: User Story 4 – Rejected and expired requests release the reserved funds (P2)

**Goal**: stalled requests never lock the pool.
**Independent test**: a 2-of-3 single rejection closes the request; expiry and cancellation release the reserve.

- [ ] T031 [P] [US4] Write the tests in `backend/tests/integration/test_chama_disbursements.py` (a US4 section):
  - 2-of-3: one rejection gives `rejected` / `quorum_unreachable`, no entry, the reserve released, and the reason in the audit;
  - 2-of-4: the first rejection keeps it pending, the second rejects it;
  - a reject without a reason is refused;
  - an overdue request is tested by passing `now = created_at + 7 days + 1 s` to the service. For the API-level GET check, insert a request row directly with a past `created_at`/`expires_at` (INSERT is allowed by the guard). It shows `expired` on GET, which writes nothing (assert no audit row), and is persisted by the next write and by `chama expire-requests`;
  - deciding on an overdue request is refused;
  - the requester's cancel works and others' cancel is refused;
  - removing an admin such that eligible < quorum cancels the pending request (`admin_removed`), and removing the requester cancels theirs;
  - decisions on terminal requests are refused.
- [ ] T032 [US4] Implement `cancel_request`, `expire_requests(db, now)` (all Chamas, each under its lock) and `_reevaluate_pending` (filling the T016 stub) in `backend/app/services/chama.py`. Add the endpoint `POST /chama/{id}/requests/{rid}/cancel` and the CLI `chama expire-requests`. Show the cancel button for the requester in `RequestsTable` and update its test.

---

## Phase 7: User Story 5 – A platform admin maintains the verified payee registry (P2)

**Goal**: only platform admins add, verify and revoke payees, and destinations stay masked.
**Independent test**: add a payee, a request to it is refused, verify it, the request is allowed, revoke it, and the pending request is cancelled.

- [ ] T033 [P] [US5] Write the tests in `backend/tests/integration/test_chama_payees.py`:
  - add → `unverified` with the masked destination stored; invalid destinations refused;
  - verify creates `2400-…` once;
  - revoke requires verified, and cancels pending requests (`payee_revoked`);
  - verify after revoke is refused;
  - a Chama admin, member or tenant is refused for add, verify and revoke;
  - `GET /payees?status=verified` for a Chama admin omits `destination`, while a platform admin sees it;
  - no destination in any audit detail.
- [ ] T034 [US5] Implement `revoke_payee` (cascades to pending requests under each affected Chama lock) and `list_payees` in `backend/app/services/chama.py`. Add the endpoints `GET/POST /payees`, `/payees/{id}/verify` and `/payees/{id}/revoke`, and the CLI `chama add-payee|verify-payee|revoke-payee`, with test cases in `test_cli.py`.
- [ ] T035 [P] [US5] Add `frontend/src/app/admin/payees/page.tsx` plus actions, and `frontend/src/components/chama/PayeeForm.tsx` plus `PayeeForm.test.tsx`: add a payee (name, kind, destination kind, destination), and a list with status and verify/revoke buttons (revoke asks for a reason).

---

## Phase 8: User Story 6 – Members see the pool, their contributions and the disbursement history (P2)

**Goal**: transparent, role-appropriate views computed from the ledger.
**Independent test**: two members with deposits, one executed and one pending request; each member sees only their own deposits; admins see the totals.

- [ ] T036 [P] [US6] Write the tests in `backend/tests/integration/test_chama_privacy.py`:
  - `GET /chama` lists only the caller's Chamas (all of them for a platform admin);
  - `GET /chama/{id}` gives a member the pool figures, their own `my_membership.deposits` only, `members: null`, and all requests with approval counts;
  - an admin sees the `members` totals;
  - a non-member gets 404;
  - SC-004: pool ledger balance = Σ deposits − Σ executed for a randomized sequence of deposits, executions, rejections and expiries, and the trial balance stays balanced (`trial_balance_ok`);
  - SC-006: after a full flow, no API response, `chama.*`/`payees.*` audit detail, captured log or CLI output (the dev outbox endpoint excepted) contains any user's phone digits, a payee destination or an issued code.
- [ ] T037 [US6] Complete the view building in `backend/app/services/chama.py` (`chama_summary`, `chama_detail(viewer)`: grouped contribution query, approvals per request in one query, `my_role`, effective status) and the `GET /chama` and `GET /chama/{id}` endpoints. Add `frontend/src/app/chama/page.tsx` (the "My Chamas" list with pool and available amounts). Show "My contributions" (total plus a deposits table and the control number with how-to-pay text) on `frontend/src/app/chama/[id]/page.tsx`. Times use the Dar es Salaam formatter in `frontend/src/lib/money.ts`.

---

## Phase 9: Polish & cross-cutting

- [ ] T038 [P] Update `README.md` (the phase table with 007 → done, a Chama escrow section, `OTP_SECRET`, and the `chama …` CLI commands) and `ROADMAP.md` (007 → done, 008 next).
- [ ] T039 Run every check. Backend: `uv run ruff check .`, `uv run pytest`, and alembic downgrade to `0006_co_buyers` and upgrade. Frontend: `npm run lint`, `npm run typecheck`, `npm test` and `npm run build`. Fix any failures.
- [ ] T040 Run quickstart scenarios 1–10 against the running stack on a scratch DB. Note the results in `specs/007-chama-multisig-escrow/checklists/requirements.md`.

---

## Dependencies & Execution Order

- T001 → (T002, T003) → T004 → (T005, T006, T008, T009 in parallel) → T007 → T010 → T011 → T012 → T013 → US1 → US2 → US3 → US4, US5, US6 → Polish.
- How the stories depend on each other:
  - US2 needs members and control numbers (US1).
  - US3 needs a funded pool (US2) and the core payee functions (T010).
  - US4 builds on US3's requests and decisions.
  - US5 builds on T010, and its revocation cascade needs US3 requests.
  - US6 needs data from US2 and US3.
  - US4, US5 and US6 can proceed in parallel once US3 is done.
- Within each story, the tests come first (they should fail), then the service, the API, the CLI and the UI.

## Parallel Examples

- Setup: T002 and T003.
- Foundational: T005, T006, T008 and T009 once T004 exists. T012 runs alongside T010 and T011.
- US1: T014, T015, T018 and T019 together, then T016 → T017 → T020.
- US2: T021 and T024 together, then T022 → T023.
- US3: T025, T026 and T029 together, then T027 → T028 → T030.
- After US3: T031, T033 and T036 together, then T032, T034/T035 and T037.
- Polish: T038, then T039 → T040.

## Requirement Coverage

| Requirement | Tasks |
|---|---|
| FR-001, FR-002 | T004, T006, T007, T014–T017, T020 |
| FR-003 | T014–T018, T020 |
| FR-004 | T004, T016 |
| FR-005 | T004, T012, T014, T016 |
| FR-006, FR-007 | T021, T022 |
| FR-008 | T021–T024 |
| FR-009 | T010, T033–T035 |
| FR-010 | T006, T033, T036 |
| FR-011, FR-012 | T025–T027, T030 |
| FR-013 | T006, T008, T025, T027, T028 |
| FR-014, FR-015 | T004, T012, T025, T027, T029 |
| FR-016 | T025–T027 |
| FR-017 | T031, T032 |
| FR-018 | T027, T031, T033, T034 |
| FR-019–FR-021 | T036, T037 |
| FR-022 | T014, T021, T025, T031, T033, T036 |
| FR-023 | T036, T037 |
| FR-024 | T018, T028, T032, T034 |
| SC-001 | T025, T033 |
| SC-002 | T021 |
| SC-003 | T026 |
| SC-004 | T021, T036 |
| SC-005 | T040 |
| SC-006 | T036 |

## Implementation Strategy

The MVP is Phases 1–5 (US1–US3: setup, deposits and quorum-approved disbursement), which
together deliver the module's core promise. Then come US4 (rejection and expiry), US5 (the
payee registry screens and revocation) and US6 (the member views and privacy sweep). Stop after
Phase 9 for owner review and commit.
