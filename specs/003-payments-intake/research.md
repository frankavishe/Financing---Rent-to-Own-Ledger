# Research: Payments Intake

## R1. Control number format
- **Decision**: 12 digits: the prefix `9`, then 10 random digits from `secrets`, then a Luhn check
  digit. A collision on UNIQUE retries up to 5 times.
- **Rationale**: The number is easy to type on a phone keypad. Luhn catches every single-digit typo
  and most adjacent transpositions, and a number that fails the check goes straight to suspense. The
  fixed `9` prefix keeps the space distinct from 12-digit GePG control numbers (which start with
  `99` in practice, though we don't rely on that) and leaves room for other prefixes later. 10
  random digits give 10¹⁰ numbers, so collisions are negligible.
- **Alternatives**:
  - Sequential numbers: guessable, and they leak the tenant count.
  - Alphanumeric: awkward to type on mobile-money menus.
  - Phone number as the reference: exposes PII.

## R2. Where a tenant's receipts accumulate
- **Decision**: One liability account per tenant, with code `2100-<first 12 hex chars of the user
  UUID>` and name `Tenant receipts – <first name>`, owned by the tenant. It is created on demand by
  issuing a control number or by allocating suspense to that tenant. Lookup uses the deterministic
  code.
- **Rationale**: Receipts are money the platform holds on the tenant's behalf until phase 004 splits
  it, so it is a liability. A deterministic code makes `ensure_receipts_account` idempotent without
  a new link table, and the 002 owner-scoped views show it to the tenant automatically.
- **Alternatives**: A code based on the control number was rejected, because allocation may happen
  before any number exists.

## R3. Idempotency and races
- **Decision**: There are two layers.
  - **Ledger**: `post_entry` is idempotent on (`mobile_money_receipt`, `mock:<txn_id>`).
  - **Events**: `payment_events` UNIQUE (provider, provider_txn_id).

  `ingest` works like this:
  1. Look up an existing event. If one exists, it's a duplicate.
  2. Otherwise post the entry, then insert the event in a savepoint.
  3. On an IntegrityError from a concurrent twin, re-read the event and treat it as a duplicate.
     `post_entry` already returns the twin's entry, because the payload is identical.

  For allocation, UNIQUE (payment_event_id) on `suspense_allocations` and the ledger source_ref
  `alloc:<event_id>` mean a lost race surfaces as 409.
- **Rationale**: The 002 ledger already handles concurrent identical posts, so reusing it avoids
  any double-post window.
- **Alternatives**: Advisory locks or `SELECT … FOR UPDATE` would add complexity for no extra
  guarantee.

## R4. Duplicate with different content
- **Decision**: The first outcome stands. The response carries `duplicate: true, mismatch: true`,
  and an audit row `payments.duplicate_mismatch` records which fields differed (`amount`,
  `reference`) but not their values.
- **Rationale**: Providers own their transaction ids, so a changed payload is a provider bug or
  tampering that someone needs to look at. It's not a second payment.

## R5. What is stored for rejected notifications
- **Decision**:
  - **Signature failure**: nothing goes into `payment_events`, because an unverified sender must
    not be able to fill the table. The audit row `payments.signature_rejected` holds only the
    payload hash.
  - **Valid signature, invalid content** (amount or currency): stored with outcome `rejected` and a
    `reject_reason`, and no entry is posted. This requires a usable `transaction_id`. Without one
    the response is 400 and nothing is stored.
- **Rationale**: This follows the spec (FR-004, FR-006, FR-010) and keeps the event key non-null.

## R6. Signature scheme (mock)
- **Decision**: The header `X-Mock-Signature` carries the hex HMAC-SHA256 of the **raw request
  bytes**, keyed with `MOCK_PROVIDER_SECRET`, and is compared with `hmac.compare_digest`. The raw
  body is read before JSON parsing.
- **Rationale**: Real providers (Selcom, ClickPesa) use HMAC schemes over the body, so the mock
  exercises the same code shape.

## R7. Status model
- **Decision**: The stored, immutable `outcome` is one of `matched | suspense | rejected`. The
  displayed status is `allocated` when an allocation row exists, otherwise the outcome.
- **Rationale**: Append-only tables can't hold a mutable status column (Constitution I).

## R8. Masking the payer number
- **Decision**: The adapter normalizes the MSISDN with `normalize_tz_phone`. When that fails it
  stores `unknown`. It keeps only `+255 X•• ••• NNN`: the first national digit and the last 3. The
  raw MSISDN is discarded before the payment leaves the adapter.
- **Rationale**: The mask is enough for an admin to work out who paid without storing PII
  (Constitution VII).

## R9. Simulator gating
- **Decision**: The setting `PAYMENT_SIMULATOR_ENABLED` defaults to true, but the effective value
  is `enabled and APP_ENV != "production"`. When it is disabled, `POST /payments/simulate` returns
  404 and the desk hides the form. The CLI `simulate-payment` uses the same check.
- **Rationale**: The simulator can't be turned on in production by mistake.

## R10. Entry descriptions
- **Decision**:
  - matched: `Mobile money receipt <txn_id>`
  - suspense: `Unallocated mobile money receipt <txn_id>`
  - allocation: `Allocation of <txn_id>: <note>`, truncated to 200 characters

  Descriptions never include the payer's phone number.
