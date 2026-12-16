# Alternative Financing & Rent-to-Own Ledger

An auditable, double-entry ledger for the Tanzanian market. It turns fragmented mobile-money
payments into bank-grade financial proof for rent-to-own housing, co-buying, chama land pooling
and alternative credit scoring.

- Product vision: [`project source of truth.md`](project%20source%20of%20truth.md)
- Engineering rules: [`.specify/memory/constitution.md`](.specify/memory/constitution.md)
- Feature specs (Spec Kit): [`specs/`](specs/)

| Layer | Tech | Folder |
|-------|------|--------|
| Frontend | Next.js 16 (App Router, TypeScript, Tailwind) | `frontend/` |
| Backend | FastAPI, SQLAlchemy 2, Alembic (managed with `uv`) | `backend/` |
| Database | PostgreSQL 16 (Docker Compose) | `docker-compose.yml` |

## Prerequisites

Docker Desktop, [uv](https://docs.astral.sh/uv/), and Node.js 24.15+.

## Quickstart (PowerShell, from the repo root)

```powershell
# 1. Config + database
Copy-Item .env.example .env          # then set JWT_SECRET to a long random string
docker compose up -d db

# 2. Backend  ->  http://localhost:8000/docs
cd backend
uv sync
uv run alembic upgrade head
uv run pytest
uv run fastapi dev app/main.py

# 3. Frontend (second terminal)  ->  http://localhost:3000
cd frontend
Copy-Item .env.example .env.local
npm install
npm run dev
```

To get an admin account, register in the web app, then run this from `backend/`:

```powershell
uv run python -m app.cli grant-role --phone 0712345678 --role platform_admin
```

Validation guides: Phase 001
[`specs/001-foundation-auth/quickstart.md`](specs/001-foundation-auth/quickstart.md), Phase 002
[`specs/002-double-entry-ledger/quickstart.md`](specs/002-double-entry-ledger/quickstart.md), Phase 003
[`specs/003-payments-intake/quickstart.md`](specs/003-payments-intake/quickstart.md), Phase 004
[`specs/004-rto-split-vesting/quickstart.md`](specs/004-rto-split-vesting/quickstart.md), Phase 005
[`specs/005-missed-payment-rules/quickstart.md`](specs/005-missed-payment-rules/quickstart.md), Phase 006
[`specs/006-co-buying-cap-table/quickstart.md`](specs/006-co-buying-cap-table/quickstart.md), Phase 007
[`specs/007-chama-multisig-escrow/quickstart.md`](specs/007-chama-multisig-escrow/quickstart.md).

## Ledger (Phase 002)

Every money movement is a journal entry whose debits equal its credits. PostgreSQL itself
rejects unbalanced entries, and journal entries and postings can never be updated or deleted.
Mistakes are corrected with reversing entries. Amounts are whole shillings (TZS).

- **Web:** `/ledger` lists your own accounts and statements. Platform admins use
  `/admin/ledger` to see the trial balance, create accounts, post adjusting entries and reverse
  entries.
- **API:** `/ledger/*` (see `/docs` and
  [`contracts/api.md`](specs/002-double-entry-ledger/contracts/api.md)).
- **Operator CLI** (from `backend/`):

```powershell
uv run python -m app.cli create-account --code 2100-T1 --name "Tenant escrow" --type liability --owner-phone 0712345678
uv run python -m app.cli post-entry --description "Opening deposit" --reference ADJ-0001 --line 1100:D:150000 --line 2100-T1:C:150000
uv run python -m app.cli reverse-entry --entry-no 1 --reason "Posted to wrong tenant"
```

## Payments intake (Phase 003)

Each tenant gets one persistent 12-digit **control number** (with a check digit), which they
enter as the reference when paying by mobile money. The provider notifies the platform with a
signed webhook, and each genuine notification becomes exactly one ledger entry, however many
times it is delivered:

- **Known number:** debit `1100` Mobile money clearing, credit the tenant's receipts account
  (`2100-…`).
- **Unknown, mistyped or inactive number:** debit `1100`, credit `2900` Unallocated receipts.
  An admin later allocates it to the right tenant, once.
- **Bad signature:** refused with nothing stored. **Bad amount or currency:** recorded as
  rejected, with nothing posted.

The provider is mocked for now (HMAC-SHA256 header `X-Mock-Signature`) behind an adapter in
`backend/app/adapters/payments/`. Payer phone numbers are masked before storage and never
logged.

- **Settings** (`.env`): `MOCK_PROVIDER_SECRET`, `APP_ENV`, `PAYMENT_SIMULATOR_ENABLED`. The
  simulator is always off when `APP_ENV=production`, and production refuses the dev secret.
- **Web:** tenants see their control number, how to pay, and their receipts at `/payments`.
  Platform admins use `/admin/payments` to issue numbers, filter incoming payments, allocate
  suspense, and (in development) simulate payments.
- **API:** `/payments/*` (see
  [`contracts/api.md`](specs/003-payments-intake/contracts/api.md)).
- **Operator CLI** (from `backend/`):

```powershell
uv run python -m app.cli issue-control-number --phone 0712345678
uv run python -m app.cli simulate-payment --control-number <number> --amount 250000 [--txn-id SIM-1]
```

## Rent-to-own split and equity vesting (Phase 004)

An admin sets up an agreement between a tenant and a landlord for one property: purchase price,
monthly rent and start date. The terms can never be edited, and a tenant has at most one active
agreement. Creating it opens two liability accounts:

- `2200-<agreement>` **Equity escrow**, owned by the tenant: the equity they have paid.
- `2300-<landlord>` **Rent payable**, owned by the landlord: one account per landlord.

Every payment credited to such a tenant, whether matched or allocated from suspense, is split in
the same database transaction as the receipt:

1. Rent owed is paid first. Rent for a month falls due on the start day of that month (clamped
   to the month's last day; Dar es Salaam dates).
2. The rest goes to equity, up to the purchase price.
3. Anything beyond that stays in the tenant's receipts (`2100-…`) as **unapplied credit**, which
   an admin can apply later.

The split entry debits receipts and credits rent payable and escrow (`source_type rto_split`,
reference `split:<event>` or `apply:<agreement>:<n>`). Replays never split twice, and concurrent
payments for one agreement are serialized. Ownership % is escrow ÷ price, rounded down to 0.01.

- **Web:** tenants see their ownership, figures and split history at `/home`. Landlords see
  their agreements (names only, no phone numbers) at `/landlord`. Platform admins create and
  open agreements and apply unapplied credit at `/admin/agreements`.
- **API:** `/rto/*` (see [`contracts/api.md`](specs/004-rto-split-vesting/contracts/api.md)).
  Payment events now carry `split_entry_no`.
- **Operator CLI** (from `backend/`):

```powershell
uv run python -m app.cli create-agreement --tenant-phone 0712345123 --landlord-phone 0754222333 --property "Kibaha unit 3" --price 30000000 --rent 150000 --start 2027-01-01
```

## Missed-payment rules (Phase 005)

Each agreement carries three more terms, fixed at creation: a **grace period** (default 7 days,
0–28), a **late fee** (default 5.00%, 0.00–25.00%) and a **default threshold** (default 3 late
months, 1–12). Agreements created before this phase got the defaults and are never charged for
months before the upgrade.

- A month is **late** when its rent is still not fully covered at the end of its grace deadline
  (due date + grace days, Dar es Salaam calendar). Months are covered oldest first.
- **Status** is computed, never stored: `current` → `late` (1+ late months) → `in_default`
  (late months ≥ the threshold), and `converted` / `forfeited` once ended.
- **Late fee:** once per late month, the rate × the rent still unpaid at the grace deadline,
  rounded down. A fee is an obligation row (`rto_late_fees`, append-only), not a ledger posting.
  It is owed to the landlord.
- **Split order:** late fees owed → rent owed → equity → unapplied credit, still one entry per
  payment. Fee and rent both credit the landlord's rent payable; each split records its fee.
- **Ending:** only an agreement in default can be ended, by an admin, as *convert to a standard
  lease* or *forfeit*, with a reason. One settlement entry (`source_type rto_settlement`,
  reference `end:<agreement>`) debits the escrow, pays arrears + fees to the landlord, and returns
  the rest to the tenant's receipts as unapplied credit. Any shortfall is recorded, not
  collected. Later payments are no longer split, and the tenant can get a new agreement.

Fees are charged lazily before every split, by **Check lateness now** at `/admin/agreements`
(`POST /rto/late-check`), and by a daily operator command. The amount never depends on when the
check runs. Run it daily from Task Scheduler:

```powershell
cd backend; uv run python -m app.cli assess-late
# prints: checked <n> agreements, charged <m> fees, total TZS <x>  (safe to run repeatedly)
```

To schedule it, create a daily Task Scheduler task that runs `uv run python -m app.cli
assess-late` with `backend\` as its working directory.

- **Web:** status badges and late fees on `/home`, `/landlord` and `/admin/agreements` (filter
  by status). The agreement page has the fee history and, for agreements in default, the
  end-agreement form.
- **API:** `GET /rto/agreements?status=…`, `POST /rto/late-check`,
  `POST /rto/agreements/{id}/end`, `GET /rto/agreements/me/last` (see
  [`contracts/api.md`](specs/005-missed-payment-rules/contracts/api.md)).
- **CLI:** `create-agreement … --grace-days 7 --late-fee-pct 5.00 --default-after 3`, and, for
  demos only, `simulate-payment … --received-at 2026-03-01T10:00:00+03:00` to back-date a
  payment.

## Co-buying cap table (Phase 006)

One agreement can have up to **10 co-buyers** (family or partners). The agreement's tenant is
the **lead**; an admin adds others by phone. A person can be a live co-buyer on only one active
agreement at a time (a database guarantee).

- **Payments:** every co-buyer pays with their own control number. Each payment is split under
  the shared agreement (fees → rent → equity) and the split records its **payer**. Rent and fees
  are shared: whichever payment comes first covers them. Only equity counts toward the cap table.
- **Cap table:** computed from the ledger on every read, never stored. A co-buyer's contribution
  is the escrow credited by their own non-reversed splits. Each row shows the amount, the share
  of the equity and the share of the property, both rounded down to 0.01% (so shares may add up
  to a little under 100%). Escrow posted by a manual adjusting entry shows as *unattributed*.
- **Removing:** an admin can remove a co-buyer who is not the lead and has contributed no
  equity, with a 3–500 character reason. Memberships are never deleted; a removed person can be
  added again later.
- **Ending:** converting or forfeiting returns the escrow left after arrears and fees to the
  co-buyers in proportion to their contributions (largest remainder, so the amounts are exact),
  in the same single settlement entry. Each co-buyer's share lands in their own receipts as
  unapplied credit. Every membership ends, so each co-buyer can join a new agreement.
- **Who sees what:** co-buyers see the co-buyer names, the cap table, their own splits and their
  own return. Landlords see the names and the cap table, never the splits. Admins see everything,
  including the payer on every split and each co-buyer's unapplied credit. No phone number appears
  in any response, audit record, log or CLI output.

```powershell
cd backend
uv run python -m app.cli add-co-buyer --agreement <agreement-uuid> --phone 0713000444
# prints: added co-buyer; agreement <id> now has 2 co-buyers
uv run python -m app.cli remove-co-buyer --agreement <agreement-uuid> --user <user-uuid> `
  --reason "Added by mistake"
```

- **Web:** a cap table on `/home` (when there are co-buyers) and per agreement on `/landlord`;
  the admin agreement page has the co-buyers panel, the cap table, apply-credit per co-buyer and
  a Payer column in the split history.
- **API:** `POST /rto/agreements/{id}/co-buyers`, `POST /rto/agreements/{id}/co-buyers/{user_id}/remove`,
  and an optional `{ "user_id": … }` body on `POST /rto/agreements/{id}/apply-credit` (see
  [`contracts/api.md`](specs/006-co-buying-cap-table/contracts/api.md)).

## Chama multi-signature escrow (Phase 007)

A **Chama** is a group land-pooling wallet. Members pay in; money goes out only to a **verified
payee** (land seller, surveyor, lawyer, ...) and only after a quorum of the Chama's admins approve
with a one-time SMS code.

- **Setup:** a platform admin creates the Chama with at least 3 admins and a quorum M, where
  2 ≤ M ≤ admins − 1, so no single admin can move money and one lost phone never freezes the pool.
  Members are added by phone; each gets their own **Chama control number**.
- **Deposits:** a payment to a Chama number lands in the Chama's pool account (`2500-…`) and
  counts as that member's contribution. A payment to a removed member's number goes to suspense;
  a platform admin can allocate a suspense payment to a Chama member from `/admin/payments`.
- **Disbursements:** an admin requests an amount to a verified payee. The amount is **reserved**
  at once (it cannot be promised twice) for up to 7 days. Every other admin can approve or
  reject, each with a fresh 6-digit code sent by SMS (valid 5 minutes, 5 tries). The requester
  cannot decide. When M approvals are in, one journal entry moves the money from the pool to the
  payee's payable account (`2400-…`). When too many reject to reach M, the request closes. The
  requester can withdraw a pending request; overdue requests expire; revoking a payee or removing
  an admin cancels what can no longer pass. Every path releases the reserve.
- **Payee registry:** platform admins add payees (unverified), verify them after checking
  documents, and revoke them. Only verified payees can receive money.
- **Who sees what:** members see the pool, the reserved and available amounts, all requests and
  their own contributions; admins also see each member's total; platform admins see everything.
  No phone number, payee destination or code appears in any response to Chama users, audit or
  log. Only a platform admin sees a payee's destination.
- **Settings:** `OTP_SECRET` (HMAC key for stored codes; production refuses the dev value). SMS is
  mocked behind `backend/app/adapters/sms/`; in development each admin reads their codes in the
  "SMS inbox (dev)" panel on the Chama page.
- **Operator CLI** (from `backend/`; every refusal exits 1 with the API message):

```powershell
uv run python -m app.cli chama create --name "Kibaha Land Group" `
  --admin 0713000101 --admin 0713000102 --admin 0713000103 --quorum 2
# prints: created chama <id> (2 of 3)
uv run python -m app.cli chama add-admin --chama <id> --phone 0713000104
uv run python -m app.cli chama remove-admin --chama <id> --user <user-uuid>
uv run python -m app.cli chama add-member --chama <id> --phone 0713000201
# prints: added member; control number <number>   (deposit with simulate-payment)
uv run python -m app.cli chama add-payee --name "Mzee Salum Land Sales" --kind land_seller `
  --destination-kind mobile_money --destination 0713000123
uv run python -m app.cli chama verify-payee --payee <payee-uuid>
uv run python -m app.cli chama revoke-payee --payee <payee-uuid> --reason "Account closed"
uv run python -m app.cli chama list-requests --chama <id> --status pending
uv run python -m app.cli chama expire-requests        # safe to run repeatedly
```

- **Web:** `/chama` lists your Chamas; `/chama/[id]` shows the pool, your contributions, requests
  with approve/reject, new requests (admins), members, and admins and quorum (platform admins).
  Platform admins create Chamas at `/admin/chamas` and keep the registry at `/admin/payees`.
- **API:** `/chama/*` and `/payees/*`, plus `POST /payments/events/{id}/allocate-chama` (see
  [`contracts/api.md`](specs/007-chama-multisig-escrow/contracts/api.md)).

## Checks

| Where | Command |
|-------|---------|
| backend | `uv run pytest` · `uv run ruff check .` · `uv run ruff format --check .` |
| frontend | `npm test` · `npm run lint` · `npm run typecheck` · `npm run build` |

Backend tests run against the real `ledger_test` Postgres database, which Compose creates on
first start.

> **Windows note:** the folder name contains `&`, which breaks npm's `.cmd` shims (`npx`,
> `node_modules/.bin/*`). The scripts in `frontend/package.json` call each tool's JS entry point
> with `node` directly to avoid this. Use `npm run <script>`, not `npx <tool>`.

## Workflow

Features are built in small phases with Spec Kit:
`/speckit-specify` → `/speckit-plan` → `/speckit-tasks` → `/speckit-implement`.
The project owner reviews, commits and pushes every phase.

| Phase | Feature | Status |
|-------|---------|--------|
| 001 | Foundation & phone + password auth with roles | ✅ |
| 002 | Core double-entry ledger | ✅ |
| 003 | Payments intake (mocked mobile money, control numbers) | ✅ |
| 004 | Rent-to-own contracts: payment split + equity vesting | ✅ |
| 005 | RTO missed-payment rules: grace, late fees, default, convert/forfeit | ✅ |
| 006 | Co-buying cap table | ✅ |
| 007 | Chama land pooling + multi-sig approvals | ✅ |
| 008 | Subdivision calculator + legal vault | next |
| 009 | Alternative credit scoring | |
| 010 | Lender portal | |
