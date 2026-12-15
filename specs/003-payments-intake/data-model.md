# Data Model: Payments Intake

Migration: `backend/alembic/versions/0003_payments.py` (revises `0002_ledger`).

## control_numbers
| Column | Type | Rules |
|---|---|---|
| id | uuid PK | default `gen_random_uuid()` |
| number | char(12) | NOT NULL, UNIQUE, CHECK `number ~ '^[0-9]{12}$'` |
| tenant_user_id | uuid | NOT NULL FK → users(id) ON DELETE RESTRICT |
| receipts_account_id | uuid | NOT NULL FK → ledger_accounts(id) ON DELETE RESTRICT |
| is_active | boolean | NOT NULL default true |
| created_at | timestamptz | NOT NULL default now() |

- Partial unique index `uq_control_numbers_active_tenant` on (tenant_user_id) WHERE is_active.
- Trigger `control_numbers_guard` (BEFORE UPDATE OR DELETE): DELETE is blocked, and an UPDATE may
  only change `is_active`. TRUNCATE is blocked via `forbid_mutation()`.
- The Luhn check is enforced in the application (domain), not the DB.

## payment_events (append-only)
| Column | Type | Rules |
|---|---|---|
| id | uuid PK | default `gen_random_uuid()` |
| provider | varchar(32) | NOT NULL (`mock`) |
| provider_txn_id | varchar(64) | NOT NULL, length ≥ 1. The mock adapter accepts ≤ 50 chars, so `mock:<id>` fits `journal_entries.source_ref` (64) |
| control_number_raw | varchar(64) | NULL, as received (trimmed) |
| amount | bigint | NULL, CHECK amount IS NULL OR amount > 0 |
| currency | char(3) | NULL |
| payer_masked | varchar(32) | NOT NULL, e.g. `+255 7•• ••• 123` or `unknown` |
| provider_paid_at | timestamptz | NULL |
| received_at | timestamptz | NOT NULL default `clock_timestamp()` (real arrival order, even within one transaction) |
| outcome | varchar(16) | NOT NULL, CHECK in (`matched`,`suspense`,`rejected`) |
| reject_reason | varchar(200) | NULL |
| control_number_id | uuid | NULL FK → control_numbers(id) |
| journal_entry_id | uuid | NULL FK → journal_entries(id), UNIQUE |
| payload_sha256 | char(64) | NOT NULL |

Constraints:
- `uq_payment_events_provider_txn` UNIQUE (provider, provider_txn_id)
- CHECK `(outcome = 'rejected') = (journal_entry_id IS NULL)`
- CHECK `(outcome = 'rejected') = (reject_reason IS NOT NULL)`
- CHECK `(outcome = 'matched') = (control_number_id IS NOT NULL)`
- CHECK `outcome = 'rejected' OR (amount IS NOT NULL AND currency = 'TZS')`

Index on (received_at DESC). Triggers: `forbid_mutation()` on row UPDATE/DELETE and on TRUNCATE.

## suspense_allocations (append-only)
| Column | Type | Rules |
|---|---|---|
| id | uuid PK | default `gen_random_uuid()` |
| payment_event_id | uuid | NOT NULL FK → payment_events(id), UNIQUE |
| tenant_user_id | uuid | NOT NULL FK → users(id) |
| note | varchar(200) | NOT NULL, CHECK length(trim) ≥ 3 |
| journal_entry_id | uuid | NOT NULL FK → journal_entries(id), UNIQUE |
| actor_type | varchar(16) | NOT NULL, CHECK in (`user`,`operator`,`system`) |
| actor_id | uuid | NULL FK → users(id) |
| created_at | timestamptz | NOT NULL default now() |

Triggers: `forbid_mutation()` on row UPDATE/DELETE and on TRUNCATE.

## Changes to 002 objects
- `ck_journal_entries_source_type` is dropped and recreated with
  `('manual_adjustment','reversal','mobile_money_receipt','suspense_allocation')`. The downgrade
  restores the original list and fails if rows with the new types exist, which is acceptable for
  dev.
- Seed account `2900` "Unallocated receipts" (liability, no owner).
- Per tenant, on demand: liability account `2100-<user uuid hex[:12]>` "Tenant receipts – <first
  name>", owned by the tenant.

## Domain (application side)
- `generate_control_number()` = `"9" + 10 random digits + luhn_digit(...)`
- `normalize_control_number(raw)` strips whitespace and `-`
- `is_valid_control_number(n)` requires 12 digits and a valid Luhn digit
- `mask_msisdn(raw)` → `+255 7•• ••• 123` | `unknown`
- `InboundPayment` (frozen): provider, provider_txn_id, control_number_raw, amount, currency,
  payer_masked, paid_at
- `InvalidPayment(reason, provider_txn_id | None)`, raised by the adapter for invalid content
- `Outcome` StrEnum: matched, suspense, rejected. The displayed status adds `allocated`.

## Ledger postings
| Event | Debit | Credit | source_type / source_ref | actor |
|---|---|---|---|---|
| Matched receipt | 1100 | tenant receipts | `mobile_money_receipt` / `mock:<txn_id>` | system |
| Unmatched receipt | 1100 | 2900 | `mobile_money_receipt` / `mock:<txn_id>` | system |
| Suspense allocation | 2900 | tenant receipts | `suspense_allocation` / `alloc:<event_id>` | user/operator |

## Audit actions (details never contain phone numbers)
| action | entity_type | details |
|---|---|---|
| `payments.control_number_issued` | `control_number` | `{number, tenant_user_id, receipts_account_code}` |
| `payments.received` | `payment_event` | `{provider, provider_txn_id, outcome, amount, entry_no, reject_reason}` |
| `payments.duplicate_mismatch` | `payment_event` | `{provider, provider_txn_id, fields: [...]}` |
| `payments.signature_rejected` | `payment_webhook` | `{provider, payload_sha256}` |
| `payments.suspense_allocated` | `payment_event` | `{tenant_user_id, entry_no, amount}` |

## State
A payment event is **matched**, **rejected** or **suspense**, and a suspense event may later
become **allocated** (exactly once). None of these transitions is ever stored as an update.
