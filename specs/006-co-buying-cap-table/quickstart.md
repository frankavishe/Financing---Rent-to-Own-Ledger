# Quickstart & Validation: Co-Buying Cap Table

Start from a working Phase 005 setup (see `specs/005-missed-payment-rules/quickstart.md`). There
are no new settings or dependencies. Run the commands in PowerShell from the repo root.

## 1. Migrate and test
```powershell
docker compose up -d db
cd backend
uv run alembic upgrade head            # applies 0006_co_buyers
uv run alembic downgrade 0005_late_rules; uv run alembic upgrade head   # reversible (empty dev DB)
uv run ruff check .; uv run pytest     # all green, including the 001–005 suites
uv run fastapi dev app/main.py
```
Frontend, in a new terminal:
```powershell
cd frontend; npm run lint; npm run typecheck; npm test; npm run dev
```

## 2. Scenarios
Users:
- tenant Amina `0712345123`
- tenant Neema `0713000444`
- tenant Juma `0715000555`, created with `create-user --roles tenant`
- landlord Baraka `0754222333`
- admin `0754000111`

Each tenant needs a control number (`issue-control-number`).

1. **Existing agreements are unchanged (SC-005).** Before creating anything new, open an
   agreement from phase 005 in `/admin/agreements/<id>`. Its figures should match phase 005, and
   its cap table should have one row: the tenant, lead, at 100.00% of equity.
2. **Add co-buyers (US1).** Create an agreement for Amina with price 60,000,000, rent 200,000,
   start today and a 0% fee. On its detail page, add Juma and Neema by phone. There should be
   3 co-buyers, with Amina as lead.
   - Adding Juma again, or adding Baraka, should be refused with the contract's messages.
   - `uv run python -m app.cli add-co-buyer --agreement <id> --phone 0712345123` should exit 1,
     with no phone number in the output.
3. **Attributed splits (US2).** Simulate TZS 500,000 from Juma's control number. The split
   should show rent 200,000, equity 300,000 and payer Juma. Simulate TZS 100,000 from Amina. It
   should all be equity, with payer Amina.
4. **Cap table (US3).** It should show:

   | Co-buyer | Equity | Share of equity | Share of property |
   |---|---|---|---|
   | Juma | 300,000 | 75.00% | 0.50% |
   | Amina | 100,000 | 25.00% | 0.16% |
   | Neema | 0 | 0.00% | 0.00% |

   The total should be 400,000 at 0.66%.
   - Sign in as Neema and open `/home`. She should see the same table with names only, and no
     split history, because she has paid nothing.
   - Sign in as Juma. He should see only his own split.
5. **Removal rules (US1).** Removing Neema with the reason "Changed her mind" should work. She
   should now show as removed, and a later payment from her should stay unsplit in her receipts.
   Removing Juma (who has contributed) or Amina (the lead) should be refused.
6. **Landlord view (US5).** Sign in as Baraka and open `/landlord`. The agreement should show
   the cap table with names, and no phone numbers anywhere in the page or in the network
   responses.
7. **Ending (US4).** Use the 005 back-dated technique to put a co-bought agreement into default.
   Create it with a start date 3 months and 3 days ago, add co-buyer B, and back-date payments
   to day 1, before any rent was due, so that equity is A 1,500,000 and B 500,000. Run the late
   check, then forfeit it.
   - The single settlement entry should pay arrears plus fees (X) to the landlord. The remaining
     (2,000,000 − X) should be split 75/25 between A and B, with A + B + X = 2,000,000 exactly.
     The spec's US4 example, with X = 630,000, gives A 1,027,500 and B 342,500. That case is
     covered exactly by an integration test.
   - Both co-buyers should see the outcome and their own return in `/home`.
   - Both should be free to join a new agreement.
8. **Privacy (SC-007).** Search the audit log details and CLI output from scenarios 2–7 for any
   of the phone numbers. There should be no matches.

Note the results in `checklists/requirements.md`.
