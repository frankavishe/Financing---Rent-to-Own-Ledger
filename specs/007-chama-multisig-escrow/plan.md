# Implementation Plan: Chama Multi-Signature Escrow

**Branch**: `007-chama-multisig-escrow` | **Date**: 2026-12-16 | **Spec**: [spec.md](./spec.md)

**Input**: Feature specification from `specs/007-chama-multisig-escrow/spec.md`

## Summary

Give each land-pooling group (Chama) its own escrow pool in the ledger. Members pay in with their
own Chama control number through the existing mocked mobile-money intake. Money leaves the pool
only to a verified payee, and only when a quorum of admins other than the requester has approved
with a one-time code.

Migration `0007_chama`:
- creates `chamas`, `chama_admins`, `chama_members`, `payees`, `chama_deposits`,
  `chama_disbursement_requests`, `chama_decisions` and `chama_otps`;
- adds a nullable `chama_id` to `control_numbers` and `suspense_allocations`. The partial unique
  index on control numbers is split, so a person keeps one tenant number and gets one more per
  Chama (R2).

Ledger shape (R1):
- Each Chama has one liability pool account `2500-<hex>`, and each verified payee has a
  liability payable account `2400-<hex>`.
- A deposit is **Dr 1100 clearing / Cr pool**, the 003 receipt with the pool as the credited
  account.
- A disbursement is one entry, **Dr pool / Cr payee payable**, with source `disb:<request id>`.

`services/payments.py` routes a matched Chama control number to `chama.record_deposit` instead
of the RTO split, and gains `allocate_suspense_to_chama` (R3).

`services/chama.py` holds setup, membership, the payee registry, requests, OTP issue and check,
decisions, execution and expiry. Every state change takes a row lock on the Chama (R6). The pure
rules (quorum bounds, request outcome, available balance, code hashing) live in `domain/chama.py`
and are unit-tested first.

One-time codes go through a new SMS adapter with a mock outbox, and are stored only as an HMAC
(R7).

UI:
- members get `/chama` and `/chama/[id]` (pool, own contributions, requests, decide with a code,
  member panel for admins);
- platform admins get `/admin/chamas` and `/admin/payees`.

## Technical Context

**Language/Version**: Python 3.13 (backend); TypeScript 5 / Node 24, Next.js 16.5 (frontend)

**Primary Dependencies**: None new. Codes use the standard library (`secrets`, `hmac`).

**Storage**: PostgreSQL 16, migration `0007_chama`. Money is `BIGINT` shillings. Times are
`timestamptz` (UTC).

**Testing**: pytest against real Postgres `ledger_test` (rollback per test; separate connections
for the race tests); Vitest + Testing Library

**Target Platform**: Local dev on Windows 11 (PowerShell)

**Project Type**: Web application (frontend + backend)

**Performance Goals**:
- A Chama deposit webhook stays under 300 ms p95 locally (one extra insert, no split).
- A Chama page with 200 members, 5,000 deposits and 500 requests loads in under 500 ms: the
  contribution totals and approval counts are grouped queries.

**Constraints**:
- Pool ledger balance = Σ deposits − Σ executed disbursements, and never below zero (SC-004).
- Exactly one payout per request that reaches quorum, under concurrent approvals (SC-003).
- Available = pool − Σ amounts of live pending requests, checked under the Chama lock.
- A GET never writes (expiry is computed on read, R8).
- No phone numbers, payout destinations or codes in audit records, logs or CLI output.

**Scale/Scope**:
- Migration: 8 new tables and 2 altered tables.
- API: about 20 endpoints under `/chama` and `/payees`, plus 1 in `/payments`.
- CLI: 1 `chama` command group with 10 subcommands. Deposits reuse `simulate-payment`.
- Frontend: 4 new pages, 5 components and dashboard links.

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| Principle | Status | Notes |
|-----------|--------|-------|
| I. Immutable ledger | PASS | Deposits and payouts post only through `ledger.post_entry` and are balanced by the DB. `chama_deposits` and `chama_decisions` are append-only. Requests, memberships, payees and codes allow only guarded one-way updates (triggers). Pool balance and contributions are computed from the ledger and deposit rows, never stored (R4). |
| II. Integer money | PASS | Amounts are whole TZS `BIGINT` with CHECK > 0. This phase has no ratios: contributions are shown as amounts, and shares come in 008. |
| III. Auditability | PASS | Every entry has a source: `<provider>:<txn>`, `alloc:<event>` or `disb:<request>`. Every setup change, decision, failed code attempt, cancellation, expiry and execution is audited (`chama.*`, `payees.*`). Ingestion stays idempotent on the provider reference. |
| IV. Test-first | PASS | Unit tests come first for quorum bounds, request outcome, available balance and code checking. DB tests cover the triggers, indexes and checks. Integration tests cover deposits and replays, the approval race (two connections), the available-balance race, rejection, expiry, revocation and privacy. The 001–006 suites run unchanged. |
| V. Small vertical slice | PASS | Migration → domain → service → API → CLI → UI, demoable through the quickstart. No subdivision, vault, refunds, real SMS or bank transfers. |
| VI. Adapters | PASS | A new `SmsSender` adapter with a mock. Payments still go through `PaymentProvider`. No provider shapes reach the domain code. |
| VII. Security & privacy | PASS | Role- and membership-based access. Codes are stored as HMAC-SHA256 and shown only in the dev outbox. Payout destinations are masked outside platform-admin views. A phone number is only an input. |
| Stack & workflow | PASS | Same stack. PowerShell quickstart. The agent does not commit, and pauses after the plan and tasks. |

