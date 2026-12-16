# Implementation Plan: Co-Buying Cap Table

**Branch**: `006-co-buying-cap-table` | **Date**: 2026-12-16 | **Spec**: [spec.md](./spec.md)

**Input**: Feature specification from `specs/006-co-buying-cap-table/spec.md`

## Summary

Let one rent-to-own agreement have up to 10 co-buyers. Attribute each split's equity to the
co-buyer who paid it, show a cap table computed from the ledger, and return escrow to the
co-buyers in proportion to their contributions when an agreement ends.

Migration `0006_co_buyers`:
- creates `rto_co_buyers`, a membership table in which the agreement's tenant becomes the lead.
  Partial unique indexes enforce one live membership per person and one lead per agreement;
- adds `payer_user_id` to `rto_splits`, backfilled from the tenant;
- creates the append-only `rto_ending_returns`.

Rent and fees stay agreement-level (owner decision, option A). Whichever co-buyer's payment is
split first covers them, and only equity counts toward the cap table.

Pure rules in `app/domain/rto.py` add `share_pct` (rounded down) and `largest_remainder`.

`app/services/rto.py`:
- resolves agreements through live membership;
- records the payer on every split;
- adds `add_co_buyer`, `remove_co_buyer` and `cap_table`;
- makes `apply_unapplied` work per co-buyer;
- makes `end_agreement` credit each co-buyer's receipts in one settlement entry.

`services/payments.py` is unchanged. The views gain a cap table, a co-buyers panel for admins,
and a payer column.

## Technical Context

**Language/Version**: Python 3.13 (backend); TypeScript 5 / Node 24, Next.js 16.5 (frontend)

**Primary Dependencies**: None new.

**Storage**: PostgreSQL 16, migration `0006_co_buyers`. Money is `BIGINT` shillings, and
percentages are `Decimal` rounded down (R4).

**Testing**: pytest against real Postgres `ledger_test` (rollback-per-test; separate connections
for the race test); Vitest + Testing Library

**Target Platform**: Local dev on Windows 11 (PowerShell)

**Project Type**: Web application (frontend + backend)

**Performance Goals**:
- A webhook with a split stays under 300 ms p95 locally. The membership lookup adds one indexed
  join.
- An agreement detail with 10 co-buyers and 1,000 splits loads in under 500 ms. The cap table is
  one grouped query.

**Constraints**:
- Σ contributions = escrow for every flow this feature controls (SC-001).
- Ending: landlord + Σ returns = escrow, and each return is within 1 shilling of its exact share
  (SC-003).
- Membership changes, splits and endings are serialized per agreement by the 004 row lock.
- A GET never writes.
- No phone numbers in audit records, logs, CLI output or other parties' views.

**Scale/Scope**:
- Migration: 2 new tables and 1 altered table.
- API: 2 new endpoints and 1 changed body, plus additive fields.
- CLI: 2 new commands.
- Frontend: 3 pages touched, 2 new components, and SplitHistory changed.

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| Principle | Status | Notes |
|-----------|--------|-------|
| I. Immutable ledger | PASS | Money moves only through `post_entry`, as splits and the settlement. Contributions are computed from escrow postings joined to split rows, and reversals are honored (R2, R3). `rto_ending_returns` is append-only. `rto_co_buyers` allows only a one-time leave update, enforced by a trigger. The cap table is never stored. |
| II. Integer money | PASS | Contributions are sums of integer postings. `largest_remainder` gives integer returns that sum exactly to `to_tenant`. Percentages use Decimal rounded down, the documented mode (R4, R5). |
| III. Auditability | PASS | New audit actions: `rto.co_buyer_added`, `rto.co_buyer_removed`. `rto.split_posted`, `rto.credit_applied` and `rto.agreement_ended` gain the payer and returns. Every split records its payer. |
| IV. Test-first | PASS | Unit tests come first for `share_pct` and `largest_remainder`. DB tests cover the indexes, the guard and the backfill. Integration tests cover a randomized invariant with up to 10 co-buyers, a two-co-buyer race, ending returns, removal rules and privacy. 004/005 suites run unchanged. |
| V. Small vertical slice | PASS | Migration → domain → service → API → CLI → UI, demoable through the quickstart. No equity transfers, buyouts, rent shares or consent flows. |
| VI. Adapters | PASS | No new integrations. `payments.py` is untouched. |
| VII. Security & privacy | PASS | Membership management is admin- or operator-only. Co-buyers see names and the cap table, but not each other's splits or returns. Landlords see only their own agreements. A phone number is an input only, never an output. |
| Stack & workflow | PASS | Same stack. PowerShell quickstart. The agent does not commit, and pauses for review after the plan and tasks. |

Post-design re-check: PASS. Three changes are internal refactors, not violations:
- `split_credit` gains a required `payer_user_id`.
- The agreement lookups switch from `tenant_user_id` to membership.
- `ownership_pct` shares a rounding helper with `share_pct`.

Escrow stays one account per agreement, which avoids re-posting history (R2).

## Project Structure

### Documentation (this feature)

```text
specs/006-co-buying-cap-table/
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
├── alembic/versions/0006_co_buyers.py       # rto_co_buyers + guard, payer_user_id, rto_ending_returns, backfills
├── app/
│   ├── cli.py                               # + add-co-buyer, remove-co-buyer
│   ├── domain/rto.py                        # MAX_CO_BUYERS, share_pct, largest_remainder
│   ├── models/rto.py                        # + RtoCoBuyer, RtoEndingReturn; RtoSplit.payer_user_id
│   ├── services/rto.py                      # membership routing, payer on splits, add/remove, cap_table,
│   │                                        #   apply per co-buyer, per-co-buyer ending returns
│   ├── schemas/rto.py                       # CoBuyerOut, CapTableOut, AddCoBuyerIn, RemoveCoBuyerIn, ApplyCreditIn
│   └── api/rto.py                           # /co-buyers, /co-buyers/{user_id}/remove, apply-credit body, visibility
└── tests/
    ├── conftest.py                          # make_agreement creates the lead; make_co_buyer helper
    ├── unit/test_cap_table_rules.py
    └── integration/{test_co_buyers_db.py,test_co_buyers.py,test_co_buyers_end.py}
        (+ cases in test_rto_api.py, test_cli.py)

frontend/src/
├── lib/rto-types.ts, lib/rto.ts             # CoBuyer, CapTable, payer, returns; addCoBuyer, removeCoBuyer
├── app/home/page.tsx                        # cap table, own return on ending
├── app/landlord/page.tsx                    # cap table per agreement
├── app/admin/agreements/[id]/page.tsx       # co-buyers panel, cap table, payer column
├── app/admin/agreements/actions.ts          # + addCoBuyer, removeCoBuyer, applyCredit(userId)
└── components/rto/{CapTable,CoBuyersPanel}.tsx (new) + CapTable.test.tsx, CoBuyersPanel.test.tsx
    + SplitHistory (payer column), OwnershipCard (own return) (changed)

README.md                                     # phase table (006 → done) + co-buying section
ROADMAP.md                                    # 006 → done, 007 next
```

**Structure Decision**: The same two-project web app. The cap-table and remainder maths live in
the pure domain module. The service only gathers ledger figures and memberships, and persists
them. `services/payments.py` still reaches rto only through `split_for_event`, and the credited
tenant becomes the payer.

## Complexity Tracking

No violations.
