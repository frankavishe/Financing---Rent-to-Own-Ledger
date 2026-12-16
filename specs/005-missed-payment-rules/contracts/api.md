# API Contract: Missed-Payment Rules (changes to `/rto`)

This contract adds to `specs/004-rto-split-vesting/contracts/api.md`, and the conventions there
still apply:
- Bearer auth: 401 / 403.
- Money is `{"amount": int, "currency": "TZS"}`.
- Percentages are strings with exactly 2 decimals.
- Dates are `YYYY-MM-DD` on the Dar es Salaam calendar.
- No phone numbers in any response about other parties.

## Shared shapes (new or extended)
```jsonc
// AgreementSummary gains:
{ "grace_days": 7, "late_fee_pct": "5.00", "default_after_months": 3,
  "status": "current|late|in_default|converted|forfeited",
  "late_months": 1, "days_late": 4,
  "fees_owed": Money,            // charged − paid + due-but-not-yet-charged (computed on read)
  "next_due_date": "2027-03-05|null", "next_grace_deadline": "2027-03-12|null",
  "ending": EndingOut | null }
// "rent_owed_now" (from 004) is the arrears figure.

// SplitOut gains:
{ "fee": Money }                 // rent + fee + equity + unapplied = source_amount

// LateFeeOut
{ "id": "uuid", "month_index": 3, "due_date": "2027-03-05", "grace_deadline": "2027-03-12",
  "unpaid_at_deadline": Money, "late_fee_pct": "5.00", "amount": Money,
  "trigger": "payment|apply|check|operator|ending", "created_at": "..." }

// EndingOut
{ "outcome": "converted|forfeited", "reason": "…", "ended_at": "...", "ended_by": PartyOut|null,
  "escrow_balance": Money, "rent_owed": Money, "fees_owed": Money,
  "to_landlord": Money, "to_tenant": Money, "shortfall": Money, "entry_no": 42|null }

// AgreementDetail gains:
{ "late_fees": LateFeeOut[] }    // oldest first
```

`ended_by` is `null` when an operator ended the agreement from the CLI. Landlord responses
contain `ending` without `reason`: the reason is `null` for landlords, because it is admin text.

## `POST /rto/agreements` (changed)
The body gains three optional fields:
```json
{ "grace_days": 7, "late_fee_pct": "5.00", "default_after_months": 3 }
```
- `grace_days`: int, 0–28.
- `late_fee_pct`: a string matching `^\d{1,2}(\.\d{1,2})?$`, value 0–25.
- `default_after_months`: int, 1–12.

Out-of-range values get 422 with a readable `detail`, for example `"Late fee must be between
0.00% and 25.00%"`.

## `GET /rto/agreements?status=in_default&limit=50&offset=0` (changed)
- `status` is optional and must be one of the five statuses. Any other value gets 422.
- `total` counts the filtered rows.

## `POST /rto/agreements/{id}/end` (platform_admin) – new
```json
{ "outcome": "forfeited", "reason": "Three months unpaid; tenant moved out" }
```
`reason` is 3–500 characters after trimming.

Responses:
- 200 `AgreementDetail`, with `status` set to the outcome, `is_active: false` and `ending`
  filled in.
- 404 `{"detail":"Agreement not found"}`.
- 409 `{"detail":"Agreement has already ended"}`.
- 409 `{"detail":"Agreement is not in default"}`.
- 422 for a validation error.

## `POST /rto/late-check` (platform_admin) – new
There is no body. It charges every due fee across all active agreements.

Response 200:
```json
{ "agreements_checked": 12, "fees_charged": 3, "fee_total": Money }
```
Running it again the same day returns `fees_charged: 0`.

## Unchanged routes, new fields
The new fields above appear in all existing responses:
- `GET /rto/agreements/me`
- `GET /rto/agreements/{id}`
- `GET /rto/landlord/agreements`
- `POST /rto/agreements/{id}/apply-credit`

`/rto/agreements/me` returns only an **active** agreement, as in 004. After an agreement ends,
the tenant gets the 404 "No rent-to-own agreement". The tenant page then fetches
`GET /rto/agreements/me/last`, which returns 200 `AgreementDetail` for the tenant's most recent
agreement (active or ended) or 404. The page uses it to show the outcome and the credit
returned.

## Operator CLI
- `create-agreement … [--grace-days 7] [--late-fee-pct 5.00] [--default-after 3]`
- `assess-late` (named flat like the existing commands) prints `checked <n> agreements, charged <m> fees, total TZS <x>` and exits 0.
  It is safe to run daily (Task Scheduler or cron).
- `simulate-payment … [--received-at 2027-03-07T10:00:00+03:00]` is development-only, like the
  simulator itself. It back-dates the event's `received_at`, which is the split's `as_of`, so
  that lateness scenarios can be demonstrated. A time in the future, or one without a timezone,
  exits 1. The webhook path cannot set `received_at`.
