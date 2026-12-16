# Research: Chama Multi-Signature Escrow

There were no open technical unknowns: the stack is unchanged and the one product question was
settled in the spec (Clarifications, option A). The decisions below fix how the spec maps onto
the existing ledger, payments intake and RTO patterns.

## R1 — Ledger accounts for pools and payouts

- **Decision**:
  - Each Chama gets one liability account `2500-<chama id hex[:12]>`, "Chama escrow – <name>",
    with no owner, created in the same transaction as the Chama.
  - Each payee gets one liability account `2400-<payee id hex[:12]>`, "Payable to payee –
    <name>", created when the payee is first verified.
  - A deposit posts Dr `1100` clearing / Cr pool. It is the 003 receipt, with the pool as the
    credited account.
  - A disbursement posts one entry, Dr pool / Cr payee payable, with `source_type =
    chama_disbursement` and `source_ref = disb:<request id>`.
- **Rationale**:
  - The pool is money the platform holds for the members, so it is a liability, like tenant
    receipts and RTO escrow.
  - Crediting a payee payable records the obligation the quorum approved, without pretending the
    money has left. A real transfer adapter (011+) will later post Dr payable / Cr clearing.
  - The unique `(source_type, source_ref)` makes execution idempotent at the ledger level as
    well.
- **Alternatives considered**:
  - Credit `1100` clearing directly on payout. That claims money left before any transfer exists.
  - One sub-account per member inside the pool. A payout would then need a pro-rata split across
    members, which is 008's allocation question, and the multi-line entries would add little.

## R2 — Control numbers per member per Chama

- **Decision**:
  - Reuse `control_numbers` and add a nullable `chama_id` FK. For a Chama number,
    `tenant_user_id` is the member and `receipts_account_id` is the Chama's pool account.
  - Replace `uq_control_numbers_active_tenant` with two partial unique indexes:
    - `(tenant_user_id) WHERE is_active AND chama_id IS NULL`
    - `(tenant_user_id, chama_id) WHERE is_active AND chama_id IS NOT NULL`
  - Add `issue_chama_control_number(member, chama)` next to `issue_control_number`, which stays
    tenant-only and unchanged.
- **Rationale**:
  - One number space keeps the Luhn format, the collision retries, the 0003 guard trigger (only
    `is_active` may change) and `_match` exactly as they are.
  - A reference can never be ambiguous between a tenant and a Chama.
- **Alternatives considered**:
  - A separate `chama_control_numbers` table. That would duplicate generation and uniqueness
    across two tables, and the webhook would have to search both.

## R3 — Intake routing and suspense allocation

- **Decision**:
  - `ingest` is unchanged up to the event insert. After that, if `control.chama_id` is set it
    calls `chama_service.record_deposit(db, event, control)`, which inserts a `chama_deposits`
    row in the same transaction. Otherwise it calls `rto_service.split_for_event` as today.
  - `allocate_suspense_to_chama(event_id, chama_id, member, note)`:
    - checks that the member is a live member of the Chama;
    - posts Dr `2900` / Cr pool with `source_ref = alloc:<event id>`, the same idempotency key as
      a tenant allocation, so an event can be allocated only once either way;
    - writes a `suspense_allocations` row with `chama_id` set (`tenant_user_id` holds the member)
      and a deposit row.
- **Rationale**: the 003 idempotency layers (event unique on provider txn, ledger unique on
  source, allocation unique on event) stay valid without change.
- **Alternatives considered**: a Chama-specific webhook. It would duplicate signature checks
  and replay handling.

## R4 — Contributions and pool figures computed, not stored

- **Decision**:
  - A member's contribution is `Σ chama_deposits.amount` for (chama, member). Each deposit row
    references the journal entry that credited the pool.
  - Pool balance comes from the pool account's ledger balance (`ledger.balances_for`).
  - Reserved = Σ amounts of pending, not-yet-expired requests. Available = pool − reserved.
  - Tests assert that pool balance = Σ deposits − Σ executed request amounts (SC-004).
- **Rationale**:
  - Constitution I says derived figures must be computable from the ledger.
  - The deposit row is the attribution link, like `rto_splits.payer_user_id` in 006.
- **Alternatives considered**: a stored running balance. It would be a second source of truth
  and would need rebuild tooling.

## R5 — Quorum bounds

- **Decision**:
  - `domain.validate_quorum(quorum, admin_count)` requires `2 ≤ quorum ≤ admin_count − 1`, so
    at least 3 admins.
  - The DB has CHECK `quorum >= 2`. The cross-row admin count is checked in the service under
    the Chama lock, at create, add or remove admin, and set quorum.
- **Rationale**:
  - The requester cannot approve (Clarifications), so the other admins must be able to reach the
    quorum.
  - A CHECK cannot count rows, and the row lock serializes membership changes.

## R6 — Concurrency

