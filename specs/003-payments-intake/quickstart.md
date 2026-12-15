# Quickstart & Validation: Payments Intake

Start from a working Phase 002 setup (see `specs/002-double-entry-ledger/quickstart.md`). Add
these to `.env` (`.env.example` documents them):
```text
APP_ENV=development
MOCK_PROVIDER_SECRET=dev-mock-provider-secret-change-me
PAYMENT_SIMULATOR_ENABLED=true
```
Run the commands in PowerShell from the repo root.

## 1. Migrate and test
```powershell
docker compose up -d db
cd backend
uv run alembic upgrade head          # applies 0003_payments
uv run alembic downgrade 0002_ledger; uv run alembic upgrade head   # reversible (on an empty dev DB)
uv run ruff check .; uv run pytest   # all green
uv run fastapi dev app/main.py
```
Frontend, in a new terminal:
```powershell
cd frontend; npm run lint; npm run typecheck; npm test; npm run dev
```

## 2. Scenarios
1. **Users.** Register tenant "Amina Juma" / `0712345123` at `/register`. If the admin
   `0754000111` from 002 doesn't exist, create it with `app.cli create-user`.
2. **Issue a control number (US1/US4).** Sign in as the admin and open `/admin/payments`. Issue a
   number for `0712345123`.
   - A 12-digit number starting with `9` should appear.
   - Issuing again should return the same number.
   - `/admin/ledger` should list `2100-…` "Tenant receipts – Amina" with a balance of 0, and also
     `2900` Unallocated receipts.
3. **Matched payment (US1).** Simulate TZS 250,000 against Amina's number.
   - The events list should show `matched` with an entry number.
   - Amina's receipts account and `1100` should both rise by 250,000.
   - The trial balance should still be balanced.
4. **Replay is idempotent (US1).** Send a signed notification twice with the same transaction id.
   ```powershell
   $body = '{"transaction_id":"MM-0001","reference":"<number>","amount":1000,"currency":"TZS","msisdn":"255712345123","paid_at":"2026-12-15T09:30:00Z"}'
   $hmac = [System.Security.Cryptography.HMACSHA256]::new([Text.Encoding]::UTF8.GetBytes("dev-mock-provider-secret-change-me"))
   $sig = -join ($hmac.ComputeHash([Text.Encoding]::UTF8.GetBytes($body)) | ForEach-Object { $_.ToString("x2") })
   1..2 | ForEach-Object { Invoke-RestMethod -Method Post -Uri http://localhost:8000/payments/webhooks/mock -Body $body -ContentType application/json -Headers @{ "X-Mock-Signature" = $sig } }
   ```
   - The first response should have `duplicate: false` and the second `duplicate: true`, with
     only one new ledger entry.
   - Change the signature, for example to `00`, and the response should be 401. Nothing new should
     appear.
5. **Suspense and allocation (US2).** Simulate TZS 80,000 against `900000000000`, a number that
   fails the check digit.
   - The event should show `suspense`, and `2900` should be 80,000.
   - Filter the list to "In suspense", then allocate the event to `0712345123` with the note
     "Payer called; typo".
   - The status should become `allocated`, `2900` should go back to 0, and Amina's receipts
     account should be 330,000 (plus 1,000 from step 4).
   - Allocating the same event again should show "Payment already allocated".
6. **Tenant view (US3).** Sign in as Amina and open `/payments`.
   - You should see her control number, the "how to pay" steps and three receipts, with times in
     Dar es Salaam time.
   - A second tenant without a number should see "not issued yet".
   - Opening `/admin/payments` as a tenant should show "forbidden".
7. **CLI (US5).**
   ```powershell
   cd backend
   uv run python -m app.cli issue-control-number --phone 0712345123
   uv run python -m app.cli simulate-payment --control-number <number> --amount 50000 --txn-id CLI-1
   uv run python -m app.cli simulate-payment --control-number <number> --amount 50000 --txn-id CLI-1   # duplicate
   ```
8. **Production gating.** Set `APP_ENV=production` and restart the API.
   - `POST /payments/simulate` should return 404, and the desk should hide the simulator.
   - Set it back to `development` afterwards.
9. **Append-only.**
   ```powershell
   docker compose exec db psql -U ledger -d ledger -c "UPDATE payment_events SET amount = 1;"
   ```
   This should fail with an append-only error.
10. **Privacy.** Run these queries. Neither should return any rows:
    ```powershell
    docker compose exec db psql -U ledger -d ledger -c "SELECT details FROM audit_log WHERE details::text LIKE '%712345123%';"
    docker compose exec db psql -U ledger -d ledger -c "SELECT payer_masked FROM payment_events WHERE payer_masked LIKE '%712345%';"
    ```
    The backend console should also contain no phone numbers.
