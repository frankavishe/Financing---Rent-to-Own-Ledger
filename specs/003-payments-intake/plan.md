# Implementation Plan: Payments Intake (Mocked Mobile Money + Control Numbers)

**Branch**: `003-payments-intake` | **Date**: 2026-12-15 | **Spec**: [spec.md](./spec.md)

**Input**: Feature specification from `specs/003-payments-intake/spec.md`

## Summary

Turn mobile-money payment notifications into ledger entries.

Migration `0003_payments` adds three tables, extends the journal source types and seeds `2900`:
- `control_numbers`: one active number per tenant, 12 digits with a Luhn check digit
- `payment_events`: append-only; UNIQUE (provider, provider_txn_id) provides idempotency
- `suspense_allocations`: append-only; UNIQUE (payment_event_id) means one allocation per event
- extends the `journal_entries` source types with `mobile_money_receipt` and `suspense_allocation`
- seeds the account `2900` Unallocated receipts

A provider adapter (`app/adapters/payments/`) verifies the HMAC signature and translates the mock
provider's JSON into a provider-independent `InboundPayment`. Nothing past the adapter sees the
provider's shape.

`services/payments.py` is the only intake path. For each payment it:
1. dedupes
2. matches the control number
3. posts through the existing `services.ledger.post_entry`: D 1100 / C the tenant's receipts
   account, or D 1100 / C 2900 for suspense
4. records the event

Admins allocate suspense (D 2900 / C receipts). A dev-only simulator signs a mock notification and
sends it down the same path.

The FastAPI router `/payments/*`, the operator CLI commands, a tenant `/payments` page and an admin
`/admin/payments` desk complete the slice.

## Technical Context

**Language/Version**: Python 3.13 (backend); TypeScript 5 / Node 24, Next.js 16.5 (frontend)

**Primary Dependencies**: No new dependencies. HMAC comes from the stdlib `hmac`/`hashlib`. The
rest is FastAPI, SQLAlchemy 2, Alembic, psycopg 3, Next.js, React 19 and Tailwind 4.

**Storage**: PostgreSQL 16. Migration `0003_payments`. Money is `BIGINT` shillings.

**Testing**: pytest against real Postgres `ledger_test` (rollback-per-test fixture); Vitest +
Testing Library

**Target Platform**: Local dev on Windows 11 (PowerShell)

**Project Type**: Web application (frontend + backend)

**Performance Goals**: Webhook processing < 300 ms p95 locally, including the ledger post.

**Constraints**:
- Idempotent on the provider transaction id.
- Signature verified before any write.
- Phone numbers are masked before storage and never logged or audited.
- The simulator is off when `APP_ENV=production`.

**Scale/Scope**:
- 3 tables
- 7 endpoints
- 2 CLI commands
- 2 pages
- 1 adapter (mock)

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| Principle | Status | Notes |
|-----------|--------|-------|
| I. Immutable ledger | PASS | All money moves through `post_entry`, so the 002 DB balance triggers apply. `payment_events` and `suspense_allocations` are append-only via `forbid_mutation()`. A wrong allocation is corrected by a 002 reversal, never by an edit. A payment's status is derived (outcome + whether an allocation exists), not mutated. |
| II. Integer money | PASS | `amount` must be a JSON integer (bools and floats are rejected) in the range 1..9e15, stored as BIGINT. Responses use `Money {amount, currency}`. There are no ratios in this phase. |
| III. Auditability | PASS | Entry `source_ref` is `mock:<txn_id>` for receipts and `alloc:<event_id>` for allocations. Each event keeps `payload_sha256`, `provider_paid_at` and `received_at`. UNIQUE (provider, txn_id) gives idempotency. Audit actions: `payments.control_number_issued`, `.received`, `.duplicate_mismatch`, `.signature_rejected`, `.suspense_allocated`. |
| IV. Test-first | PASS | Unit tests cover Luhn, masking, signature and parsing. Integration tests cover append-only behavior, the source-type CHECK, idempotency (10 replays), a concurrent-allocation race, suspense, and the absence of PII in audit and logs. |
| V. Small vertical slice | PASS | Migration → adapter → service → API → CLI → UI, demoable via quickstart. No RTO split, settlement or real providers. |
| VI. Adapters | PASS | `PaymentProvider` protocol + `MockMobileMoneyProvider`. HMAC-SHA256 is checked with `compare_digest` before parsing. Replays are safe. The domain only sees `InboundPayment`. |
| VII. Security & privacy | PASS | `MOCK_PROVIDER_SECRET` lives in env. The MSISDN is masked in the adapter (`+255 7•• ••• 123`), and the raw value is never stored or logged. Admin-only management endpoints. Tenants see only their own data. The webhook is unauthenticated but signature-gated. The simulator is disabled in production. |
| Stack & workflow | PASS | Same stack, PowerShell quickstart, agent does not commit, review pause after plan and tasks |

Post-design re-check: PASS. There are no violations, so Complexity Tracking is empty.

## Project Structure

### Documentation (this feature)

```text
specs/003-payments-intake/
├── spec.md
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── contracts/api.md
├── checklists/requirements.md
└── tasks.md
```

### Source Code (new and changed)

```text
backend/
├── alembic/versions/0003_payments.py        # tables, guards, source_type check, seed 2900
├── app/
│   ├── core/config.py                       # + app_env, mock_provider_secret, simulator flag
│   ├── main.py                              # + payments router
│   ├── cli.py                               # + issue-control-number, simulate-payment
│   ├── adapters/__init__.py
│   ├── adapters/payments/{__init__,base,mock}.py
│   ├── domain/ledger.py                     # + SourceType members
│   ├── domain/payments.py                   # Luhn, normalize, mask, InboundPayment, Outcome
│   ├── models/payments.py                   # ControlNumber, PaymentEvent, SuspenseAllocation
│   ├── models/__init__.py                   # export
│   ├── services/payments.py                 # issue, ingest, allocate, simulate, queries
│   ├── schemas/payments.py
│   └── api/payments.py                      # /payments/*
└── tests/
    ├── conftest.py                          # + tenant/control-number/webhook helpers
    ├── unit/test_payments_rules.py
    └── integration/{test_payments_db.py,test_payments_api.py,test_cli.py}

frontend/src/
├── proxy.ts                                 # + /payments
├── lib/payments-types.ts, lib/payments.ts   # server-only typed API calls
├── app/dashboard/page.tsx                   # + links
├── app/payments/page.tsx                    # tenant: control number, how to pay, receipts
├── app/admin/payments/page.tsx              # desk
├── app/admin/payments/actions.ts            # issue, simulate, allocate
└── components/payments/{ControlNumberCard,IssueForm,SimulateForm,AllocateForm,EventsTable}.tsx
    (+ ControlNumberCard.test.tsx, SimulateForm.test.tsx)

.env.example, README.md                       # new settings; phase table
```

**Structure Decision**: Same two-project web app. The new `adapters/` package is the only code
that knows about provider payloads (Constitution VI). The payments service sits on top of the
ledger service and never writes postings itself.

## Complexity Tracking

No violations.
