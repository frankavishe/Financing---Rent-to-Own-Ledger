# Implementation Plan: Immutable Double-Entry Ledger

**Branch**: `002-double-entry-ledger` | **Date**: 2026-12-15 | **Spec**: [spec.md](./spec.md)

**Input**: Feature specification from `specs/002-double-entry-ledger/spec.md`

## Summary

Add the platform's core ledger. Postgres gets three tables:
- `ledger_accounts` (typed, TZS, optional owner)
- `journal_entries` (provenance, idempotency key, sequential `entry_no`, optional `reverses_entry_id`)
- `postings` (side D/C, positive BIGINT amount)

Balance (Σdebits = Σcredits, ≥2 postings) is enforced by `DEFERRABLE INITIALLY DEFERRED`
constraint triggers. Append-only is enforced by reusing `forbid_mutation()` from migration 0001.

A single service function `post_entry` is the only write path. Later phases call it with their
own `source_type`. Before it commits, it sets the balance triggers IMMEDIATE so a DB-level
rejection surfaces inside the request, and inside test savepoints. Reversals mirror the original
lines.

FastAPI exposes:
- admin endpoints: accounts, entries, reverse, trial balance
- owner-scoped endpoints: my accounts, statement

The operator CLI gains `create-account`, `post-entry` and `reverse-entry`.

Next.js adds:
- `/ledger`: my accounts
- `/ledger/accounts/[id]`: statement
- `/admin/ledger`: trial balance, create account, post adjustment, reverse

## Technical Context

**Language/Version**: Python 3.13 (backend); TypeScript 5 / Node 24, Next.js 16.5 with
`cacheComponents` (frontend)

**Primary Dependencies**: No new dependencies. FastAPI, SQLAlchemy 2, Alembic, psycopg 3; Next.js,
React 19, Tailwind 4

**Storage**: PostgreSQL 16. Migration `0002_ledger`. Money is `BIGINT` shillings.

**Testing**: pytest against real Postgres `ledger_test` (rollback-per-test fixture from 001, plus
one real-commit test); Vitest + Testing Library

**Target Platform**: Local dev on Windows 11 (PowerShell)

**Project Type**: Web application (frontend + backend)

**Performance Goals**: Posting < 200 ms p95 locally. Balances computed by indexed SUM; fine for
this phase's volumes (< 100k postings).

**Constraints**:
- Integer money only; currency on every money field.
- Append-only enforced in the DB; balance enforced in the DB.
- No PII in audit details or logs.

**Scale/Scope**: 3 tables, 8 endpoints, 3 CLI subcommands, 3 pages

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| Principle | Status | Notes |
|-----------|--------|-------|
| I. Immutable ledger | PASS | Deferred constraint triggers reject unbalanced or <2-line entries. `forbid_mutation()` row and TRUNCATE triggers on entries and postings. Corrections only via reversal (`reverses_entry_id`, unique). Balances derived by SUM. |
| II. Integer money | PASS | `BIGINT` amounts, `CHECK amount > 0`. Pydantic `StrictInt` (rejects floats and strings). Frontend parses to integer and never uses floats for money. Every money field is `{amount, currency}`. No ratios in this phase. |
| III. Auditability | PASS | Every entry has `source_type` + `source_ref` (UNIQUE gives idempotency), actor and UTC `posted_at`. Audit rows `ledger.account_created`, `ledger.entry_posted` and `ledger.entry_reversed`. The UI shows Africa/Dar_es_Salaam time. |
| IV. Test-first | PASS | Unit tests for line validation. Integration tests for DB guarantees use raw SQL against real Postgres, including a real COMMIT. Idempotency and rejection paths are tested. |
| V. Small vertical slice | PASS | Migration → service → API → CLI → UI, demoable via quickstart. No payment or RTO scaffolding. |
| VI. Adapters | N/A | No external systems in this phase |
| VII. Security & privacy | PASS | Admin-only writes (`require_roles`). Owner-scoped reads return 404 for others' accounts. No phone numbers in audit details; the CLI resolves an owner phone to an id and never echoes it. |
| Stack & workflow | PASS | Same stack, PowerShell quickstart, agent does not commit |

Post-design re-check: PASS. There are no violations, so Complexity Tracking is empty.

## Project Structure

### Documentation (this feature)

```text
specs/002-double-entry-ledger/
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
├── alembic/versions/0002_ledger.py          # tables, triggers, seed accounts
├── app/
│   ├── main.py                              # + ledger router
│   ├── cli.py                               # + create-account, post-entry, reverse-entry
│   ├── domain/ledger.py                     # AccountType, Side, normal balance, validate_lines
│   ├── models/ledger.py                     # LedgerAccount, JournalEntry, Posting
│   ├── models/__init__.py                   # export new models
│   ├── services/ledger.py                   # create_account, post_entry, reverse_entry, queries
│   ├── schemas/ledger.py                    # Money, AccountIn/Out, EntryIn/Out, Statement, TrialBalance
│   └── api/ledger.py                        # /ledger/* endpoints
└── tests/
    ├── conftest.py                          # + make_admin / account helpers
    ├── unit/test_ledger_rules.py
    └── integration/{test_ledger_db.py,test_ledger_api.py,test_cli.py}

frontend/src/
├── proxy.ts                                 # matcher + /ledger, /admin
├── lib/money.ts, lib/money.test.ts          # formatTzs, parseTzsInput, formatDarTime
├── lib/ledger.ts                            # server-only typed API calls
├── app/dashboard/page.tsx                   # + links
├── app/ledger/page.tsx                      # my accounts
├── app/ledger/accounts/[id]/page.tsx        # statement
├── app/admin/ledger/page.tsx                # trial balance, forms, entries
├── app/admin/ledger/actions.ts              # createAccount, postEntry, reverseEntry
└── components/ledger/{EntryForm.tsx,EntryForm.test.tsx,AccountForm.tsx,ReverseButton.tsx}
```

**Structure Decision**: Same two-project web app as 001. The ledger code is split into
domain (pure rules), service (DB writes and queries) and API (HTTP mapping), so later phases can
call `services.ledger.post_entry` directly.

## Complexity Tracking

No violations.
