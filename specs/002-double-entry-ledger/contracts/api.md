# API Contract: Ledger (`/ledger`)

All endpoints require `Authorization: Bearer <token>`:
- no token, or an invalid one → 401 `{"detail":"Not authenticated"}`
- missing role → 403 `{"detail":"Forbidden"}`

Money is always sent as `{"amount": <int shillings>, "currency": "TZS"}`. Times are ISO-8601 UTC.

## Shared shapes
```jsonc
// Money
{ "amount": 150000, "currency": "TZS" }

// AccountOut
{ "id": "uuid", "code": "2100-T1", "name": "Tenant escrow – Amina", "type": "liability",
  "currency": "TZS", "owner_user_id": "uuid|null", "is_active": true,
  "created_at": "...", "balance": Money }

// PostingOut
{ "account_id": "uuid", "account_code": "1100", "account_name": "...", "side": "D", "amount": Money }

// EntryOut
{ "id": "uuid", "entry_no": 7, "posted_at": "...", "description": "...",
  "source_type": "manual_adjustment|reversal", "source_ref": "ADJ-0001",
  "reverses_entry_id": "uuid|null", "reversed_by_entry_id": "uuid|null",
  "actor_type": "user", "actor_id": "uuid|null", "total": Money, "postings": [PostingOut] }
```

## Accounts
### `GET /ledger/accounts` (any signed-in user)
Returns 200 `AccountOut[]`, ordered by code. Admins get every account; everyone else gets only
accounts where `owner_user_id = me`.

### `POST /ledger/accounts` (platform_admin)
```json
{ "code": "2100-T1", "name": "Tenant escrow – Amina", "type": "liability", "owner_user_id": "uuid|null" }
```
Responses:
- 201 `AccountOut` (balance 0)
- 409 `{"detail":"Account code already exists"}`
- 422 for validation errors, an unknown type, or an unknown owner (`owner_user_id: user not found`)

### `GET /ledger/accounts/{id}?limit=50&offset=0` (owner or platform_admin)
Returns 200:
```jsonc
{ "account": AccountOut,
  "lines": [ { "entry_id": "uuid", "entry_no": 7, "posted_at": "...", "description": "...",
               "side": "C", "amount": Money, "running_balance": Money } ],   // newest first
  "total_lines": 1, "limit": 50, "offset": 0 }
```
Returns 404 `{"detail":"Account not found"}` when the account doesn't exist or the caller is not
allowed to see it. `limit` is 1–200 (default 50), `offset` ≥ 0.

## Entries (platform_admin)
### `GET /ledger/entries?limit=50&offset=0`
Returns 200 `{ "items": EntryOut[], "total": n, "limit", "offset" }`, newest first.

### `GET /ledger/entries/{id}`
Returns 200 `EntryOut`, or 404 `{"detail":"Entry not found"}`.

### `POST /ledger/entries`
```json
{ "description": "Opening deposit for Amina", "reference": "ADJ-0001",
  "lines": [ { "account_id": "uuid", "side": "D", "amount": 150000 },
             { "account_id": "uuid", "side": "C", "amount": 150000 } ] }
```
- `source_type` is `manual_adjustment` and `source_ref` is `reference`.
- `description` is 3–200 characters, trimmed. `reference` is 1–64 characters, trimmed.
- `lines` has 2–50 items. `amount` is a strict int, 1 ≤ amount ≤ 9e15.

Responses:
- 201 `EntryOut`: created.
- 200 `EntryOut`: an identical replay of an existing reference.
- 409 `{"detail":"Reference already used for a different entry"}`
- 422 `{"detail":"Debits (150000) must equal credits (140000)"}`, or a schema error
- 422 `{"detail":"Account not found or inactive: <uuid>"}`

### `POST /ledger/entries/{id}/reverse`
```json
{ "reason": "Posted to wrong tenant" }
```
`reason` is 3–200 characters and becomes the reversal's description.

Responses:
- 201 `EntryOut`: the new reversal entry.
- 404 `{"detail":"Entry not found"}`
- 409 `{"detail":"Entry already reversed"}`, or `{"detail":"A reversal cannot be reversed"}`

## `GET /ledger/trial-balance` (platform_admin)
Returns 200:
```jsonc
{ "rows": [ { "account_id": "uuid", "code": "1100", "name": "...", "type": "asset",
              "debits": Money, "credits": Money, "balance": Money } ],
  "total_debits": Money, "total_credits": Money, "balanced": true }
```

## Operator CLI (`uv run python -m app.cli …`)
- `create-account --code 2100-T1 --name "Tenant escrow" --type liability [--owner-phone 0712345678]`
- `post-entry --description "Opening deposit" --reference ADJ-0001 --line 1100:D:150000 --line 2100-T1:C:150000`
- `reverse-entry --entry-no 7 --reason "Posted to wrong tenant"`

Each command exits 0 on success and prints the account code or the entry number. On error it
exits 1 and prints a message without echoing the phone number. Actions are audited with
`actor_type=operator`.