Post-design re-check: PASS.
- `control_numbers` gains a column and its unique index is split. The 0003 guard still allows
  only `is_active` to change, so numbers stay immutable.
- `ingest` gains one branch, and allocation gains a sibling function. The 003 idempotency layers
  are unchanged.

## Requirement coverage

| FR | Design |
|---|---|
| FR-001, FR-002 | `create_chama`, `add_admin`, `remove_admin`, `set_quorum` with `domain.validate_quorum` (2 ≤ M ≤ admins − 1) under the Chama lock (R5) |
| FR-003 | `add_member` and `remove_member` (Chama admins); `chama_members` partial unique index (R10) |
| FR-004 | Pool account `2500-<hex>` created in `create_chama` (R1) |
| FR-005 | `issue_chama_control_number` on join; deactivated on removal (R2) |
| FR-006, FR-007 | `ingest` → `record_deposit`, with the 003 idempotency and signature checks (R3) |
| FR-008 | `allocate_suspense_to_chama` (R3) |
| FR-009, FR-010 | `payees` registry, platform-admin only; `mask_destination` (R1, data model) |
| FR-011, FR-012 | `create_request` with `domain.available_balance` under the lock (R6) |
| FR-013 | `issue_otp` and `chama_otps`: 5 minutes, 5 attempts, single use, HMAC, never for the requester (R7) |
| FR-014, FR-015 | `decide` (approve or reject with a code; the requester is refused; one decision per admin) (R9) |
| FR-016 | `decide` → `domain.request_outcome` → `_execute` (one `disb:` entry) (R1, R6) |
| FR-017 | Rejection rule, 7-day expiry, `cancel_request` (R8, R9) |
| FR-018 | Payee check at execution; `revoke_payee` cancels pending requests (R9) |
| FR-019–FR-021 | `GET /chama/{id}` view model with role-based fields (contracts) |
| FR-022 | `record_audit` actions listed in data-model.md |
| FR-023 | Computed figures only (R4) |
| FR-024 | `chama` CLI group (contracts) |

## Project Structure

### Documentation (this feature)

```text
specs/007-chama-multisig-escrow/
├── spec.md
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── contracts/api.md
├── checklists/requirements.md
└── tasks.md            # next: /speckit-tasks
```

### Source Code (new and changed)

```text
backend/
├── alembic/versions/0007_chama.py           # 8 tables, guards, control_numbers/suspense_allocations.chama_id
├── app/
│   ├── adapters/sms/{__init__,base,mock}.py # SmsSender protocol + MockSmsSender (dev outbox)
│   ├── core/config.py                       # + otp_secret (dev default refused in production)
│   ├── domain/chama.py                      # validate_quorum, request_outcome, available_balance,
│   │                                        #   hash_code/check_code, mask_destination, constants
│   ├── domain/ledger.py                     # + SourceType.CHAMA_DISBURSEMENT
│   ├── models/chama.py                      # Chama, ChamaAdmin, ChamaMember, Payee, ChamaDeposit,
│   │                                        #   DisbursementRequest, ChamaDecision, ChamaOtp
│   ├── models/payments.py                   # + ControlNumber.chama_id, SuspenseAllocation.chama_id
│   ├── services/chama.py                    # setup, membership, payees, deposits, requests, OTP,
│   │                                        #   decisions, execution, expiry, views
│   ├── services/payments.py                 # ingest routing, issue_chama_control_number,
│   │                                        #   allocate_suspense_to_chama
│   ├── schemas/chama.py
│   ├── api/chama.py                         # /chama/*, /payees/*
│   ├── api/payments.py                      # + POST /payments/events/{id}/allocate-chama
│   ├── main.py                              # include chama router
│   └── cli.py                               # + chama {create,add-admin,remove-admin,add-member,add-payee,
│                                            #   verify-payee,revoke-payee,list-requests,expire-requests,sms-outbox}
└── tests/
    ├── conftest.py                          # make_chama, make_payee helpers
    ├── unit/test_chama_rules.py
    └── integration/{test_chama_db.py,test_chama_setup.py,test_chama_deposits.py,
        test_chama_disbursements.py,test_chama_privacy.py} (+ cases in test_cli.py, test_payments_api.py)

frontend/src/
├── lib/chama-types.ts, lib/chama.ts
├── app/chama/page.tsx                       # my Chamas
├── app/chama/[id]/page.tsx, app/chama/actions.ts
├── app/admin/chamas/page.tsx, app/admin/payees/page.tsx, actions
├── app/dashboard/page.tsx                   # links for chama roles and platform admins
└── components/chama/{PoolCard,RequestsTable,DecisionForm,MembersPanel,PayeeForm}.tsx + tests

.env.example                                  # + OTP_SECRET
README.md, ROADMAP.md                         # 007 → done (during implement)
```

**Structure Decision**: The same two-project web app. The Chama rules are a pure domain module.
`services/chama.py` owns all Chama state, and `services/payments.py` reaches it only through
`record_deposit` and `allocate_suspense_to_chama`. The SMS mock sits behind an adapter, like the
payment provider.

## Complexity Tracking

No violations.