- **Decision**:
  - Every mutating Chama operation first runs `SELECT … FROM chamas WHERE id = :id FOR UPDATE`.
    This covers create, cancel, decide and expire for requests, admin, member and quorum changes,
    and the revocation cascade.
  - Execution happens inside the deciding approval's transaction, after the decision insert.
  - The `disb:` source and a unique `journal_entry_id` on requests are a second safeguard.
  - Deposits do not take the lock, because a deposit can only raise the available amount.
- **Rationale**:
  - This is the same pattern as the RTO agreement lock (`services/rto.py`,
    `with_for_update(of=RtoAgreement)`).
  - Two approvals that would both complete the quorum, or two requests that together overdraw
    the pool, are serialized, so only one wins (SC-003, edge cases).
- **Alternatives considered**: `SERIALIZABLE` isolation with retries, or advisory locks. Both
  are more moving parts for the same effect.

## R7 — One-time codes and the SMS adapter

- **Decision**:
  - `app/adapters/sms/base.py` defines `SmsSender.send(to_phone, to_name, message)`.
    `MockSmsSender` appends to an in-memory outbox (newest first, capped at 200). The outbox is
    per process and dev only, so the CLI cannot read it. It is exposed only when
    `settings.simulator_enabled`, at `GET /chama/dev/sms-outbox`: each signed-in user sees the
    messages sent to them, and platform admins see all of them.
  - `POST /chama/{id}/requests/{rid}/otp` issues a code for the calling admin. It is refused for
    the requester and for non-admins. Issuing again replaces the admin's unused code for that
    request.
  - Codes are `secrets.randbelow(10**6)`, zero-padded. Only
    `HMAC-SHA256(otp_secret, request_id|admin_id|code)` is stored.
  - Each code is valid for 5 minutes and is marked used on success. After 5 wrong attempts it is
    locked, and a new code is needed.
  - `otp_secret` has a dev default and is refused in production, like `mock_provider_secret`.
- **Rationale**:
  - Constitution VI puts integrations behind adapters, and VII keeps secrets and identity data
    out of storage and logs.
  - Binding the request and admin into the HMAC means a code cannot be replayed on another
    request or by another admin.
- **Alternatives considered**:
  - TOTP authenticator apps. They are out of scope, and the source of truth says OTP/app prompt.
  - Storing codes in plaintext for dev. It would leak into DB dumps.

## R8 — Expiry without writes on GET

- **Decision**:
  - `domain.effective_status(request, now)` returns `expired` for a pending request with
    `now ≥ expires_at` (created_at + 7 days). Views and the available balance use the effective
    status.
  - The stored status is moved to `expired`, with an audit record, by the next write on that
    Chama (under the lock), and by the operator command `chama expire-requests`.
  - Deciding on an overdue request is refused as expired.
  - Service functions (`create_request`, `issue_otp`, `decide`, `cancel_request`,
    `expire_requests` and the views) take an optional `now: datetime | None = None`, like
    `received_at` in `payments.ingest`. Tests pass a later `now` instead of back-dating rows,
    which the guard triggers forbid. API-level tests insert rows with past times directly
    (INSERT is allowed).
- **Rationale**: this follows the project rule that a GET never writes (005/006) and needs no
  scheduler.

## R9 — Request lifecycle and decisions

- **Decision**:
  - Statuses: `pending → executed | rejected | expired | cancelled`. Every terminal state is
    final, enforced by a trigger.
  - `chama_decisions(request_id, admin_user_id, decision, reason)` is append-only, with
    UNIQUE (request_id, admin_user_id).
  - Only admins that are live at decision time count. Eligible = live admins − requester.
    Approvals = approve decisions by live eligible admins.
  - `domain.request_outcome(quorum, eligible, approvals, rejections)` returns `execute` if
    approvals ≥ quorum, `reject` if eligible − rejections < quorum, and `pending` otherwise.
  - Removing an admin re-evaluates each pending request. A request that can no longer pass, or
    whose requester was removed, is cancelled with reason `admin_removed`.
  - Revoking a payee cancels its pending requests with reason `payee_revoked`. Execution also
    re-checks that the payee is verified and the pool is sufficient.
- **Rationale**: these are the spec's rules (FR-014–FR-018), kept as a pure function so they can
  be unit-tested exhaustively.

## R10 — Admins, members and roles

- **Decision**:
  - `chama_admins` and `chama_members` each have `added_*`, a one-time `removed_at`/`removed_*`,
    and a partial unique index on (chama_id, user_id) WHERE removed_at IS NULL. A guard trigger
    allows only that one-time removal update.
  - Admins must hold the `chama_admin` role. Members must hold `chama_member` or `chama_admin`.
    An admin who also contributes is added as a member too.
  - Removing a member deactivates their Chama control number. Their deposits stay attributed to
    them.
  - Re-adding a removed member creates a new membership row and issues a new control number.
- **Rationale**: this mirrors `rto_co_buyers` (0006), so history is never lost.
