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
[`specs/002-double-entry-ledger/quickstart.md`](specs/002-double-entry-ledger/quickstart.md).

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
| 004 | Rent-to-own contracts: payment split + equity vesting | next |
| 005 | RTO missed-payment rules | |
| 006 | Co-buying cap table | |
| 007 | Chama land pooling + multi-sig approvals | |
| 008 | Subdivision calculator + legal vault | |
| 009 | Alternative credit scoring | |
| 010 | Lender portal | |
