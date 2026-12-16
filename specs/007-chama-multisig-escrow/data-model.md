# Data Model: Chama Multi-Signature Escrow

Migration `0007_chama` revises `0006_co_buyers`. Money is `BIGINT` whole shillings. Times are
`timestamptz` (UTC). Actor columns (`*_by_type` varchar(16) of `user|operator|system`,
`*_by_id` uuid NULL) follow the 004 convention. Every new table has a TRUNCATE guard
(`_truncate_guard`, as in 0006).

## chamas (new)

| Column | Type | Rules |
|---|---|---|
| id | uuid PK | `gen_random_uuid()` |
| name | varchar(120) NOT NULL | 3–120 characters, trimmed; UNIQUE (case-insensitive, `lower(name)`) |
| quorum | smallint NOT NULL | CHECK `quorum >= 2`. Upper bound (admins − 1) enforced in the service (R5) |
| pool_account_id | uuid FK → ledger_accounts NOT NULL UNIQUE | liability `2500-<hex>` |
| created_at | timestamptz NOT NULL | `clock_timestamp()` |
| created_by_type / created_by_id | | actor |

Guard trigger: no DELETE. UPDATE may change only `quorum`. The row is also the lock target (R6).

## chama_admins (new) and chama_members (new)

Both tables have the same shape:

| Column | Type | Rules |
|---|---|---|
| id | uuid PK | |
| chama_id | uuid FK → chamas NOT NULL | ON DELETE RESTRICT |
| user_id | uuid FK → users NOT NULL | |
| added_at | timestamptz NOT NULL | `clock_timestamp()` |
| added_by_type / added_by_id | | actor |
| removed_at | timestamptz NULL | set once |
| removed_by_type / removed_by_id | | set together with `removed_at` |

- Partial unique index on `(chama_id, user_id) WHERE removed_at IS NULL`: one live row per
  person per Chama.
- CHECK `(removed_at IS NULL) = (removed_by_type IS NULL)`.
- Guard trigger: no DELETE. The only UPDATE allowed is the one-time removal (all other columns
  unchanged, `OLD.removed_at IS NULL`).
- Role rules are enforced by the service: admins need `chama_admin`, and members need
  `chama_member` or `chama_admin`.

## payees (new)

| Column | Type | Rules |
|---|---|---|
| id | uuid PK | |
| name | varchar(120) NOT NULL | 3–120 characters |
| kind | varchar(16) NOT NULL | CHECK IN (`land_seller`, `surveyor`) |
| destination_kind | varchar(16) NOT NULL | CHECK IN (`mobile_money`, `bank_account`) |
| destination | varchar(64) NOT NULL | mobile money: normalised +255 number; bank: 6–34 alphanumerics. Never logged or audited |
| destination_masked | varchar(32) NOT NULL | e.g. `•••• 123`, computed by `domain.mask_destination` at insert |
| verified_at | timestamptz NULL | |
| verified_by_type / verified_by_id | | |
| revoked_at | timestamptz NULL | |
| revoked_by_type / revoked_by_id, revoke_reason varchar(500) | | |
| payable_account_id | uuid FK → ledger_accounts NULL UNIQUE | liability `2400-<hex>`, set on first verification |
| created_at, created_by_type / created_by_id | | |

- Status is derived: `unverified` (no `verified_at`), `verified` (verified, not revoked) or
  `revoked`. Revocation is final in this phase. A payee that needs re-verifying is added again.
- Guard trigger: no DELETE. `name`, `kind` and the destination columns never change.
  `verified_*` and `payable_account_id` are set once. `revoked_*` are set once, after
  verification.

## chama_deposits (new, append-only)

| Column | Type | Rules |
|---|---|---|
| id | uuid PK | |
| chama_id | uuid FK → chamas NOT NULL | |
| member_user_id | uuid FK → users NOT NULL | |
| payment_event_id | uuid FK → payment_events NOT NULL UNIQUE | one deposit per event |
| journal_entry_id | uuid FK → journal_entries NOT NULL UNIQUE | the receipt or the allocation entry |
| amount | bigint NOT NULL | CHECK > 0. Equals the entry's credit to the pool |
| via | varchar(16) NOT NULL | CHECK IN (`receipt`, `allocation`) |
| created_at | timestamptz NOT NULL | |

- Index on `(chama_id, member_user_id)` for the contribution totals.
- UPDATE, DELETE and TRUNCATE are blocked, as for `payment_events`.

## chama_disbursement_requests (new)

| Column | Type | Rules |
|---|---|---|
| id | uuid PK | |
| chama_id | uuid FK → chamas NOT NULL | |
| payee_id | uuid FK → payees NOT NULL | |
| amount | bigint NOT NULL | CHECK > 0 |
| purpose | varchar(500) NOT NULL | 3–500 characters |
| requested_by_id | uuid FK → users NOT NULL | a live admin at creation |
| created_at | timestamptz NOT NULL | |
| expires_at | timestamptz NOT NULL | `created_at + interval '7 days'` (CHECK) |
| status | varchar(16) NOT NULL | CHECK IN (`pending`, `executed`, `rejected`, `expired`, `cancelled`) |
| closed_at | timestamptz NULL | set with any terminal status |
| close_reason | varchar(32) NULL | `quorum_reached`, `quorum_unreachable`, `expired`, `requester_cancelled`, `admin_removed`, `payee_revoked` |
| journal_entry_id | uuid FK → journal_entries NULL UNIQUE | only when `executed` |

