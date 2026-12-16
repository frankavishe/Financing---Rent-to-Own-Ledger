# Implementation Plan: Missed-Payment Rules

**Branch**: `005-missed-payment-rules` | **Date**: 2026-12-16 | **Spec**: [spec.md](./spec.md)

**Input**: Feature specification from `specs/005-missed-payment-rules/spec.md`

## Summary

Add grace periods, once-per-month late fees, a computed status ladder, and an admin-only ending
of agreements in default, on top of the 004 rent-to-own split.

Migration `0005_late_rules`:
- adds immutable terms to `rto_agreements`: `grace_days`, `late_fee_bps`,
  `default_after_months` and `fees_from`;
- adds `fee` and `effective_at` to `rto_splits`;
- creates the append-only tables `rto_late_fees` and `rto_agreement_endings`;
- adds the journal source type `rto_settlement`.

Pure rules in `app/domain/rto.py` cover deadlines, lateness, status, fee maths and the new
fee → rent → equity split.

`app/services/rto.py` charges due fees:
- lazily at the start of every split, under the 004 row lock;
- from an admin endpoint and a daily CLI command.

A charged fee is an obligation row, not a ledger posting, until a split pays it into the
landlord's rent payable. Ending an agreement posts one settlement entry from escrow: arrears and
fees go to the landlord, and the rest goes to the tenant's receipts. The agreement is then
deactivated.

The views gain status, lateness figures, fee history and an end-agreement form.

## Technical Context

**Language/Version**: Python 3.13 (backend); TypeScript 5 / Node 24, Next.js 16.5 (frontend)

**Primary Dependencies**: None new.

**Storage**: PostgreSQL 16, migration `0005_late_rules`. Money is `BIGINT` shillings, and the
fee rate is an integer in basis points (R1).

**Testing**: pytest against real Postgres `ledger_test` (rollback-per-test; separate connections
for the race test); Vitest + Testing Library

**Target Platform**: Local dev on Windows 11 (PowerShell). The daily check runs from Task
Scheduler or cron.

**Project Type**: Web application (frontend + backend)

**Performance Goals**:
- A webhook that includes assessment and a split stays under 300 ms p95 locally (≤ 120 months
  per agreement).
- The admin list with the status filter takes under 1 s for 500 agreements.

**Constraints**:
- A fee is charged at most once per agreement and month, and its amount does not depend on when
  the check runs (SC-001).
- A GET never writes. Pending fees are shown computed.
- Charging, splitting and ending are serialized per agreement (row lock).
- The settlement is one balanced entry, or none when escrow is 0.
- No phone numbers in audit records, logs, CLI output or landlord responses.

**Scale/Scope**:
- Migration: 2 new tables and 2 altered tables.
- API: 2 new endpoints, 1 new tenant read (`/me/last`), and new fields on existing responses.
- CLI: 1 new command plus 2 changed ones.
- Frontend: 4 pages touched and 3 new components.

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| Principle | Status | Notes |
|-----------|--------|-------|
| I. Immutable ledger | PASS | Fees are append-only rows, and money moves only through `post_entry` (splits and the settlement). `rto_late_fees` and `rto_agreement_endings` use `forbid_mutation()`. The new agreement terms are added to the immutability guard. Status, lateness and fees owed are computed, never stored (R2, R5). A mistaken settlement is corrected by a 002 reversal. |
| II. Integer money | PASS | Fee = unpaid × bps // 10000, all integers (R1). Split portions use `min` arithmetic, so fee + rent + equity + unapplied = amount. Settlement: to_landlord + to_tenant = escrow, and the DB enforces this with a CHECK. |
| III. Auditability | PASS | New audit actions: `rto.late_fee_charged`, `rto.late_check_run`, `rto.agreement_ended`. `rto.split_posted` gains `fee`. Settlement `source_ref` is `end:<agreement_id>`. Each fee row records its trigger and actor. |
| IV. Test-first | PASS | Unit tests come first for the deadline, cutoff, lateness, status, fee and split rules (boundaries in SC-003). Integration tests: fee basis independent of check time, 10× idempotency, a check-vs-payment race, settlement maths, and a seeded randomized invariant (SC-001/002). |
| V. Small vertical slice | PASS | Migration → domain → service → API → CLI → UI, demoable via quickstart. No payouts, reminders, waivers, reinstatement or lease billing. |
| VI. Adapters | PASS | No new integrations. `--received-at` exists only on the dev simulator and never on the webhook. |
| VII. Security & privacy | PASS | Ending and the late check are admin-only (CLI for operators). Tenants see only their own agreements, and landlords only theirs, with names only and the ending reason hidden. |
| Stack & workflow | PASS | Same stack. PowerShell quickstart. The agent does not commit, and pauses for review after plan and tasks. |

Post-design re-check: PASS. `split()` gains a parameter, `rent_applied` gains an optional
`as_of`, and the `rto_agreements_guard()` function is replaced. These are internal refactors,
not violations. The 004 tests that a 5% default fee would affect are handled through the test
helper default (R9).

## Project Structure

### Documentation (this feature)

```text
specs/005-missed-payment-rules/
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
├── alembic/versions/0005_late_rules.py      # columns, tables, guard replacement, source type
├── app/
│   ├── cli.py                               # + assess-late; create-agreement terms; simulate --received-at
│   ├── domain/ledger.py                     # + SourceType.RTO_SETTLEMENT
│   ├── domain/rto.py                        # deadlines, lateness, status, late_fee, parse pct, split(fee…)
│   ├── models/rto.py                        # + RtoLateFee, RtoAgreementEnding; new columns
│   ├── services/payments.py                 # simulate(received_at=…)
│   ├── services/rto.py                      # rent_applied(as_of), fees, due_fees, assess_*, end_agreement, status filter
│   ├── schemas/rto.py                       # new fields, LateFeeOut, EndingOut, EndAgreementIn, LateCheckOut
│   └── api/rto.py                           # /end, /late-check, ?status=, /me/last
└── tests/
    ├── conftest.py                          # make_agreement(grace_days, late_fee_bps=0, default_after_months)
    ├── unit/test_late_rules.py
    └── integration/{test_late_rules_db.py,test_late_fees.py,test_rto_end.py}
        (+ cases in test_rto_api.py, test_cli.py)

frontend/src/
├── lib/rto-types.ts, lib/rto.ts             # new fields, endAgreement, lateCheck, myLastAgreement
├── app/home/page.tsx                        # status + lateness, ended outcome
├── app/landlord/page.tsx                    # status, arrears, fees
├── app/admin/agreements/page.tsx            # status filter, "Check lateness now"
├── app/admin/agreements/[id]/page.tsx       # fee history, end form
├── app/admin/agreements/actions.ts          # + endAgreement, runLateCheck
└── components/rto/{StatusBadge,LateFeesTable,EndAgreementForm}.tsx (new)
    + OwnershipCard, SplitHistory, AgreementForm, AgreementsTable (changed)
    + StatusBadge.test.tsx, EndAgreementForm.test.tsx, OwnershipCard.test.tsx (extended)

README.md                                     # phase table + daily assess-late note
```

**Structure Decision**: Same two-project web app. All of the lateness logic is in the pure domain
module, and the service only gathers ledger figures and persists. `services/payments.py` still
reaches rto only through `split_for_event`.

## Complexity Tracking

No violations.
