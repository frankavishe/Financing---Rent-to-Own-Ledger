# Quickstart & Validation: Missed-Payment Rules

Start from a working Phase 004 setup (see `specs/004-rto-split-vesting/quickstart.md`). There are
no new settings or dependencies. Run the commands in PowerShell from the repo root.

## 1. Migrate and test
```powershell
docker compose up -d db
cd backend
uv run alembic upgrade head            # applies 0005_late_rules
uv run alembic downgrade 0004_rto; uv run alembic upgrade head   # reversible (on an empty dev DB)
uv run ruff check .; uv run pytest     # all green, including the 001–004 suites
uv run fastapi dev app/main.py
```
Frontend, in a new terminal:
```powershell
cd frontend; npm run lint; npm run typecheck; npm test; npm run dev
```

## 2. Scenarios
Lateness depends on dates. To reproduce it without waiting, create agreements whose **start date
is in the past**. Users are the same as in 004:
- tenant Amina `0712345123`
- tenant Neema `0713000444`
- landlord Baraka `0754222333`
- admin `0754000111`

1. **Terms and validation (US1).** In `/admin/agreements`, create an agreement for Neema with a
   late fee of 30%. It should be refused with "Late fee must be between 0.00% and 25.00%". Then
   create one for Neema with a start date 3 months and 3 days ago, rent 200,000, price
   20,000,000, the defaults (7 days, 5.00%, 3) and no payments.
   - It should be listed as **In default**: 3 late months (the 4th month's grace period is still
     running) and rent owed of 800,000 (4 months due).
2. **Lateness check (US2/US5).** Click "Check lateness now".
   - It should report 3 fees charged, 30,000 in total. The agreement detail should show three
     fee rows of 10,000.
   - Clicking it again should charge 0.
   - `uv run python -m app.cli assess-late` should print `charged 0 fees`.
3. **Fees first (US3).** Issue Neema a control number and simulate TZS 900,000. The split should
   show fee 30,000, rent 800,000 and equity 70,000. The status should be **Current** and fees
   owed 0.
4. **Fee basis at the deadline (US2).** Create a fresh agreement for Amina, with a start date 20
   days ago, rent 200,000 and the defaults. Simulate TZS 50,000 back-dated to before the grace
   deadline:
   `uv run python -m app.cli simulate-payment --control-number <n> --amount 50000 --received-at <start+2 days>T10:00:00+03:00`.
   Run the check. The fee should be 7,500 (5% of 150,000).
5. **Tenant view (US5).** Sign in as Amina and open `/home`. It should show a **Late** badge,
   days late, rent owed, fees owed of 7,500, the next due date and the grace deadline. The split
   history should have a Fee column.
6. **Landlord view (US5).** Sign in as Baraka and open `/landlord`. Both agreements should show
   their status, rent owed and fees, with names only and no phone numbers.
7. **End an agreement (US4).** Register tenant Juma `0714000555`. Create an agreement for him
   with a start date 4 months and 3 days ago, rent 200,000 and price 20,000,000. Simulate TZS
   2,000,000 back-dated to **before the start date** with `--received-at`. Nothing is owed then,
   so it all goes to equity. Click "Check lateness now".
   - Juma should be **In default**: 4 late months (the 5th is still in grace), rent owed 1,000,000
     (5 months due) and fees owed 40,000.
   - The **End agreement** form appears only for agreements that are in default. It is not shown
     for Amina's, which is only late.
   - Choose Forfeit and give a reason. One settlement entry should debit escrow 2,000,000, credit
     Baraka's rent payable 1,040,000 and credit Juma's receipts 960,000.
   - The status should be **Forfeited** and escrow 0.
   - Trying to end it again should give "Agreement has already ended".
8. **After ending (US4).** Simulate a payment for Juma. It should stay in receipts, with no
   split. `/home` for Juma should show the outcome and the credit returned. The admin can create
   a new agreement for Juma.
9. **Audit and privacy.** `/admin/audit` should show `rto.late_fee_charged`,
   `rto.late_check_run` and `rto.agreement_ended` with amounts and no phone numbers. The CLI
   output should contain no phone numbers.

## 3. Expected automated coverage
- `tests/unit/test_late_rules.py`: deadlines and cutoffs (grace 0/7/28, a 31st start,
  deadlines that cross a month), lateness, status, fee rounding, the fee → rent → equity split
  and the pct parser.
- `tests/integration/test_late_rules_db.py`: the guard on the new columns, append-only fees and
  endings, the CHECKs and the source type.
- `tests/integration/test_late_fees.py`:
  - the fee basis is fixed at the cutoff, whenever the check runs;
  - running the check 10 times charges once;
  - fees are charged lazily on a split;
  - the `fees_from` cutoff;
  - a concurrent check and payment charge once;
  - a randomized invariant (SC-001/002).
- `tests/integration/test_rto_end.py`: settlement maths and shortfall, refusals, no split
  afterwards, escrow 0, a new agreement allowed, the trial balance balanced.
- `tests/integration/test_rto_api.py` and `test_cli.py`: the new routes, RBAC, the status
  filter, no phone numbers, and `assess-late`.
- Frontend: `StatusBadge.test.tsx`, `OwnershipCard.test.tsx` (late figures) and
  `EndAgreementForm.test.tsx`.
