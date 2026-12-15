# API Contract: Rent-to-Own (`/rto`)

All endpoints require `Authorization: Bearer <token>`:
- no token, or an invalid one → 401 `{"detail":"Not authenticated"}`
- missing role → 403 `{"detail":"Forbidden"}`

Money is `{"amount": <int>, "currency": "TZS"}`. Times are ISO-8601 UTC, and dates are
`YYYY-MM-DD`. Percentages are strings with exactly two decimals.

## Shared shapes
```jsonc
// PartyOut (names only, never phone numbers)
{ "user_id": "uuid", "name": "Amina Juma" }

// AgreementSummary
{ "id": "uuid", "property_label": "Kigamboni plot 12, house B",
  "tenant": PartyOut, "landlord": PartyOut,
  "purchase_price": Money, "monthly_rent": Money, "start_date": "2027-01-05",
  "is_active": true, "created_at": "...",
  "escrow_account_code": "2200-1a2b3c4d5e6f", "rent_payable_account_code": "2300-9f8e7d6c5b4a",
  "equity": Money, "remaining": Money, "ownership_pct": "0.50",
  "rent_applied": Money, "months_due": 1, "rent_owed_now": Money,
  "unapplied_credit": Money }

// SplitOut
{ "id": "uuid", "kind": "payment|apply", "created_at": "...", "entry_no": 17,
  "payment_event_id": "uuid|null", "provider_txn_id": "MM-0001|null",
  "source_amount": Money, "rent": Money, "equity": Money, "unapplied": Money,
  "reversed": false }

// AgreementDetail = AgreementSummary + { "splits": SplitOut[] }   // newest first, max 200
```

## `POST /rto/agreements` (platform_admin)
```json
{ "tenant_phone": "0712345123", "landlord_phone": "0754222333",
  "property_label": "Kigamboni plot 12, house B",
  "purchase_price": 60000000, "monthly_rent": 200000, "start_date": "2027-01-05" }
```
`purchase_price` and `monthly_rent` are strict ints in 1..9e15. `property_label` is 3–120
characters, trimmed.

Responses:
- 201 `AgreementDetail`.
- 404 `{"detail":"Tenant not found"}`, or `{"detail":"Landlord not found"}`.
- 409 `{"detail":"Tenant already has an active agreement"}`.
- 422 `{"detail":"User is not a tenant"}`, `{"detail":"User is not a landlord"}`,
  `{"detail":"Tenant and landlord must differ"}`, `{"detail":"Rent must be less than the
  purchase price"}`, an invalid phone, or a validation error.

## `GET /rto/agreements?limit=50&offset=0` (platform_admin)
Returns 200 `{ "items": AgreementSummary[], "total": n, "limit", "offset" }`, newest first.
`limit` is 1–200.

## `GET /rto/agreements/me` (any signed-in user)
Returns 200 `AgreementDetail` for the caller's active agreement as tenant, or 404 `{"detail":"No
rent-to-own agreement"}`.

## `GET /rto/agreements/{id}` (platform_admin, or the agreement's tenant or landlord)
Returns 200 `AgreementDetail`. Anyone else gets 404 `{"detail":"Agreement not found"}`. It is
404, not 403, so that the existence of other people's agreements isn't revealed.

## `GET /rto/landlord/agreements` (landlord)
Returns 200 `{ "items": AgreementSummary[] }` for agreements where the caller is the landlord,
active first, then newest.

## `POST /rto/agreements/{id}/apply-credit` (platform_admin)
There is no body. It applies the tenant's whole unapplied credit, rent first.

Responses:
- 201 `SplitOut`.
- 404 `{"detail":"Agreement not found"}`.
- 409 `{"detail":"No unapplied credit"}`, `{"detail":"Agreement is not active"}`, or
  `{"detail":"Nothing to apply: no rent owed and equity is full"}`.

## Changes to `/payments` (phase 003)
- `IngestResult` and `PaymentEventOut` gain `"split_entry_no": 18 | null`, the split posted for
  that event if there is one.
- The webhook's behavior is otherwise unchanged. The split runs inside the same request and
  transaction.

## Operator CLI (`uv run python -m app.cli …`)
- `create-agreement --tenant-phone 0712345123 --landlord-phone 0754222333 --property "Kigamboni
  plot 12" --price 60000000 --rent 200000 --start 2027-01-05` prints `agreement <id> escrow
  <code>`.
- It exits 1 on error, with messages that contain no phone numbers. Audit records it with
  `actor_type=operator`.
