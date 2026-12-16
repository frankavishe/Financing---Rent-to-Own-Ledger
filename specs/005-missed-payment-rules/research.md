# Research: Missed-Payment Rules

All open points are resolved. Each entry gives the decision, the reasoning and the alternatives
that were rejected.

## R1 – Fee rate stored as basis points

**Decision**: Store `late_fee_bps` as an integer from 0 to 2500, so 5.00% is 500.
- The API accepts and returns the rate as a string with exactly 2 decimals ("5.00").
- `fee = unpaid * bps // 10000`, which rounds down to whole shillings.

**Rationale**: Constitution II requires integer money and deterministic arithmetic. With basis
points, every fee is integer math and needs no `Decimal` context.

**Rejected**:
- `NUMERIC(5,2)` with Decimal math: it works, but it brings a rounding mode into money math.
- A float: never.

## R2 – Fees are obligations, not ledger postings

**Decision**: Charging a fee inserts an append-only `rto_late_fees` row and posts nothing to the
ledger. Money moves only when a split credits the fee portion to the landlord's rent payable.
`fees_owed = Σ fee.amount − Σ fee portion of non-reversed splits`.

**Rationale**: This matches phase 004, where rent owed is computed and never accrued. Accruing a
fee would need a tenant receivable asset and a fee-income account. The platform holds no income,
because the fee belongs to the landlord. The ledger would also record money the tenant may never
pay.

**Rejected**: accruing fees (debit a tenant receivable, credit landlord payable). It is more
complex, it would change the meaning of the landlord's balance before any cash arrives, and
there is no write-off flow yet.

## R3 – Effective time on splits, for the fee basis

**Decision**: Add `effective_at` (timestamptz) to `rto_splits` and set it to the split's `as_of`:
- the payment's `received_at` for webhook and simulated payments
- the moment of allocation for suspense allocations
- the moment of the apply for applies

