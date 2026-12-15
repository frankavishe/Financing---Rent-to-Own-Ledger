# Quickstart & Validation: Immutable Double-Entry Ledger

Start from a working Phase 001 setup (see `specs/001-foundation-auth/quickstart.md`). Run
the commands in PowerShell from the repo root.

## 1. Migrate and test
```powershell
docker compose up -d db
cd backend
uv run alembic upgrade head          # applies 0002_ledger
uv run alembic downgrade 0001_users_audit; uv run alembic upgrade head   # reversible
uv run ruff check .; uv run pytest   # all green
uv run fastapi dev app/main.py
```
Frontend, in a new terminal:
```powershell
cd frontend; npm run lint; npm run typecheck; npm test; npm run dev
```

## 2. Scenarios
1. **Admin and tenant.** Register tenant "Amina Juma" / `0712345678` at `/register`, then create
   an admin:
   `cd backend; uv run python -m app.cli create-user --phone 0754000111 --name "Ops Admin" --role platform_admin --password adminpass1`
2. **Create accounts (US1).** Sign in as the admin and open `/admin/ledger`. Create account
   `2100-T1` "Tenant escrow – Amina" (liability), owned by Amina. Amina's user ID is shown on
   her dashboard. The trial balance should list
   `1100`, `2100-T1` and `3000`.
3. **Post an entry (US1).** Post "Opening deposit" with reference `ADJ-0001`: debit `1100`
   150,000 and credit `2100-T1` 150,000. The submit button stays disabled until the totals match.
   - Afterwards `1100` and `2100-T1` should each show TZS 150,000, and the trial balance should
     show balanced.
   - Submit `ADJ-0001` again with different amounts. You should see "Reference already used".
4. **Unbalanced entry rejected at the DB (US2).**
   ```powershell
   docker compose exec db psql -U ledger -d ledger -c "BEGIN; INSERT INTO journal_entries(description,source_type,source_ref,actor_type) VALUES ('bad','manual_adjustment','X1','operator'); COMMIT;"
   ```
   This should fail with `journal entry … is unbalanced`.
   ```powershell
   docker compose exec db psql -U ledger -d ledger -c "UPDATE postings SET amount = 1;"
   ```
   This should fail with `postings is append-only`.
5. **Reversal (US2).** Under recent entries, click Reverse on entry `ADJ-0001` and give the reason
   "Posted to wrong tenant".
   - A new reversal entry should appear, and both balances should return to TZS 0.
   - Reversing the same entry again should show "Entry already reversed".
6. **Owner view (US3).** Sign in as Amina. `/ledger` should list only `2100-T1`, and its statement
   should show both entries with running balances in Dar es Salaam time.
   - Register a second tenant. Opening `/ledger/accounts/<Amina's id>` should show "not found".
   - Opening `/admin/ledger` as the tenant should show "forbidden".
7. **CLI (US4).**
   ```powershell
   uv run python -m app.cli create-account --code 4000 --name "Rent income" --type income
   uv run python -m app.cli post-entry --description "Demo rent" --reference CLI-1 --line 1100:D:50000 --line 4000:C:50000
   uv run python -m app.cli reverse-entry --entry-no <n> --reason "Demo reversal"
   ```
8. **Privacy.** The backend console should contain no phone numbers during the run.
