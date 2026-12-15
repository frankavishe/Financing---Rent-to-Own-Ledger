# Data Model: Immutable Double-Entry Ledger

Migration: `backend/alembic/versions/0002_ledger.py` (revises `0001_users_audit`).

## ledger_accounts
| Column | Type | Rules |
|---|---|---|
| id | uuid PK | default `gen_random_uuid()` |
| code | varchar(32) | NOT NULL, UNIQUE, CHECK `code ~ '^[A-Za-z0-9][A-Za-z0-9._-]{0,31}$'` |
| name | varchar(120) | NOT NULL, CHECK length(trim(name)) ≥ 2 |
| type | varchar(16) | NOT NULL, CHECK in (`asset`,`liability`,`equity`,`income`,`expense`) |
| currency | char(3) | NOT NULL default `'TZS'`, CHECK `currency = 'TZS'` |
| owner_user_id | uuid NULL | FK → users(id) ON DELETE RESTRICT; indexed |
| is_active | boolean | NOT NULL default true |
| created_at | timestamptz | NOT NULL default now() |

The trigger `ledger_accounts_guard` (BEFORE UPDATE OR DELETE) blocks DELETE and any change to code,
type, currency or owner_user_id. `ledger_accounts_no_truncate` uses `forbid_mutation()`.

Seed rows:
- `1100` Mobile money clearing (asset)
- `3000` Opening balances (equity)

## journal_entries (append-only)
| Column | Type | Rules |
|---|---|---|
| id | uuid PK | default `gen_random_uuid()` |
| entry_no | bigint | GENERATED ALWAYS AS IDENTITY, UNIQUE |
| posted_at | timestamptz | NOT NULL default now() |
| description | varchar(200) | NOT NULL, CHECK length(trim) ≥ 3 |
| source_type | varchar(32) | NOT NULL, CHECK in (`manual_adjustment`,`reversal`). Later phases extend this. |
| source_ref | varchar(64) | NOT NULL, CHECK length ≥ 1 |
| reverses_entry_id | uuid NULL | FK → journal_entries(id), UNIQUE |
| actor_type | varchar(16) | NOT NULL, CHECK in (`user`,`operator`,`system`) |
| actor_id | uuid NULL | FK → users(id) |

Constraints:
- UNIQUE (`source_type`, `source_ref`) as `uq_journal_entries_source`.
- CHECK `(source_type = 'reversal') = (reverses_entry_id IS NOT NULL)`.

Triggers:
- `journal_entries_no_update_delete` (row) and `journal_entries_no_truncate` (statement) call
  `forbid_mutation()`.
- `journal_entries_balanced`: CONSTRAINT TRIGGER AFTER INSERT, DEFERRABLE INITIALLY DEFERRED,
  calls `check_entry_balanced(NEW.id)`.

## postings (append-only)
| Column | Type | Rules |
|---|---|---|
| id | bigint PK | GENERATED ALWAYS AS IDENTITY |
| entry_id | uuid | NOT NULL FK → journal_entries(id); indexed |
| account_id | uuid | NOT NULL FK → ledger_accounts(id); indexed together with entry_id |
| side | char(1) | NOT NULL, CHECK in (`D`,`C`) |
| amount | bigint | NOT NULL, CHECK `amount > 0` |

Triggers:
- `postings_no_update_delete` and `postings_no_truncate` call `forbid_mutation()`.
- `postings_balanced`: CONSTRAINT TRIGGER AFTER INSERT, DEFERRABLE INITIALLY DEFERRED, calls
  `check_entry_balanced(NEW.entry_id)`.

## Functions
- `check_entry_balanced(p_entry uuid)`:
  - Counts postings, Σ(D) and Σ(C) for the entry.
  - If count < 2 or Σ(D) ≠ Σ(C), it raises `journal entry <entry_no> is unbalanced` with
    ERRCODE `check_violation`.
- `trg_entry_balanced()`: trigger wrapper used by both constraint triggers. It calls
  `check_entry_balanced` with `NEW.entry_id` (postings) or `NEW.id` (journal_entries).
- `ledger_accounts_guard()`: see above.
- `forbid_mutation()`: exists from 0001 and is reused.

## Domain rules (application side, mirroring the DB)
- An entry has 2–50 lines. Each amount is an int with 0 < amount ≤ 9e15, and Σ(D) = Σ(C).
- Every account must exist and be active.
- Normal balance: asset and expense are debit-normal (balance = D − C). Liability, equity and
  income are credit-normal (balance = C − D).
- Reversal: the lines are mirrored (D↔C). The original must not already be reversed and must not
  itself be a reversal.

## Audit actions
| action | entity_type | details |
|---|---|---|
| `ledger.account_created` | `ledger_account` | `{code, type, has_owner}` |
| `ledger.entry_posted` | `journal_entry` | `{entry_no, source_type, source_ref, total}` |
| `ledger.entry_reversed` | `journal_entry` (the original) | `{entry_no, reversal_entry_no, reason}` |

No phone numbers appear anywhere in the details.

## State transitions
A journal entry is either **posted**, or **posted and reversed** (once a reversal entry points to
it). Reversal is derived from the existence of a referencing entry. It is never stored as a
mutable flag.
