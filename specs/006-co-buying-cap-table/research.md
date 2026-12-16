# Research: Co-Buying Cap Table

All open points are resolved. Each entry gives the decision, the reasoning and the alternatives
that were rejected.

## R1 – Membership table, not extra columns on the agreement

**Decision**: A new table, `rto_co_buyers`, has one row per person per agreement.
- The agreement's `tenant_user_id` stays and is the **lead**. Its row has `is_lead = true`.
- A row is never deleted. Leaving sets `left_at`, `left_reason` (`removed` or `ended`) and, for
  removals, who removed them and why. This happens once.
- "Live" means `left_at IS NULL`. Two partial unique indexes enforce the rules: one on
  `(user_id) WHERE left_at IS NULL`, so a person has at most one live membership; and one on
  `(agreement_id) WHERE is_lead`, so there is exactly one lead.
- A guard trigger (as for `rto_agreements_guard`) allows UPDATE only to set the leave columns,
  and only from NULL. It blocks DELETE and TRUNCATE.

**Rationale**: The index makes "a person is a co-buyer on at most one active agreement" a
database guarantee, so a control number can lead to at most one agreement. Keeping
`tenant_user_id` means the 004/005 code and tests that use it still work.

**Rejected**:
- An array of user ids on the agreement: it can't be indexed for uniqueness, and the agreement
  row is immutable.
- Dropping `tenant_user_id`: churn across every 004/005 query and test, for no gain.

## R2 – Attribution through `rto_splits.payer_user_id`

