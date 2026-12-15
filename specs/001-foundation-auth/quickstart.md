# Quickstart & Validation: Foundation & Authentication

## Prerequisites
Docker Desktop, uv, Node 20+ (24 tested). Run the commands from the repo root in PowerShell.

## 1. Database
```powershell
Copy-Item .env.example .env        # then set JWT_SECRET to a long random string
docker compose up -d db
docker compose ps                  # db should show (healthy)
```

## 2. Backend
```powershell
cd backend
uv sync
uv run alembic upgrade head
uv run pytest                      # all green
uv run fastapi dev app/main.py     # http://localhost:8000/docs
```
Validate: `Invoke-RestMethod http://localhost:8000/health` should return `status=ok, database=ok`.
Run `docker compose stop db` and call it again: you should get HTTP 503 within 5 seconds. Then
run `docker compose start db`.

## 3. Frontend (new terminal)
```powershell
cd frontend
Copy-Item .env.example .env.local
npm install
npm test; npm run lint; npm run typecheck
npm run dev                        # http://localhost:3000
```

## 4. End-to-end scenarios (spec User Stories)
1. Go to `/register` and register "Amina Juma" / `0712 345 678` / `password123` / Tenant. You
   should land on `/dashboard` showing `+255712345678` and `tenant`.
2. Sign out. Opening `/dashboard` should redirect to `/login`.
3. Log in with `+255712345678` and the right password. You should see the dashboard.
4. Log in with a wrong password. You should see "Invalid phone number or password".
5. Register `255712345678` again. You should see "Phone number already registered".
6. Make yourself an admin:
   `cd backend; uv run python -m app.cli grant-role --phone 0712345678 --role platform_admin`.
   After you log in again, the dashboard should list `platform_admin`. `GET /auth/admin-check`
   should return 200 for this user and 403 for a plain tenant.
7. Check that the audit log can't be changed:
   `docker compose exec db psql -U ledger -d ledger -c "DELETE FROM audit_log;"` should fail
   with "audit_log is append-only".
