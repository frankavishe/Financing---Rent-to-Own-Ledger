# Quickstart & Validation: Rent-to-Own Split and Equity Vesting

Start from a working Phase 003 setup (see `specs/003-payments-intake/quickstart.md`). There are
no new settings. Run the commands in PowerShell from the repo root.

## 1. Migrate and test
```powershell
docker compose up -d db
cd backend
uv run alembic upgrade head          # applies 0004_rto
uv run alembic downgrade 0003_payments; uv run alembic upgrade head   # reversible (on an empty dev DB)
uv run ruff check .; uv run pytest   # all green, including the 001–003 suites
uv run fastapi dev app/main.py
```
Frontend, in a new terminal:
```powershell
cd frontend; npm run lint; npm run typecheck; npm test; npm run dev
```

## 2. Scenarios
The examples use a start date in the current month, so that exactly one month of rent is due.

1. **Users.**
   - Tenant "Amina Juma" `0712345123`: register at `/register`.
   - Landlord "Baraka Mushi" `0754222333`: register at `/register` with role landlord.
   - Admin `0754000111`: exists from earlier phases.
   - A second tenant "Neema" `0713000444`: register at `/register`.
2. **Create an agreement (US1/US5).** Sign in as the admin and open `/admin/agreements`. Create
   one for tenant `0712345123` and landlord `0754222333` with property "Kigamboni plot 12, house
   B", price 60,000,000, rent 200,000 and a start date of the 1st of this month.
   - It should be listed with ownership 0.00% and 200,000 rent owed.
   - `/admin/ledger` should show `2200-…` "Equity escrow – Kigamboni…" and `2300-…` "Rent payable
     – Baraka".
   - Creating a second agreement for Amina should show "Tenant already has an active agreement".
   - Using Neema as the landlord should show "User is not a landlord".
3. **Automatic split (US2).** In `/admin/payments`, issue Amina a control number and simulate
   TZS 500,000.
   - The event should show a split entry number.
   - Rent payable should be 200,000, escrow 300,000, and Amina's receipts should go back to its
     earlier balance.
   - Simulate TZS 100,000 more, and all of it should go to escrow (400,000).
   - The trial balance should still be balanced.
4. **Small payment (US2).** For a fresh agreement (Neema with landlord Baraka), simulate 150,000.
   All of it should go to rent, with 50,000 still owed.
5. **Replay (US2).** Replay a signed webhook twice with the same transaction id, using the
   snippet from 003 quickstart step 4. There should be exactly one receipt entry and one split
   entry.
6. **Suspense allocation splits (US2).** Simulate 80,000 against `900000000000`, then allocate it
   to Amina. The allocation should be followed by a split: 80,000 to escrow, because rent is
   covered.
7. **Tenant view (US3).** Sign in as Amina and open `/home`.
   - She should see ownership 0.80% (480,000 ÷ 60,000,000), equity 480,000, remaining 59,520,000
     and rent owed 0.
   - The split history should show 3 rows, with dates in Dar es Salaam time.
   - A tenant without an agreement should see "no rent-to-own agreement yet".
8. **Landlord view (US4).** Sign in as Baraka and open `/landlord`.
   - Both agreements should appear, with tenant names and no phone numbers.
   - Opening `/admin/agreements` should show "forbidden".
9. **Apply unapplied credit (US5).**
   - Register tenant "Juma" `0714000555`, issue a number and simulate 300,000 while Juma has no
     agreement. It should stay in receipts.
   - Create Juma's agreement with Baraka, rent 100,000, starting today. Open its detail page and
     click "Apply unapplied credit": it should split 100,000 to rent and 200,000 to equity.
   - Applying again should show "No unapplied credit".
10. **CLI (US5).** Register tenant `0715000666` first.
    ```powershell
    cd backend
    uv run python -m app.cli create-agreement --tenant-phone 0715000666 --landlord-phone 0754222333 --property "Kibaha unit 3" --price 30000000 --rent 150000 --start 2027-01-01
    ```
    It should print `agreement <id> escrow 2200-…`, with no phone numbers.
