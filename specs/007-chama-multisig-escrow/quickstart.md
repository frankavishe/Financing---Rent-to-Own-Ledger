# Quickstart & Validation: Chama Multi-Signature Escrow

Start from a working Phase 006 setup (see `specs/006-co-buying-cap-table/quickstart.md`). Add
`OTP_SECRET` (at least 16 characters) to `.env`. The dev default works locally and is refused in
production. Run the commands in PowerShell from the repo root.

## 1. Migrate and test
```powershell
docker compose up -d db
cd backend
uv run alembic upgrade head            # applies 0007_chama
uv run alembic downgrade 0006_co_buyers; uv run alembic upgrade head   # reversible (empty dev DB)
uv run ruff check .; uv run pytest     # all green, including the 001–006 suites
uv run fastapi dev app/main.py
```
Frontend, in a new terminal:
```powershell
cd frontend; npm run lint; npm run typecheck; npm test; npm run dev
```

## 2. Scenarios

Create these users with `create-user` (see the data model and contract for the shapes):

| User | Phone | Roles |
|---|---|---|
| Baraka | `0756100001` | chama_admin |
| Rehema | `0756100002` | chama_admin |
| Juma | `0756100003` | chama_admin, chama_member |
| Mwajuma | `0713200001` | chama_member |
| Said | `0713200002` | chama_member |
| Ops admin | `0754000111` | platform_admin |

1. **Setup and quorum bounds (US1).**
   - `chama create --name "Kibaha Land Group"` with the three admins and `--quorum 3` should be
     refused, because the quorum can be at most admins − 1.
   - Repeating it with `--quorum 2` should give `created chama <id> (2 of 3)`.
   - Removing an admin should be refused (the quorum would become unreachable).
2. **Members and control numbers (US1).** Sign in as Baraka, open `/chama/<id>` and add Mwajuma
   and Said by phone. Each should get one control number. Adding Mwajuma again should be refused.
   Said should not be able to add members (403/404).
3. **Deposits (US2).**
   - `simulate-payment --control-number <Mwajuma's> --amount 6000000 --txn-id CH-1` should leave
     a pool of 6,000,000, with Mwajuma's contribution at 6,000,000.
   - Repeating it with the same `--txn-id` should change nothing.
   - Said pays 4,000,000, which makes the pool 10,000,000.
   - A payment to an unknown number should go to suspense. Allocating it to Said in Chama K via
     `/admin/payments` should add it to his contribution.
4. **Payees (US5).**
   - Add "Mzee Salum Land Sales" (land_seller, mobile money) through `/admin/payees`.
   - Before verification, a request to it should be refused. Verify it.
   - Baraka's payee picker should show only `•••• nnn`.
5. **Approval by quorum (US3).**
   - Baraka requests 8,000,000 to the seller. Available should become 2,000,000, with the pool
     still 10,000,000.
   - Baraka's "Approve" should be refused with "You created this request…".
   - Rehema asks for a code. It appears in the dev SMS box on the page (or
     `GET /chama/dev/sms-outbox`). A wrong code should
     report attempts left. The right code records 1 of 2 approvals.
   - Juma approves with his code. The request should become `executed`, with one entry (Dr pool
     / Cr payee payable), a pool of 2,000,000, and the seller's payable at 8,000,000.
6. **Overdraw race (edge case).** With 2,000,000 available, fire two 1,500,000 requests at the
   same time. One should succeed, and the other should get "Amount exceeds the available
   balance". The integration test does this with two connections.
7. **Rejection, cancellation and expiry (US4).**
   - In the 2-of-3 Chama, a request rejected by Rehema with a reason should become `rejected`
     immediately.
   - The requester cancels another request.
   - A third request left for 7 days should show `expired`. The integration test covers this by
     passing a later `now` to the service.
   - `chama expire-requests` persists the expiry.
   - In all three cases the available balance comes back.
8. **Revocation (FR-018).** Create a pending request to a payee, then revoke the payee. The
   request should be `cancelled` (`payee_revoked`).
9. **Member view and privacy (US6, SC-006).**
   - Sign in as Mwajuma. `/chama/<id>` should show the pool, reserved and available amounts, her
     own deposits only, and all requests with approval counts. There should be no member list.
   - Baraka should see the member totals.
   - A tenant should get 404.
   - Search the network responses, audit details and CLI output for the
     phone numbers, the payee destination and the codes. There should be no matches.
10. **Ledger check (SC-004).** The trial balance should still balance. The pool account balance
    should equal Σ deposits − Σ executed (10,000,000 + allocation − 8,000,000).

Note the results in `checklists/requirements.md`.
