# API Contract: Chama Multi-Signature Escrow (`/chama`, `/payees`)

The conventions of earlier phases apply:
- Bearer auth: 401 / 403.
- Money is `{"amount": int, "currency": "TZS"}`.
- Times are ISO-8601 UTC.
- No phone numbers, payout destinations (except to platform admins) or one-time codes in any
  response, apart from the dev SMS outbox.

Validation errors are 422. A Chama the caller cannot see is 404, not 403, so its existence is
not revealed.

## Shared shapes
```jsonc
// PartyOut (as in 004)
{ "user_id": "uuid", "name": "Mwajuma Said" }

// PayeeOut
{ "id": "uuid", "name": "Mzee Salum Land Sales", "kind": "land_seller|surveyor",
  "destination_kind": "mobile_money|bank_account", "destination_masked": "•••• 123",
  "status": "unverified|verified|revoked",
  "destination": "+255713000123" }   // platform_admin responses only; omitted otherwise

// RequestOut
{ "id": "uuid", "payee": { "id": "uuid", "name": "…", "kind": "…", "status": "verified" },
  "amount": Money, "purpose": "Deposit on 20 acres, Kibaha",
  "requested_by": PartyOut, "created_at": "…", "expires_at": "…",
  "status": "pending|executed|rejected|expired|cancelled",   // effective status (R8)
  "close_reason": "quorum_reached|…|null", "closed_at": "…|null",
  "approvals": 1, "quorum": 2, "eligible_admins": 2,
  "decisions": [{ "admin": PartyOut, "decision": "approve|reject", "reason": "…|null", "decided_at": "…" }],
  "entry_no": 123 | null,                                     // executed only
  "my_role": "requester|can_decide|decided|none" }            // for the caller

// ChamaSummary
{ "id": "uuid", "name": "Kibaha Land Group", "quorum": 2, "admin_count": 3, "member_count": 12,
  "pool_balance": Money, "available": Money, "is_admin": true, "is_member": true }

// ChamaDetail
{ ...ChamaSummary,
  "reserved": Money, "total_disbursed": Money,
  "admins": PartyOut[],
  "my_membership": {                                 // null if the caller is not a member
      "control_number": "912345678903", "contribution": Money,
      "deposits": [{ "id": "uuid", "amount": Money, "via": "receipt|allocation",
                     "provider_txn_id": "…", "received_at": "…", "entry_no": 45 }] },
  "members": [{ "user_id": "uuid", "name": "…", "contribution": Money,
                "joined_at": "…", "removed_at": "…|null" }] | null,   // admins & platform_admin only
  "requests": RequestOut[] }                         // newest first
```

## Chama setup (platform_admin)

### `POST /chama`
```json
{ "name": "Kibaha Land Group", "admin_phones": ["0754…", "0755…", "0756…"], "quorum": 2 }
```
- **201**: `ChamaDetail`. The pool account is created.
- **404**: `"No user with that phone"`
- **409**: `"A Chama with that name already exists"`
- **422**:
  - `"Quorum must be at least 2 and at most the number of admins minus 1"`
  - `"Chama admin must have the chama_admin role"`
  - a duplicate phone in the list

### `POST /chama/{id}/admins` and `POST /chama/{id}/admins/{user_id}/remove`
- Bodies: `{ "phone": "…" }` to add; `{}` to remove.
- **200**: `ChamaDetail`.
- **409**: `"Already an admin"`, or on removal `"Removing this admin would make the quorum
  unreachable"`.
- **422**: the role is missing.
- Removal cancels pending requests that can no longer pass (R9).

### `POST /chama/{id}/quorum`
```json
{ "quorum": 3 }
```
- **200**: `ChamaDetail`. Pending requests are re-evaluated.
- **422**: out of bounds (R5).

## Membership (admins of that Chama)

### `POST /chama/{id}/members`
```json
{ "phone": "0713…" }
```
- **201**: `ChamaDetail`. The member's control number is issued.
- **409**: `"Already a member"`
- **422**: `"Member must have the chama_member or chama_admin role"`

### `POST /chama/{id}/members/{user_id}/remove`
- **200**: `ChamaDetail`. The control number is deactivated, and the deposits stay.
- **404**: the user is not a live member.

## Views

### `GET /chama` (any signed-in user)
Returns `ChamaSummary[]`: the Chamas where the caller is a live admin or member. For
platform_admin it returns all Chamas.

### `GET /chama/{id}`
Returns `ChamaDetail` to live admins, live members and platform admins. Anyone else gets 404.
- `members` is null for members who are not admins.
- `my_membership.deposits` lists only the caller's own deposits.

## Disbursements (admins of that Chama)