`rent_applied(db, agreement, as_of=T)` sums only splits whose `effective_at` is at or before T,
less reversals posted at or before T (the reversal entry's `posted_at`). The fee basis for month *k* is
`month_unpaid(k, rent, rent_applied(as_of=cutoff_k))`. `rto_splits` also gets a `fee` column.
For each split, rent = rent-payable credit in its entry − `fee`.

**Rationale**: A fee must not depend on when lateness is checked (SC-001). `JournalEntry.posted_at`
is the wall-clock insert time, and it differs from the payment's business time when a
notification is late or tests use back-dated simulations. Existing 004 rows backfill
`effective_at = created_at` and `fee = 0`. New rows default `effective_at` to the insert time
(`clock_timestamp()`) when a caller does not set it.

**Rejected**:
- Using `JournalEntry.posted_at`: it gives wrong bases for back-dated payments.
- Snapshotting rent applied on every split: redundant with the postings.

## R4 – When fees are charged: lazily, plus a daily check

**Decision**: `assess_agreement(db, agreement, now, trigger)` runs:
- at the start of `split_credit` (with `now` = the split's `as_of`), under the agreement row
  lock that 004 already takes;
- from `assess_all`, which is used by `POST /rto/late-check` (trigger `check`) and by the CLI
  `rto assess-late` (trigger `operator`).

`assess_all` locks and commits each agreement separately, so one failure doesn't block the rest.
GET views call the pure `due_fees(...)` and add the not-yet-charged amounts in memory, so a read
never writes.

**Rationale**:
- No scheduler exists in the stack. A CLI that Windows Task Scheduler or cron can run daily is
  enough, and lazy charging means a skipped day loses nothing.
- Splits and charging are serialized by the same row lock.
- UNIQUE (agreement_id, due_date) on `rto_late_fees`, inserted in a savepoint, backs up the
  idempotency.

**Rejected**: an in-process background scheduler (APScheduler). It adds a new dependency and
behaves badly with several workers.

## R5 – The lateness model

**Decision**: Months are indexed k = 1..months_due.
- Due date of month k: the 004 `due_date` rule.
- Deadline: `due + grace_days`. Cutoff: midnight in Dar at the start of `deadline + 1`.
- Month k is **late now** when `now ≥ cutoff_k` and `rent_applied(now) < k·rent`.
- `late_months` = the number of such k.
- `days_late` = (Dar today − deadline of the oldest late month) in days, or 0.
- Status:
  - an ended agreement → its outcome;
  - `late_months ≥ default_after_months` → `in_default`;
  - `late_months ≥ 1` → `late`;
  - otherwise `current`.
- A fee is due for month k when it is late or was late at its cutoff, and also:
  - its deadline ≥ `fees_from`;
  - it has no fee row yet;
  - `month_unpaid(k, rent, rent_applied(as_of=cutoff_k)) > 0`;
  - the computed amount is > 0.

A month that was paid late after its cutoff still gets its fee if the fee was never charged,
because the basis is taken at the cutoff.

**Rationale**: Oldest-first coverage follows from 004's cumulative `rent_owed`. Dar dates reuse
the fixed UTC+3 offset from 004 R6.

## R6 – Ending: settlement entry and its source

**Decision**: Add the new journal source type `rto_settlement`, with `source_ref`
`end:<agreement_id>`, so retries are idempotent through `post_entry`. In one transaction, under
the row lock:
1. Assess fees.
2. Require `in_default`.
3. Compute: E = escrow balance, owed = rent_owed_now + fees_owed, to_landlord = min(E, owed),
   to_tenant = E − to_landlord, shortfall = owed − to_landlord.
4. When E > 0, post: debit escrow E, credit rent payable to_landlord (if > 0), credit receipts
   to_tenant (if > 0). The receipts account comes from `payments.ensure_receipts_account`.
5. Insert `rto_agreement_endings`.
6. Set `is_active = false`.
7. Write the audit record.
8. Commit.

The to_landlord part does not create a split row. The landlord's balance rises, but rent applied
for this agreement stays the same. That is correct, because the agreement is closed and its
figures freeze at the ending record.

**Rationale**:
- One balanced entry, traceable by reference.
- The partial unique index frees the tenant for a new agreement.
- Recording the shortfall keeps the full position visible without inventing a collection flow.

**Rejected**: posting through `split_credit` with a synthetic "split". That mixes the settlement
into the split history and into the figures for rent applied.

## R7 – Agreements that already exist and `fees_from`

**Decision**: Add a `fees_from date NOT NULL` column.
- The migration sets it to the migration's Dar date for existing rows.
- `create_agreement` sets it to `start_date`.
- The 0004 guard function is replaced so that the new columns are immutable as well.

**Rationale**: This prevents retroactive fees (spec edge case) and keeps the terms immutable
(FR-001).

## R8 – Status filter on the admin list

**Decision**: `list_agreements(status=...)` loads the agreements ordered by `created_at`,
computes each one's figures and filters in Python before paginating. `total` reflects the
filtered count.

**Rationale**: The status is computed, not stored (FR-002). At the current pilot scale (fewer
than a few hundred agreements) this is cheap. If the list grows, a materialized daily status
snapshot can be added later.

**Rejected**: storing the status in a column. It contradicts FR-002 and needs a writer that
keeps it fresh.

## R9 – Impact on phase 004 tests

The new fee rules change the outcome of 004 scenarios in which rent stays unpaid past its grace
deadline, such as the "two months due" split. The `make_agreement` test helper gains `late_fee_bps`
(default **0** in the helper), `grace_days` and `default_after_months` parameters, so 004
service-level tests keep their expectations. 004 API tests that create agreements through
`POST /rto/agreements` get the production default of 5%. Any of them whose dates cross a grace
deadline either send `late_fee_pct: "0.00"` or update their expectations. New tests always set
the fee terms explicitly.
