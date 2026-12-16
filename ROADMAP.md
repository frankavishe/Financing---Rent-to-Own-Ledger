# Roadmap — Financing & Rent-to-Own Ledger

An alternative financing and rent-to-own ledger for Tanzania. It turns mobile-money cash flow into bank-grade, auditable financial proof.

**Stack:** Next.js (frontend) · FastAPI + uv (backend) · PostgreSQL 16 in Docker Compose · built phase by phase with Spec Kit.

> **📍 You are here:** Phases **001–007 are done**. Next up: **008 Subdivision calculator + legal vault** (not started).

---

## Status at a glance

| Phase | Name | Status | Spec folder | Commit |
|---|---|---|---|---|
| 001 | Foundation & authentication | ✅ Done | `specs/001-foundation-auth` | `c2fc039` |
| 002 | Immutable double-entry ledger | ✅ Done | `specs/002-double-entry-ledger` | `16634b3` |
| 003 | Payments intake (mocked mobile money + control numbers) | ✅ Done | `specs/003-payments-intake` | `d68070d` |
| 004 | Rent-to-own split & equity vesting | ✅ Done | `specs/004-rto-split-vesting` | `06076fa`, `63b564a` |
| 005 | Missed-payment rules | ✅ Done | `specs/005-missed-payment-rules` | `ed0d73c` |
| 006 | Co-buying cap table | ✅ Done | `specs/006-co-buying-cap-table` | `08fbe60` |
| 007 | Chama multi-signature escrow | ✅ Done | `specs/007-chama-multisig-escrow` | — |
| 008 | Subdivision calculator + legal vault | ⏭ Next | — | — |
| 009 | Alternative credit scoring | ⬜ Planned | — | — |
| 010 | Lender portal | ⬜ Planned | — | — |
| 011+ | Real integrations | ⬜ Planned | — | — |

---

## Completed phases

### 001 — Foundation & authentication ✅
- Local environment (Docker Postgres, FastAPI, Next.js) and a health check that confirms the service and its database are reachable.
- Register and sign in with a Tanzanian phone number (+255 or 07/06 formats) and a password; a dashboard and sign-out.
- Roles: tenant, landlord, lender, chama_admin, chama_member, platform_admin. Elevated roles are granted only by an operator seed command.
- An append-only audit log for account and role events. Phone numbers and passwords never appear in logs.

### 002 — Immutable double-entry ledger ✅
- Typed accounts (asset, liability, equity, income, expense) in TZS, with an optional owner.
- Every journal entry balances (debits = credits) and the database enforces it. Entries are append-only, and mistakes are fixed by reversing entries.
- Admins post idempotent adjusting entries and see a trial balance. Account owners see their own balances and statements.
- An operator CLI and an admin page.

### 003 — Payments intake (mocked) ✅
- Each tenant gets one persistent control number to use as the payment reference.
- Signed notifications from a mocked mobile-money provider become exactly one ledger entry each, even when the same notification is delivered many times.
- Unmatched payments go to suspense, and an admin allocates them.
- Tenants see how to pay and their receipts. Admins get a payments desk with a simulator and operator commands.

### 004 — Rent-to-own split & equity vesting ✅
- An admin records an RTO agreement: tenant, landlord, property, purchase price, monthly rent and start date.
- Each payment is split automatically: rent still owed goes to the landlord, and the rest goes to equity escrow.
- Tenants see their equity percentage grow. Landlords see their agreements (read-only).
- An admin agreements desk, an operator command, and a way to apply unapplied credit.

### 005 — Missed-payment rules ✅
- A grace period per agreement (7 days by default). A month still unpaid after the grace period is late and gets a status.
- A one-off late fee for each late month: a percentage of the rent still unpaid, owed to the landlord.
- Payments now cover **fees → rent → equity**, in that order.
- An admin can convert an agreement in default to a standard lease or forfeit equity. Tenants, landlords and admins all see where each agreement stands.

### 006 — Co-buying cap table ✅
- Up to 10 co-buyers (family or partners) share one agreement. The original tenant is the lead.
- Each co-buyer's payments are split under the shared agreement and attributed to them. Rent is shared; only equity counts toward ownership shares.
- A real-time cap table, computed from the ledger, shows each co-buyer's contribution, share of equity and share of the property.
- When an agreement ends, the escrow left is returned to the co-buyers in proportion to what they put in.

### 007 — Chama multi-signature escrow ✅
- Group land-pooling wallets: each Chama has a pool account, and each member pays in with their own control number.
- Money goes out only to a verified payee (land seller, surveyor, ...) and only after M of N admins approve, each with a one-time SMS code (mocked). The requester can't approve their own request.
- Requested amounts are reserved until they are paid, rejected, withdrawn, cancelled or expire (7 days), so the pool can't be promised twice.
- Members see the pool and their contributions; admins see each member's total. No phone number or payee destination reaches Chama users.

---

## Upcoming phases

### 008 — Subdivision calculator + legal vault ⏭ *Next*
- Map each member's contribution to square meters of the net subdivided plots, after deducting road and public-utility allowances.
- Attach sale agreements, Ardhi search receipts and survey maps to the group's ledger timeline.

### 009 — Alternative credit scoring
- Use deposit history, utility payments (LUKU, DAWASA via GePG or SMS) and milestone record to build a risk score.
- Scoring metrics: **Consistency**, **Liquidity Buffer**, **Commitment**.

### 010 — Lender portal
- Read-only underwriting dashboard for SACCOs and MFIs: verified cash flow, downloadable audit PDFs and automatic loan-repayment deduction triggers.

### 011+ — Real integrations
- Replace the mocks with real services: mobile money (Selcom, AzamPay, ClickPesa), identity (NIDA, BRELA), GePG and bank APIs (CRDB, NMB).

---

## How each phase is built

```
specify → ⏸ review → plan → ⏸ review → tasks → implement → ⏸ review → you commit
```
Each phase is a separate Spec Kit cycle under `specs/NNN-name/` (spec, plan, research, data-model, quickstart, tasks).

## Map to the source-of-truth modules

| Module (from `project source of truth.md`) | Phases |
|---|---|
| Foundations (accounts, ledger, payments) | 001, 002, 003 |
| 2. Rent-to-Own & Co-Buying Ledger | 004, 005, 006 |
| 3. Group Land-Pooling (Chama) | 007, 008 |
| 1. Alternative Credit Scoring + Lender Portal | 009, 010 |
| Real-world rails | 011+ |