### `POST /chama/{id}/requests`
```json
{ "payee_id": "uuid", "amount": 8000000, "purpose": "Deposit on 20 acres, Kibaha" }
```
- **201**: `RequestOut` (`pending`).
- **404**: the payee does not exist.
- **409**:
  - `"Amount exceeds the available balance"` (with `available` in the body)
  - `"Payee is not verified"`
- **422**: the amount is not an integer greater than 0, or the purpose is not 3–500 characters.

### `POST /chama/{id}/requests/{rid}/otp`
- **202**: `{ "sent_to": "•••• 111", "expires_at": "…" }`. A new code is sent to the caller
  through the SMS adapter, and any previous unused code is superseded.
- **403**: `"You created this request; other admins must approve it"`
- **409**: the request is not pending (its effective status), or the caller has already decided.

### `POST /chama/{id}/requests/{rid}/approve`
```json
{ "code": "483920" }
```

### `POST /chama/{id}/requests/{rid}/reject`
```json
{ "code": "483920", "reason": "Invoice does not match survey" }
```

Both decision endpoints respond as follows:
- **200**: `RequestOut`. When the quorum is reached or becomes unreachable, the status is already
  `executed` or `rejected`.
- **400**:
  - `"Invalid or expired code"`, with `attempts_left`
  - `"Code locked; request a new one"`
- **403**: the caller is the requester, or not a live admin.
- **409**:
  - `"Request is not pending"`
  - `"You have already decided"`
  - `"Payee is no longer verified"` (the request is cancelled)
- **422**: the code is not 6 digits, or the reason is not 3–500 characters (reject only).

### `POST /chama/{id}/requests/{rid}/cancel` (the requester only)
- **200**: `RequestOut` (`cancelled`).
- **403**: the caller is not the requester.
- **409**: the request is not pending.

## Payees (platform_admin)

- `GET /payees?status=verified`: `PayeeOut[]`. Chama admins may call it with
  `status=verified`, and they get masked destinations only.
- `POST /payees`: body `{ "name", "kind", "destination_kind", "destination" }`.
  - **201**: `PayeeOut` (`unverified`).
  - **422**: an invalid destination for its kind.
- `POST /payees/{id}/verify`:
  - **200**: `PayeeOut`. The payable account is created on the first verification.
  - **409**: the payee is revoked.
- `POST /payees/{id}/revoke`: body `{ "reason" }`.
  - **200**: `PayeeOut`. Pending requests to this payee are cancelled.
  - **409**: the payee is not verified.

## Payments (changed)

- `POST /payments/events/{id}/allocate-chama` (platform_admin): body `{ "chama_id", "user_id",
  "note" }`.
  - **200**: the payment event, now allocated.
  - **404**: the Chama does not exist, or the user is not a live member of it.
  - **409**: the event is not in suspense, or is already allocated (the 003 messages).
- Webhook and simulator: unchanged request. A Chama control number is reported as `matched`, as
  for a tenant number. The 003 `IngestResult` gains an optional `chama_name` (the Chama's name for
  a Chama number, otherwise `null`), so the payments desk can label the deposit.
- Error bodies: a wrong one-time code returns `{ "detail", "attempts_left" }`; the web app shows
  the attempts left next to the message.

## Dev only

`GET /chama/dev/sms-outbox` (any signed-in user sees only the messages sent to them, and
platform_admin sees all; only when the simulator is enabled, otherwise 404):
```jsonc
[{ "to_masked": "•••• 111", "to_name": "Rehema", "message": "Kibaha Land Group: code 483920 approves TZS 8,000,000 to Mzee Salum Land Sales. Valid 5 min.", "sent_at": "…" }]
```

## CLI (`uv run python -m app.cli chama …`)

| Command | Output |
|---|---|
| `chama create --name "<n>" --admin <phone> --admin <phone> --admin <phone> --quorum 2` | `created chama <id> (2 of 3)` |
| `chama add-admin --chama <id> --phone <p>` / `chama remove-admin --chama <id> --user <uuid>` | `chama <id> now has N admins (quorum M)` |
| `chama add-member --chama <id> --phone <p>` | `added member; control number <number>` |
| `chama add-payee --name "<n>" --kind land_seller --destination-kind mobile_money --destination <p>` | `added payee <id> (unverified)` |
| `chama verify-payee --payee <id>` / `chama revoke-payee --payee <id> --reason "<r>"` | `payee <id> verified` / `revoked; N pending requests cancelled` |
| `chama list-requests --chama <id> [--status pending]` | one line per request: id, status, amount, approvals/quorum, payee name |
| `chama expire-requests` | `expired N requests` |

Deposits are simulated with the existing `simulate-payment --control-number <chama number>
--amount <n>`. Every refusal exits 1 with the API message. No command prints a phone number,
destination or code.