**Decision**: Add `payer_user_id` (NOT NULL, FK users) to `rto_splits`. For payments, it is the
credited tenant (`split_for_event`'s `tenant_id`). For applies, it is the co-buyer whose
receipts were applied.

A co-buyer's contribution is the escrow credit in their non-reversed split entries. These are
the same postings `split_views` already reads, together with `ledger_service.reversed_by_map`.

The migration backfills existing splits from the agreement's tenant. It drops and recreates the
append-only trigger, as 0005 did for `fee`.

**Rationale**: Constitution I says derived figures must be computable from the ledger. The
escrow credit lives in the journal entry, and the split row only says *who* it belongs to.
Reversing a split entry removes that co-buyer's contribution automatically.

**Rejected**:
- One escrow sub-account per co-buyer: it is the most "ledger-native" option, but it changes
  004/005 escrow maths, the ending entry and every equity query. It also needs a migration that
  re-posts history. The split record already gives exact attribution.
- Storing contributions as a running total: a cached projection with no benefit at this scale.

## R3 – The cap table is computed on read

**Decision**: `cap_table(db, agreement)` returns one row per membership, live or left, ordered
by `joined_at` then `id`. Removed co-buyers always have 0 contributed. Each row has:
- `contributed`
- `equity_share_pct = share_pct(contributed, Σ contributed)`
- `property_pct = ownership_pct(contributed, price)`

Totals hold Σ contributed and the agreement's existing `ownership_pct`.

If escrow ≠ Σ contributed, an **"Unattributed"** row shows the difference. This can only
happen through a manual 002 adjusting entry on an escrow account. Totals then still equal the
escrow balance.

After ending, the table is frozen as it was at ending: it ignores the settlement entry, which
only debits escrow.

**Rationale**: SC-001 says Σ contributions = escrow for all flows this feature controls, and the
unattributed row keeps the view honest if someone posts by hand.

## R4 – Rounding

**Decision**:
- `share_pct(part, whole)` is `part × 100 / whole`, rounded down to 2 places, and `0.00` when
  `whole = 0`. It shares its quantize logic with the existing `ownership_pct` helper, which is
  refactored into a common `_floor_pct`.
- Shares may sum to less than 100.00. The UI shows a note when they do.
- Shilling amounts are never rounded.

**Rejected**: Largest-remainder on percentages so they show 100.00. It would make one person's
displayed share larger than their exact share, against the 004 "never rounded up" rule.

## R5 – Ending returns use largest remainder

**Decision**: The pure function `largest_remainder(total, weights, order) -> list[int]` works
like this:
- each share is `total × w // Σw`
- the leftover shillings go one each, by largest fractional remainder (`total × w mod Σw`),
  with ties going to the lower `order` (joined_at)
- zero weights get 0, the result sums to `total`, and negative inputs raise `ValueError`
- when `Σw = 0` and `total > 0`, everything goes to the lead; this only happens with unattributed
  escrow from a manual entry

`end_agreement` uses it on `to_tenant` (the total, as in 005) with the cap-table contributions
as weights. It posts **one** entry with one credit line per co-buyer with a return
(`ensure_receipts_account` per person) and inserts one append-only `rto_ending_returns` row per
nonzero return. All live memberships get `left_at = ending time` and `left_reason = 'ended'`.

**Rationale**: FR-010 and SC-003: each return is within 1 shilling of the exact share, and the
sum is exact. The rule is deterministic.

**Rejected**: Proportional to property % (already rounded), and giving the remainder to the lead
(biased).

## R6 – Routing and locking

**Decision**:
- `active_agreement(db, user_id)` and `active_agreement_for_update` find the agreement through
  the live membership: a join to `rto_co_buyers WHERE left_at IS NULL`, with the agreement
  locked `FOR UPDATE OF rto_agreements`. After the lock is taken, the membership is re-read
  (`populate_existing`). If the person was removed while we waited, the result is None and the
  payment stays unsplit.
- `add_co_buyer` and `remove_co_buyer` take the same agreement lock, so membership changes,
  payments and endings for one agreement are serialized. FR-007 needs nothing new: the 004 lock
  is per agreement, not per tenant.
- `create_agreement` inserts the lead membership in the same transaction. The membership index
  refuses a person who is already a live co-buyer elsewhere. The service checks first, for a
  clear 409.
- `services/payments.py` does not change: it already passes the credited tenant to
  `split_for_event`, which becomes the payer.

## R7 – Who sees what

**Decision**:
- **Co-buyers** (any membership, live or left) see:
  - the agreement detail with `co_buyers` (names, lead flag, joined and left dates), the
    `cap_table` and their own `ending_return`
  - splits where they are the payer, so no one else's receipts
- **Landlords** see `co_buyers` names and the `cap_table` for their own agreements. No splits
  are shown, as before.
- **Admins** see everything, plus `payer` on each split, and each live co-buyer's unapplied
  credit for the apply-credit picker.
- `unapplied_credit` in the summary is the viewer's own receipts when the viewer is a co-buyer.
  Otherwise it is the lead's, which is unchanged for 004/005 callers.
- The ending reason is shown to admins and to every co-buyer (005 showed it to "the tenant it
  concerns").
- `visible_agreement`, `my_agreement` and `last_agreement` use memberships.
- No response, audit record, log or CLI output carries a phone number. The add-co-buyer request
  takes a phone number, but it is never echoed back.

## R8 – Removal rule

**Decision**: Removal is allowed only for a live, non-lead co-buyer whose `contributed` is 0,
checked under the agreement lock. Removing the lead gives 409 "The lead co-buyer cannot be
removed". A contribution greater than 0 gives 409 "Co-buyer has contributed equity". The reason
must be 3–500 characters (reuse `validate_reason`).

A removed person can be added again later to any agreement, as a new row.

## R9 – Cap of 10

**Decision**: `MAX_CO_BUYERS = 10` live members (lead included), checked in the service under
the lock. It is a constant in `domain/rto.py`, not a DB constraint (the count is across rows).

## R10 – Compatibility (SC-005)

**Decision**:
- Every 004/005 test must pass unchanged, except where a helper signature gains an optional
  argument.
- `make_agreement` in `tests/conftest.py` creates the lead membership automatically, through
  the service.
- `split_credit` gains a required keyword `payer_user_id`. The only callers are internal:
  `split_for_event` and `apply_unapplied`.
- The `AgreementSummary` fields stay. New fields are additive.
