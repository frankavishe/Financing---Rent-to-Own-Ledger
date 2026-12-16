# API Contract: Co-Buying Cap Table (changes to `/rto`)

This contract adds to `specs/004-rto-split-vesting/contracts/api.md` and
`specs/005-missed-payment-rules/contracts/api.md`, and their conventions still apply:
- Bearer auth: 401 / 403.
- Money is `{"amount": int, "currency": "TZS"}`.
- Percentages are strings with exactly 2 decimals.
- No phone numbers in any response.

## Shared shapes (new or extended)
```jsonc
// CoBuyerOut
{ "user_id": "uuid", "name": "Juma Ali", "is_lead": false,
  "joined_at": "...", "left_at": "...|null", "left_reason": "removed|ended|null",
  "unapplied_credit": Money | null }   // admins only (for the apply-credit picker); null otherwise

// CapTableRowOut
{ "user_id": "uuid", "name": "Juma Ali", "is_lead": false, "left_reason": "removed|ended|null",
  "contributed": Money, "equity_share_pct": "75.00", "property_pct": "0.50" }

// CapTableOut
{ "rows": CapTableRowOut[],            // ordered by joined_at
  "unattributed": Money | null,        // only when escrow ≠ Σ contributed (manual adjustment)
  "total_contributed": Money,          // = equity escrow (or the escrow at ending)
  "total_property_pct": "0.66",        // = ownership_pct
  "shares_sum_below_100": true }       // rounding note flag

// AgreementSummary gains:
{ "co_buyer_count": 3 }                // live co-buyers (all co-buyers at ending, for ended agreements)
// "unapplied_credit" is the viewer's own receipts when the viewer is a co-buyer; otherwise the lead's.

// AgreementDetail and landlord items gain:
{ "co_buyers": CoBuyerOut[], "cap_table": CapTableOut }

// SplitOut gains:
{ "payer": PartyOut }                  // name only

// EndingOut gains:
{ "returns": [{ "user_id": "uuid", "name": "…", "amount": Money }] }
// Admins see all returns. A co-buyer sees only their own entry. Landlords see [].
```

Visibility of `splits` in `AgreementDetail`:
- admins: all splits
- co-buyers: only splits where they are the payer
- landlords: unchanged (no splits)

## `POST /rto/agreements/{id}/co-buyers` (platform_admin) – new
```json
{ "phone": "0713000444" }
```
- **201**: `AgreementDetail` with the new co-buyer in `co_buyers` and the cap table.
- **404**: the agreement does not exist, or no user has that phone (`"No user with that phone"`).
- **409**:
  - the agreement has ended: `"Agreement is not active"`
  - the person is already a live co-buyer anywhere: `"Already a co-buyer on an active agreement"`
  - the agreement is full: `"An agreement can have at most 10 co-buyers"`
- **422**:
  - the person lacks the tenant role: `"Co-buyer must have the tenant role"`
  - the person is the landlord: `"The landlord cannot be a co-buyer"`
  - the phone is malformed

## `POST /rto/agreements/{id}/co-buyers/{user_id}/remove` (platform_admin) – new
```json
{ "reason": "Added by mistake" }
```
- **200**: `AgreementDetail`.
- **404**: the agreement does not exist, or the user is not a live co-buyer on it.
- **409**:
  - `"The lead co-buyer cannot be removed"`
  - `"Co-buyer has contributed equity"`
  - `"Agreement is not active"`
- **422**: the reason is not 3–500 characters.

## `POST /rto/agreements/{id}/apply-credit` (changed)
- The body is now optional: `{ "user_id": "uuid" }`. Without it, the lead's credit is applied,
  as in 004.
- **404**: `user_id` is not a live co-buyer of the agreement.
- Otherwise the response is the same as in 004/005, and `SplitOut.payer` is that co-buyer.

## `GET /rto/agreements/me` and `/me/last` (changed)
These now resolve by membership: the caller's live membership, or for `/me/last`, their most
recent membership of any kind. They work for any co-buyer, not only the lead.

## `GET /rto/agreements/{id}` (changed)
Readable by admins, the landlord and **any co-buyer**, including ones who left. Anyone else gets
404, as before.

## `POST /rto/agreements/{id}/end` (changed behavior only)
The request is unchanged. The settlement entry credits each co-buyer's receipts by their return
(research R5), and `EndingOut.returns` lists them.

## CLI (`uv run python -m app.cli …`)
- `add-co-buyer --agreement <uuid> --phone <phone>` prints `added co-buyer; agreement <id> now
  has N co-buyers`.
  - Exit 1 with the API's message on a refusal.
  - It never prints a phone number.
- `remove-co-buyer --agreement <uuid> --user <uuid> --reason "<text>"` prints `removed co-buyer;
  agreement <id> now has N co-buyers`.
