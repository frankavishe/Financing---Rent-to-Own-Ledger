# Data Model: Co-Buying Cap Table

Migration `0006_co_buyers` revises `0005_late_rules`. Money is `BIGINT` whole shillings. Times
are `timestamptz` (UTC).

## rto_co_buyers (new; leave columns set once)

| Column | Type | Rules |
|---|---|---|
| id | uuid PK | `gen_random_uuid()` |
| agreement_id | uuid FK → rto_agreements | NOT NULL, ON DELETE RESTRICT |
| user_id | uuid FK → users | NOT NULL |
| is_lead | boolean NOT NULL DEFAULT false | |
| joined_at | timestamptz NOT NULL | `clock_timestamp()`. Backfilled rows use the agreement's `created_at`. |
| added_by_type / added_by_id | varchar(16) / uuid NULL | as the 004 actor columns |
| left_at | timestamptz NULL | set once, on removal or ending |
| left_reason | varchar(16) NULL | `removed` or `ended` |
| removed_by_type / removed_by_id | varchar(16) NULL / uuid NULL | only when `left_reason = 'removed'` |
| remove_reason | varchar(500) NULL | 3–500 characters, only when removed |

Constraints and indexes:
- Partial unique index `uq_rto_co_buyers_live_user` on `(user_id) WHERE left_at IS NULL`: one
  live membership per person.
- Partial unique index `uq_rto_co_buyers_lead` on `(agreement_id) WHERE is_lead`: one lead.
- UNIQUE `(agreement_id, user_id) WHERE left_at IS NULL`: no duplicate live rows. The
  `user_id` index already covers it, and this one is kept for clarity.
- CHECK `(left_at IS NULL) = (left_reason IS NULL)`.
- CHECK `left_reason IN ('removed','ended')`.
- CHECK that `remove_reason`, `removed_by_type` and `removed_by_id` are set only when
  `left_reason = 'removed'`. `removed_by_id` may be NULL for an operator.
- CHECK `NOT (is_lead AND left_reason = 'removed')`.
- Index on `(agreement_id, joined_at)`.
- Guard trigger `rto_co_buyers_guard()`:
  - DELETE raises.
  - UPDATE raises unless `OLD.left_at IS NULL`, and only the leave columns change, from NULL.
  - TRUNCATE uses `forbid_mutation()`.

Backfill:
- One row per existing agreement: `user_id = tenant_user_id`, `is_lead = true`,
  `joined_at = created_at`, with the actor copied from `created_by_*`.
- When the agreement has an `rto_agreement_endings` row, also `left_at = ending.created_at` and
  `left_reason = 'ended'`.

## rto_splits (changed)

| Column | Type | Rules |
|---|---|---|
| payer_user_id | uuid FK → users NOT NULL | The co-buyer whose payment or receipts were split. Backfilled from `rto_agreements.tenant_user_id`. |

- New index on `(agreement_id, payer_user_id)`.
- The table stays append-only. The trigger is dropped only around the backfill, as in 0005.

## rto_ending_returns (new, append-only)

| Column | Type | Rules |
|---|---|---|
| id | uuid PK | |
| ending_id | uuid FK → rto_agreement_endings | NOT NULL |
| user_id | uuid FK → users | NOT NULL |
| amount | bigint | > 0 |
| created_at | timestamptz | `clock_timestamp()` |

- UNIQUE `(ending_id, user_id)`.
- Row triggers and the TRUNCATE trigger use `forbid_mutation()`.
- Invariant (tested; the service writes both in one transaction): Σ amount = the ending's
  `to_tenant`.
- Backfill: one row per existing ending with `to_tenant > 0`, for the agreement's tenant.

`rto_agreement_endings` keeps `to_tenant` as the total returned to co-buyers.

## Computed (not stored)

**CapTableRow**: `user`, `is_lead`, `joined_at`, `left_at`, `left_reason`, `contributed`,
`equity_share_pct`, `property_pct`.
- `contributed` = Σ escrow credit of that payer's non-reversed split entries for the agreement.
- `equity_share_pct` = floor₂(contributed × 100 ÷ Σ contributed), or 0.00 when the sum is 0.
- `property_pct` = floor₂(contributed × 100 ÷ price), capped at 100.00.

**CapTable**:
- `rows`
- `unattributed`: escrow − Σ contributed, shown only when it is not 0 (research R3)
- `total_contributed`
- `total_property_pct`: the agreement's `ownership_pct`
- `shares_sum_below_100`: a flag for the rounding note

For ended agreements, the table is frozen at the ending (R3).

## Pure rules (`app/domain/rto.py`)

- `MAX_CO_BUYERS = 10`
- `share_pct(part: int, whole: int) -> Decimal`: rounds down, 2 places.
- `largest_remainder(total: int, weights: list[int], order: list[int]) -> list[int]`: research
  R5.

## State: membership

```
(added) ──► live ──remove (non-lead, contributed = 0)──► left: removed
             └──── agreement ended (convert/forfeit) ───► left: ended
```
Left is final. A removed person may be added again as a new row.

## Audit actions (no phone numbers)

- `rto.co_buyer_added`: agreement_id, user_id, is_lead, co_buyer_count.
- `rto.co_buyer_removed`: agreement_id, user_id, reason.
- `rto.split_posted`: gains `payer_user_id`.
- `rto.credit_applied`: gains `payer_user_id`.
- `rto.agreement_ended`: gains `returns: [{user_id, amount}]`.
