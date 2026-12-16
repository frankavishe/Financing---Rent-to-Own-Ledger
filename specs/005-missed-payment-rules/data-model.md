# Data Model: Missed-Payment Rules

Migration `0005_late_rules` revises `0004_rto`. Money is `BIGINT` whole shillings. Times are
`timestamptz` (UTC), and dates are `date` on the Dar es Salaam calendar.

## rto_agreements (changed)

| Column | Type | Rules |
|---|---|---|
| grace_days | smallint NOT NULL DEFAULT 7 | CHECK 0–28 |
| late_fee_bps | integer NOT NULL DEFAULT 500 | CHECK 0–2500 (0.00%–25.00%) |
| default_after_months | smallint NOT NULL DEFAULT 3 | CHECK 1–12 |
| fees_from | date NOT NULL | Backfilled to the migration's Dar date for existing rows. New rows use `start_date`. |

`rto_agreements_guard()` is replaced so that these four columns are immutable too. Only
`is_active` may change, as in 004. The service never sets an ended agreement back to active,
because an `rto_agreement_endings` row is final.

## rto_late_fees (new, append-only)

| Column | Type | Rules |
|---|---|---|
| id | uuid PK | `gen_random_uuid()` |
| agreement_id | uuid FK → rto_agreements | NOT NULL |
| month_index | integer | ≥ 1 (month k of the agreement) |
| due_date | date | the month's due date (004 rule) |
| grace_deadline | date | due_date + grace_days |
| unpaid_at_deadline | bigint | 1 ≤ x ≤ monthly_rent |
| bps | integer | copy of the agreement's rate, 1–2500 |
| amount | bigint | > 0, = unpaid_at_deadline × bps ÷ 10000 rounded down |
| trigger | varchar(16) | `payment`, `apply`, `check`, `operator` or `ending` |
| actor_type / actor_id | varchar(16) / uuid NULL | as in 004 |
| created_at | timestamptz | `clock_timestamp()` |

- UNIQUE (agreement_id, due_date) and UNIQUE (agreement_id, month_index).
- Row triggers and the TRUNCATE trigger use `forbid_mutation()`.
- Index on (agreement_id, due_date).

## rto_splits (changed)

| Column | Type | Rules |
|---|---|---|
| fee | bigint NOT NULL DEFAULT 0 | ≥ 0. The fee portion credited to rent payable. |
| effective_at | timestamptz NOT NULL DEFAULT `clock_timestamp()` | The split's business time (`as_of`). Backfilled from `created_at`. |

The table stays append-only. Per split, rent = rent-payable credit in its entry − `fee`.

## rto_agreement_endings (new, append-only)

| Column | Type | Rules |
|---|---|---|
| id | uuid PK | |
| agreement_id | uuid FK UNIQUE | one ending per agreement |
| outcome | varchar(16) | `converted` or `forfeited` |
| reason | varchar(500) | 3–500 characters after trimming |
| escrow_balance | bigint | ≥ 0, escrow just before settlement |
| rent_owed | bigint | ≥ 0 |
| fees_owed | bigint | ≥ 0 |
| to_landlord | bigint | = min(escrow_balance, rent_owed + fees_owed) |
| to_tenant | bigint | = escrow_balance − to_landlord |
| shortfall | bigint | = rent_owed + fees_owed − to_landlord |
| journal_entry_id | uuid FK NULL UNIQUE | NULL exactly when escrow_balance = 0 |
| actor_type / actor_id | | admin user or operator |
| created_at | timestamptz | |

The CHECKs enforce the three equalities above. Row triggers and the TRUNCATE trigger use
`forbid_mutation()`.

## journal_entries (changed)

The `ck_journal_entries_source_type` constraint gains `rto_settlement`, and
`SourceType.RTO_SETTLEMENT` is added in `app/domain/ledger.py`.

Settlement entry, with `source_ref` = `end:<agreement_id>`:

| Account | Side | Amount |
|---|---|---|
| 2200-<agreement> equity escrow | Debit | escrow_balance |
| 2300-<landlord> rent payable | Credit | to_landlord (if > 0) |
| receipts of the tenant | Credit | to_tenant (if > 0) |

## Computed (never stored)

| Figure | Definition |
|---|---|
| rent_applied(T) | Σ rent-payable credits of the agreement's splits with `effective_at` ≤ T, net of reversals posted ≤ T (`posted_at`), minus Σ `fee` of those splits that were not reversed |
| month_unpaid(k, T) | clamp(k·rent − rent_applied(T), 0, rent) |
| late month k (now) | now ≥ cutoff_k (midnight Dar after the grace deadline) and month_unpaid(k, now) > 0 |
| late_months, days_late | count of late months; Dar today − grace deadline of the oldest late month |
| fees_charged / fees_paid / fees_owed | Σ late fee amounts / Σ `fee` of non-reversed splits / charged − paid |
| fees_pending | Σ `due_fees(now)` not yet charged (shown in views only) |
| status | ended → outcome; late_months ≥ threshold → `in_default`; ≥ 1 → `late`; else `current` |
| next_due_date, next_grace_deadline | the oldest month not yet fully covered, or the next month to come due |

## State transitions

```text
          (payments cover late months)
   current ⇄ late ⇄ in_default ──admin end──▶ converted | forfeited  (terminal)
```

Only `in_default → converted|forfeited` is an action. Every other transition follows from
payments and the date.

## Audit actions (new)

All of these contain no phone numbers.
- `rto.late_fee_charged`: {month_index, due_date, unpaid_at_deadline, bps, amount, trigger}
- `rto.agreement_ended`: {outcome, reason, escrow_balance, to_landlord, to_tenant, shortfall,
  entry_no}
- `rto.late_check_run`: {agreements_checked, fees_charged, fee_total, trigger}
- `rto.split_posted` gains the `fee` detail.
