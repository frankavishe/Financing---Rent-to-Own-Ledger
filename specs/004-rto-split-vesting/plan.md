# Implementation Plan: Rent-to-Own Split and Equity Vesting

**Branch**: `004-rto-split-vesting` | **Date**: 2026-12-15 | **Spec**: [spec.md](./spec.md)

**Input**: Feature specification from `specs/004-rto-split-vesting/spec.md`

## Summary

Split every payment credited to a tenant into Operating Rent and Equity Escrow, and derive the
tenant's ownership percentage from the ledger.

Migration `0004_rto` adds:
- `rto_agreements`: terms are immutable and only `is_active` may change. A tenant has at most
  one active agreement.
- `rto_splits`: append-only. It links each split entry to its agreement and to the payment
  event or apply action that caused it.
- the `rto_split` journal source type

Creating an agreement opens two liability accounts: `2200-<agreement>` for the equity escrow
(owned by the tenant) and `2300-<landlord>` for rent payable (owned by the landlord, shared
across that landlord's agreements).

The pure domain module `app/domain/rto.py` handles due dates, months due, rent owed, the
rent-first split and ownership %. The service `app/services/rto.py` locks the agreement row,
computes the split from ledger balances and posts one entry through `post_entry`:
- debit the tenant's receipts account
- credit rent payable
- credit equity escrow

It is called from phase 003's `ingest` (matched payments) and `allocate_suspense`, in the same
transaction. That is possible because `post_entry` gains a `commit=False` mode.

A `/rto` router, a `create-agreement` CLI command, a tenant `/home` page, a landlord `/landlord`
page and an admin `/admin/agreements` desk complete the slice.

## Technical Context

**Language/Version**: Python 3.13 (backend); TypeScript 5 / Node 24, Next.js 16.5 (frontend)

**Primary Dependencies**: No new dependencies. `Decimal` comes from the stdlib. Dar es Salaam
time is a fixed UTC+3 offset, so no tzdata is needed (see research R6).

**Storage**: PostgreSQL 16. Migration `0004_rto`. Money is `BIGINT` shillings, and dates are
`date`.

**Testing**: pytest against real Postgres `ledger_test` (rollback-per-test fixture, plus
separate connections for the race test); Vitest + Testing Library

**Target Platform**: Local dev on Windows 11 (PowerShell)

**Project Type**: Web application (frontend + backend)

**Performance Goals**: A webhook that includes a split stays under 300 ms p95 locally. "My home"
loads in under 500 ms with 100 splits.

**Constraints**:
- A receipt and its split are atomic (one transaction).
- Splits are serialized per agreement (row lock).
- At most one split per payment event.
- Escrow never exceeds the price.
- No phone numbers in audit details, logs or landlord responses.

**Scale/Scope**:
- 2 tables
- 6 endpoints
- 1 CLI command
- 4 pages
- 1 refactor of `post_entry` (`commit` flag)

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| Principle | Status | Notes |
|-----------|--------|-------|
| I. Immutable ledger | PASS | Splits post only through `post_entry`, so the DB balance triggers apply. `rto_splits` is append-only (`forbid_mutation()`). `rto_agreements` terms are guarded by a trigger and only `is_active` may change. Rent applied, equity and unapplied credit are computed from postings and balances, never stored. A wrong split is corrected by a 002 reversal. |
| II. Integer money | PASS | Split portions are integers via `min` arithmetic, so there is no rounding and rent + equity + unapplied = amount always. Ownership % uses `Decimal` with an explicit ROUND_DOWN to 0.01, capped at 100.00 (documented in R4). Responses use `Money {amount, currency}`, and percentages are strings. |
| III. Auditability | PASS | Entry `source_ref` is `split:<event_id>` for payments and `apply:<agreement_id>:<n>` for applies. `rto_splits` links the entry, the agreement and the event. Audit actions: `rto.agreement_created`, `rto.split_posted`, `rto.split_skipped`, `rto.credit_applied`. |
| IV. Test-first | PASS | Unit tests for due dates, months due, split and ownership are written first, including a seeded randomized reconciliation loop (SC-001). DB integration tests cover the guards, the CHECKs and the partial unique index. API tests cover idempotency (10 replays), a concurrent-payment race, suspense allocation, apply, trial balance and PII. |
| V. Small vertical slice | PASS | Migration → domain → service → API → CLI → UI, demoable via quickstart. No missed-payment rules, co-buyers, payouts or agreement termination. |
| VI. Adapters | PASS | No new integrations. The split hooks in after the adapter boundary and sees only `PaymentEvent`. |
| VII. Security & privacy | PASS | Agreement creation and apply are admin-only. Tenants see only their own agreement, and landlords only theirs, with tenant names and no phones. The `/rto/agreements/{id}` access check covers admin, the agreement's tenant or the agreement's landlord. |
| Stack & workflow | PASS | Same stack. PowerShell quickstart. The agent does not commit, and pauses for review after plan and tasks. |

Post-design re-check: PASS. The `post_entry(commit=...)` change is a backward-compatible
refactor (the default is unchanged), not a violation.

## Project Structure

### Documentation (this feature)

```text
specs/004-rto-split-vesting/
├── spec.md
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── contracts/api.md
├── checklists/requirements.md
└── tasks.md            # next: speckit-tasks
```

### Source Code (new and changed)

```text
backend/
├── alembic/versions/0004_rto.py             # tables, guard, source_type check
├── app/
│   ├── main.py                              # + rto router
│   ├── cli.py                               # + create-agreement
│   ├── domain/ledger.py                     # + SourceType.RTO_SPLIT
│   ├── domain/rto.py                        # due_date, months_due, rent_owed, split, ownership_pct, dar_date
│   ├── models/rto.py                        # RtoAgreement, RtoSplit
│   ├── models/__init__.py                   # export
│   ├── services/ledger.py                   # post_entry(..., commit=True)
│   ├── services/payments.py                 # commit=False + split hooks in ingest/allocate_suspense
│   ├── services/rto.py                      # create, lock, split_credit, split_for_event, apply, queries
│   ├── schemas/rto.py
│   └── api/rto.py                           # /rto/*
└── tests/
    ├── conftest.py                          # + landlord/agreement helpers
    ├── unit/test_rto_rules.py
    └── integration/{test_rto_db.py,test_rto_api.py}   (+ cases in test_cli.py)

frontend/src/
├── proxy.ts                                 # + /home, /landlord
├── lib/rto-types.ts, lib/rto.ts             # server-only typed API calls
├── app/dashboard/page.tsx                   # + links by role
├── app/home/page.tsx                        # tenant "My home"
├── app/landlord/page.tsx                    # landlord read-only list
├── app/admin/agreements/page.tsx            # desk: create + list
├── app/admin/agreements/[id]/page.tsx       # detail + apply credit
├── app/admin/agreements/actions.ts          # create, apply
└── components/rto/{OwnershipCard,AgreementForm,AgreementsTable,SplitHistory}.tsx
    (+ OwnershipCard.test.tsx, AgreementForm.test.tsx)

README.md                                     # phase table
```

**Structure Decision**: Same two-project web app. `services/rto.py` sits on top of the ledger and
payments services and never writes postings directly. `services/payments.py` depends on
`services/rto.py` only through `split_for_event`.

## Complexity Tracking

No violations.
