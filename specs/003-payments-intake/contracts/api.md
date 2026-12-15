# API Contract: Payments (`/payments`)

Unless noted, endpoints require `Authorization: Bearer <token>`:
- no token, or an invalid one → 401 `{"detail":"Not authenticated"}`
- missing role → 403 `{"detail":"Forbidden"}`

Money is `{"amount": <int>, "currency": "TZS"}`, and times are ISO-8601 UTC, as in 002.

## Shared shapes
```jsonc
// ControlNumberOut
{ "id": "uuid", "number": "912345678903", "tenant_user_id": "uuid", "tenant_name": "Amina Juma",
  "receipts_account_id": "uuid", "receipts_account_code": "2100-1a2b3c4d5e6f",
  "is_active": true, "created_at": "..." }

// PaymentEventOut
{ "id": "uuid", "provider": "mock", "provider_txn_id": "MM-0001",
  "control_number_raw": "9123 4567 8903", "amount": Money | null, "payer_masked": "+255 7•• ••• 123",
  "provider_paid_at": "...|null", "received_at": "...",
  "status": "matched|suspense|allocated|rejected", "reject_reason": "string|null",
  "tenant_user_id": "uuid|null",   // the matched or allocated tenant
  "entry_no": 12, "allocation_entry_no": 15 }  // either may be null

// IngestResult
{ "event_id": "uuid|null", "outcome": "matched|suspense|rejected", "duplicate": false,
  "mismatch": false, "entry_no": 12 }
```

## `POST /payments/webhooks/mock` (no bearer token; signature required)
The mock provider's notification. Header `X-Mock-Signature: <hex HMAC-SHA256(raw body,
MOCK_PROVIDER_SECRET)>`.
```json
{ "transaction_id": "MM-0001", "reference": "912345678903", "amount": 250000,
  "currency": "TZS", "msisdn": "255712345123", "paid_at": "2026-12-15T09:30:00Z" }
```
Responses:
- 200 `IngestResult`: processed. This includes outcome `rejected` (an invalid amount or currency)
  and duplicates (`duplicate: true`, plus `mismatch: true` if the content differs from the
  original).
- 401 `{"detail":"Invalid signature"}`: nothing is stored or posted.
- 400 `{"detail":"Malformed notification"}`: the body is not JSON, or `transaction_id` is
  missing or longer than 50 characters. Nothing is stored.

## `POST /payments/control-numbers` (platform_admin)
```json
{ "phone": "0712345123" }
```
Responses:
- 201 `ControlNumberOut`: newly issued.
- 200 `ControlNumberOut`: the tenant already had an active number.
- 404 `{"detail":"User not found"}`
- 422 `{"detail":"User is not a tenant"}`, or an invalid phone format.

## `GET /payments/control-numbers/me` (any signed-in user)
Returns 200 `ControlNumberOut`, or 404 `{"detail":"No control number issued"}`.

## `GET /payments/receipts/me?limit=50&offset=0` (any signed-in user)
Returns 200 `{ "items": PaymentEventOut[], "total": n, "limit", "offset" }`. These are the events
credited to the caller: matched to their control number, or allocated to them. Newest first.

## `GET /payments/events?status=&limit=50&offset=0` (platform_admin)
`status` is optional and one of `matched|suspense|allocated|rejected`. `suspense` means "in
suspense and not yet allocated".

Returns 200 `{ "items": PaymentEventOut[], "total": n, "limit", "offset", "simulator_enabled": true }`,
newest first. `limit` is 1–200. The desk uses `simulator_enabled` to show or hide the simulator.

## `POST /payments/events/{id}/allocate` (platform_admin)
```json
{ "tenant_phone": "0712345123", "note": "Payer called; typo in reference" }
```
`note` is 3–200 characters, trimmed.

Responses:
- 201 `PaymentEventOut`, with status `allocated`.
- 404 `{"detail":"Payment not found"}`, or `{"detail":"User not found"}`.
- 409 `{"detail":"Payment already allocated"}`, or `{"detail":"Only suspense payments can be
  allocated"}`.
- 422 `{"detail":"User is not a tenant"}`, or a validation error.

## `POST /payments/simulate` (platform_admin; non-production only)
```json
{ "control_number": "912345678903", "amount": 250000, "transaction_id": "SIM-optional" }
```
`amount` is a strict int, 1..9e15. `transaction_id` is optional (1–50 of `A-Za-z0-9._-`) and defaults to `SIM-<random>`.
The endpoint builds a signed mock notification (masked payer `unknown`) and processes it through
the webhook path.

Responses:
- 200 `IngestResult`.
- 404 `{"detail":"Simulator disabled"}`, when it is disabled.

## Operator CLI (`uv run python -m app.cli …`)
- `issue-control-number --phone 0712345123` prints the 12-digit number, or `already issued:
  <number>`.
- `simulate-payment --control-number 912345678903 --amount 250000 [--txn-id SIM-1]` prints
  `<outcome> entry <no>`, or `duplicate …`. It exits 1 when the simulator is disabled.

Both exit 1 on error, print messages without phone numbers, and are audited with
`actor_type=operator`, or `system` for the ingest itself.
