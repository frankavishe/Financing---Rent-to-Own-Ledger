# Research: Rent-to-Own Split and Equity Vesting

## R1. Receipt and split in one transaction
- **Decision**: `services.ledger.post_entry` gains a keyword `commit: bool = True`. With `False`
  it flushes, records its audit row and leaves the commit to the caller. `_post_receipt` and
  `allocate_suspense` (phase 003) call it with `commit=False`. The existing final `db.commit()`
  in `ingest`/`allocate_suspense` then commits the receipt entry, the payment event or
  allocation, the split entry, the `rto_splits` row and all audit rows together.
- **Rationale**: The spec says a payment is never credited and left unsplit for a tenant with an
  active agreement. Today `post_entry` commits immediately, so the receipt would be durable
  before the event and split exist. The default stays `True`, so 002 callers are unchanged.
- **Race behavior**: Unique-index conflicts still surface inside savepoints. A concurrent twin
  blocks on the unique index until the winner commits, then sees it and takes the duplicate
  path.
- **Alternatives**:
  - Post the split after commit, plus a reconciliation sweep: this leaves windows of unsplit
    credit and needs another job.
  - An outbox: overkill for one in-process consumer.

## R2. Serializing splits per agreement
- **Decision**: Before computing a split, `SELECT … FROM rto_agreements WHERE id = :id FOR UPDATE`.
  Rent applied and escrow balance are read after the lock is taken.
- **Rationale**: Two payments for the same tenant arriving together must not both see
  "200,000 rent owed". A row lock is held until the enclosing transaction commits, which per R1
  includes the split entry. The second payment then sees the first one's postings. Other tenants
  are unaffected.
- **Alternatives**:
  - Advisory locks: equivalent, but less self-documenting.
  - SERIALIZABLE isolation: retries would leak into the webhook path.

## R3. Where rent and equity amounts live
- **Decision**: They are not stored on `rto_splits`.
  - Rent applied for an agreement = Σ credit postings to the agreement's rent payable account in
    entries referenced by that agreement's `rto_splits`.
  - Equity = the balance of the agreement's escrow account.
  - Per-split portions are read from the split entry's postings.
  - `rto_splits.source_amount` stores the amount that was offered to the split (the payment
    amount, or the receipts balance at apply time), so unapplied = source_amount − rent −
    equity.
- **Rationale**: This follows Constitution I: derived figures come from the ledger, and storing
  portions would duplicate postings. `source_amount` is an input fact, not a derivation.
- **Alternatives**: Store `rent_amount`/`equity_amount` with a consistency check. This is
  redundant, and two sources of truth can drift.

## R4. Ownership percentage
- **Decision**: `Decimal(equity) * 100 / Decimal(price)`, quantized to `0.01` with
  `ROUND_DOWN` under a local context of precision 40, then `min(result, Decimal("100.00"))`. It
  is serialized as a string with exactly two decimals.
- **Rationale**: Rounding down never overstates ownership, which is the legally conservative
  choice. The default context precision of 28 is enough for 9e15, but an explicit local context
  makes the result independent of global state. A string avoids float in JSON (Constitution II).

## R5. Due dates and months due
- **Decision**:
  - `due_date(start, y, m) = date(y, m, min(start.day, last_day(y, m)))`
  - `months_due(start, d)`:
    - if d < start, then 0
    - otherwise k = (d.year − start.year)·12 + (d.month − start.month), and the result is
      k + 1 if d ≥ due_date(start, d.year, d.month), else k
  - `rent_owed = max(0, months_due·rent − rent_applied)`
- **Rationale**: This matches the spec's edge cases. The first month is due on the start date,
  and a start on the 31st falls due on Feb 28/29. Rent is never prepaid, because extra money
  goes to equity, not future months.
- **The "as of" moment**:
  - Matched receipt: `payment_events.received_at`.
  - Suspense allocation and apply: the current time.
  - The time is converted to a Dar es Salaam date (R6).

## R6. Time zone without tzdata
- **Decision**: `DAR = timezone(timedelta(hours=3), "EAT")`, and
  `dar_date(dt) = dt.astimezone(DAR).date()`.
- **Rationale**: `zoneinfo` has no system database on Windows, and adding `tzdata` just for one
  fixed-offset zone isn't worth it. Tanzania has used UTC+3 with no DST since 1961. The frontend
  keeps using `Africa/Dar_es_Salaam` through `Intl`.

## R7. Split entry shape and skip rule
- **Decision**:
  - Lines: D receipts (rent + equity), C rent payable (rent, if > 0), C escrow (equity, if > 0).
  - If rent + equity = 0 (escrow full and no rent owed), nothing is posted and no `rto_splits`
    row is written. Audit `rto.split_skipped` is recorded instead. The money stays as unapplied
    credit.
  - `source_type = rto_split`.
  - `source_ref = split:<payment_event_id>` (42 chars) or `apply:<agreement_id>:<n>` (≤ 50
    chars), where n = 1 + the number of earlier applies, counted under the lock.
- **Rationale**: Postings must be > 0 (002 CHECK). Idempotency is enforced in three places:
  the ledger (`uq_journal_entries_source`), `rto_splits.payment_event_id` UNIQUE, and the phase
  003 event dedupe that stops a replayed webhook before it reaches the split.

## R8. Account codes and ownership
- **Decision**:
  - Escrow is `2200-<agreement uuid hex[:12]>`, named "Equity escrow – <property label[:80]>",
    type liability, owner tenant.
  - Rent payable is `2300-<landlord uuid hex[:12]>`, named "Rent payable – <first name>", type
    liability, owner landlord.
  - Both are ensured at agreement creation, through `create_account` plus a DuplicateAccountCode
    fallback, as in 003 `ensure_receipts_account`.
- **Rationale**: Deterministic codes make the ensure step idempotent. With the tenant as owner,
  the existing 002 "my accounts" view shows the escrow to the tenant, and with the landlord as
  owner it shows rent payable to the landlord. Accounts are never created during a split, so
  the split path doesn't commit early.

## R9. Agreement creation race
- **Decision**: The service checks for an active agreement first. If two creations race, the
  partial unique index `uq_rto_agreements_active_tenant` rejects the loser, which surfaces as
  `AgreementExistsError` (409).
- **Note**: Accounts created by the losing attempt stay (accounts are permanent). An escrow
  account with no agreement is harmless. It is inactive in effect and has a zero balance.
  Because the agreement id is generated client-side (`uuid4()`) before the escrow account, the
  escrow code is known up front.