- CHECK `(status = 'pending') = (closed_at IS NULL)`.
- CHECK `(status = 'executed') = (journal_entry_id IS NOT NULL)`.
- Index on `(chama_id, status)`.
- Guard trigger: no DELETE. Only `pending` rows may change, and only `status`, `closed_at`,
  `close_reason` and `journal_entry_id`.

State transitions (R9):

```text
pending ──(approvals ≥ quorum, payee verified, pool sufficient)──▶ executed
pending ──(eligible − rejections < quorum)─────────────────────▶ rejected
pending ──(now ≥ expires_at, persisted on next write / CLI)─────▶ expired
pending ──(requester cancels | admin removed | payee revoked)──▶ cancelled
```

## chama_decisions (new, append-only)

| Column | Type | Rules |
|---|---|---|
| id | uuid PK | |
| request_id | uuid FK → chama_disbursement_requests NOT NULL | |
| admin_user_id | uuid FK → users NOT NULL | never the requester (service + CHECK via trigger) |
| decision | varchar(8) NOT NULL | CHECK IN (`approve`, `reject`) |
| reason | varchar(500) NULL | required (3–500 characters) when `reject` |
| decided_at | timestamptz NOT NULL | |

- UNIQUE `(request_id, admin_user_id)`.
- UPDATE, DELETE and TRUNCATE are blocked.
- An insert trigger refuses a row whose `admin_user_id` equals the request's `requested_by_id`.

## chama_otps (new)

| Column | Type | Rules |
|---|---|---|
| id | uuid PK | |
| request_id | uuid FK NOT NULL | |
| admin_user_id | uuid FK NOT NULL | |
| code_hmac | char(64) NOT NULL | hex HMAC-SHA256 of `request_id\|admin_id\|code` (R7) |
| issued_at | timestamptz NOT NULL | |
| expires_at | timestamptz NOT NULL | issued_at + 5 minutes |
| attempts | smallint NOT NULL DEFAULT 0 | CHECK 0–5. Locked at 5 |
| used_at | timestamptz NULL | |
| superseded_at | timestamptz NULL | set when the admin asks for a new code |

- Partial unique index `(request_id, admin_user_id) WHERE used_at IS NULL AND superseded_at IS
  NULL`: one live code per admin per request.
- Guard trigger: no DELETE. Only `attempts` (increasing), `used_at` and `superseded_at` (set
  once) may change.

## Altered tables

- `control_numbers`:
  - adds `chama_id uuid NULL FK → chamas`;
  - drops `uq_control_numbers_active_tenant` and recreates it with `AND chama_id IS NULL`;
  - adds `uq_control_numbers_active_chama_member` on `(tenant_user_id, chama_id) WHERE is_active
    AND chama_id IS NOT NULL`.

  The 0003 guard trigger is unchanged: only `is_active` may change. The column is set on insert
  only.
- `suspense_allocations` adds `chama_id uuid NULL FK → chamas`. `tenant_user_id` holds the
  member for Chama allocations.
- `ledger.SourceType` gains `chama_disbursement` (application enum; the column is varchar).

Downgrade drops the new tables, the columns and the new index, and restores the 0003 index. It
refuses if any Chama control number exists, the same posture as earlier phases.

## Derived figures (never stored)

| Figure | Definition |
|---|---|
| pool balance | ledger balance of `pool_account_id` |
| member contribution | Σ `chama_deposits.amount` WHERE chama, member |
| reserved | Σ amount of requests with effective status `pending` |
| available | pool balance − reserved (never negative by construction) |
| total disbursed | Σ amount of `executed` requests |
| approvals | count of `approve` decisions by live admins ≠ requester |

Invariant (tests): pool balance = Σ deposits − total disbursed.

At execution, `_execute` re-checks that the pool covers the amount. This also guards against a
manual ledger adjustment that lowered a pool's balance.

## Audit actions

Actions: `chama.created`, `chama.quorum_changed`, `chama.admin_added`, `chama.admin_removed`,
`chama.member_added`, `chama.member_removed`, `chama.deposit_recorded`, `chama.deposit_allocated`,
`chama.request_created`, `chama.otp_issued`, `chama.otp_failed`, `chama.otp_locked`,
`chama.request_approved`, `chama.request_rejected`, `chama.request_executed`,
`chama.request_cancelled`, `chama.request_expired`, `payees.added`, `payees.verified`,
`payees.revoked`.

Details carry ids, amounts, entry numbers, counts and reasons. They never carry phone numbers,
destinations or codes. `chama.quorum_changed` records `{from, to}`, and admin and member changes
record the resulting counts (constitution III: before/after).
