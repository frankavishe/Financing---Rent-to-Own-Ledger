# Tasks: Foundation & Authentication

**Input**: Design documents from `specs/001-foundation-auth/`
**Prerequisites**: plan.md, spec.md, research.md, data-model.md, contracts/api.md, quickstart.md

**Tests**: Included. Constitution IV requires tests for DB-level guarantees and security logic.

## Format: `[ID] [P?] [Story] Description`

---

## Phase 1: Setup (Shared Infrastructure)

- [ ] T001 Create `docker-compose.yml` with service `db` (image `postgres:16`, user/password/db `ledger`, port 5432, named volume `pgdata`, healthcheck `pg_isready -U ledger`) and mount `db/init/` to `/docker-entrypoint-initdb.d`
- [ ] T002 [P] Create `db/init/01-create-test-db.sql` that runs `CREATE DATABASE ledger_test OWNER ledger;`
- [ ] T003 [P] Create root `.env.example` with DATABASE_URL, TEST_DATABASE_URL, JWT_SECRET, JWT_EXPIRES_MINUTES=60, CORS_ORIGINS
- [ ] T004 Initialize uv project in `backend/` (`pyproject.toml`, Python 3.13) with deps fastapi[standard], sqlalchemy>=2, alembic, psycopg[binary], pydantic-settings, pyjwt, pwdlib[argon2]; dev deps pytest, httpx, ruff; configure ruff and pytest (`testpaths=["tests"]`)
- [ ] T005 [P] Scaffold `frontend/` with create-next-app (TypeScript, App Router, Tailwind, ESLint, `src/`), add Vitest + Testing Library + jsdom, scripts `test` and `typecheck`, and `frontend/.env.example` with `API_URL=http://localhost:8000`

## Phase 2: Foundational (Blocking Prerequisites)

- [ ] T006 Implement Settings (database_url, test_database_url, jwt_secret, jwt_algorithm=HS256, jwt_expires_minutes=60, cors_origins), loaded from root `.env`, in `backend/app/core/config.py`
- [ ] T007 [P] Create DeclarativeBase in `backend/app/db/base.py`, plus the engine, SessionLocal and `get_db` dependency (psycopg, `connect_timeout=3`) in `backend/app/db/session.py`
- [ ] T008 [P] Create the Role StrEnum (`tenant, landlord, lender, chama_admin, chama_member, platform_admin`) and `SELF_SERVICE_ROLES = {tenant, landlord, chama_member}` in `backend/app/domain/roles.py`
- [ ] T009 Create the User model in `backend/app/models/user.py`. Columns:
  - id uuid PK default `gen_random_uuid()`
  - full_name varchar(120) NOT NULL
  - phone_e164 varchar(13) NOT NULL UNIQUE, CHECK `~ '^\+255[67][0-9]{8}$'`
  - password_hash text NOT NULL
  - roles text[] NOT NULL, non-empty, CHECK `roles <@ ARRAY[...allowed]`
  - is_active boolean NOT NULL default true
  - created_at timestamptz NOT NULL default now()
- [ ] T010 [P] Create the AuditLog model in `backend/app/models/audit.py`. Columns:
  - id bigint identity
  - occurred_at timestamptz default now()
  - actor_type varchar(16): `user|operator|system`
  - actor_id uuid NULL
  - action varchar(64)
  - entity_type varchar(32)
  - entity_id text
  - details jsonb NOT NULL default `{}`
- [ ] T011 Configure Alembic (`backend/alembic.ini`, `backend/alembic/env.py`, reading the URL from Settings or the `-x dburl=` override) and write migration `backend/alembic/versions/0001_users_audit.py`. It must:
  - enable pgcrypto
  - create both tables
  - create the `forbid_mutation()` function
  - add the row trigger `audit_log_no_update_delete` and the statement trigger `audit_log_no_truncate`, raising `audit_log is append-only`
- [ ] T012 [P] Implement `record_audit(db, actor_type, actor_id, action, entity_type, entity_id, details)` in `backend/app/services/audit.py`
- [ ] T013 [P] Implement `hash_password`, `verify_password` (pwdlib Argon2), `create_access_token(user_id)` and `decode_access_token` in `backend/app/core/security.py`
- [ ] T014 Create the FastAPI app factory with CORS and router registration, and no request-body logging, in `backend/app/main.py`
- [ ] T015 Create test fixtures in `backend/tests/conftest.py`:
  - a session-scoped migration of `ledger_test` (`alembic upgrade head`)
  - a per-test connection with an outer transaction and SAVEPOINT session (`join_transaction_mode="create_savepoint"`), rolled back at teardown
  - a `client` fixture overriding `get_db`

## Phase 3: User Story 1 – Register and sign in with a phone number (P1) 🎯 MVP

**Goal**: Register, sign in, view the dashboard and sign out using a Tanzanian phone number.
**Independent Test**: Quickstart scenarios 1–5.

- [ ] T016 [P] [US1] Unit tests for phone normalization in `backend/tests/unit/test_phone.py`. Accepted: `0712345678`, `0612345678`, `255712345678`, `+255712345678`, `+255 712-345-678`. Rejected: wrong length, `0222…` landline, `+254…`, letters, empty.
- [ ] T017 [P] [US1] Integration tests in `backend/tests/integration/test_auth.py`:
  - register returns 201 with the normalized phone
  - a duplicate in another format returns 409
  - a short password returns 422
  - an elevated role returns 422
  - login with any accepted format returns 200
  - a wrong password and an unknown number both return 401 with the same message
  - `/auth/me` returns 200 with a token, and 401 without one, with a garbage token, or for an inactive user
- [ ] T018 [US1] Implement `normalize_tz_phone(raw) -> str` (raises ValueError) in `backend/app/domain/phone.py`
- [ ] T019 [US1] Create the Pydantic schemas in `backend/app/schemas/auth.py`:
  - `RegisterIn`: full_name trimmed to 2–120 chars, phone normalized via a validator, password 8–128 chars, role in SELF_SERVICE_ROLES
  - `LoginIn`
  - `TokenOut`
  - `UserOut`, which maps phone_e164 to `phone`
- [ ] T020 [US1] Implement `register_user` (IntegrityError on the unique phone → DuplicatePhone; audit `user.registered` with details `{"roles":[...],"source":"self"}`) and `authenticate` (returns None on any failure; inactive users fail) in `backend/app/services/users.py`
- [ ] T021 [US1] Implement `get_current_user` (Bearer → decode → load the active user, else 401) in `backend/app/api/deps.py`
- [ ] T022 [US1] Implement the `POST /auth/register`, `POST /auth/login` and `GET /auth/me` endpoints in `backend/app/api/auth.py`, matching `contracts/api.md`
- [ ] T023 [P] [US1] Write the server-side API helper (`apiFetch` with base URL from `API_URL`, optional bearer token) in `frontend/src/lib/api.ts`, and the session cookie helpers (`setSession`, `getSession` and `clearSession`; httpOnly, sameSite lax, `secure` in production, maxAge = expires_in) in `frontend/src/lib/session.ts`
- [ ] T024 [P] [US1] Write the client-side phone hint helper `looksLikeTzMobile` and its unit tests, in `frontend/src/lib/phone.ts` and `frontend/src/lib/phone.test.ts`
- [ ] T025 [US1] Implement the server actions `registerAction`, `loginAction` and `logoutAction`. Register signs the user in automatically; errors are mapped to form messages. File: `frontend/src/app/(auth)/actions.ts`
- [ ] T026 [US1] Build the `LoginForm` and `RegisterForm` client components (useActionState, register offers only the Tenant/Landlord/Chama member roles) in `frontend/src/components/`, with a render test in `frontend/src/components/LoginForm.test.tsx`
- [ ] T027 [US1] Create the pages `frontend/src/app/(auth)/login/page.tsx` and `frontend/src/app/(auth)/register/page.tsx`, plus the landing page `frontend/src/app/page.tsx` with links
- [ ] T028 [US1] Create the dashboard page in `frontend/src/app/dashboard/page.tsx`. It calls `/auth/me` server-side, redirects to `/login` on 401, shows the name, phone and roles, and has a sign-out button.
- [ ] T029 [US1] Add a route guard that redirects `/dashboard` to `/login` when the session cookie is missing. Use `frontend/src/proxy.ts` on Next 16+, otherwise `frontend/src/middleware.ts`.

**Checkpoint**: US1 is fully functional. Quickstart steps 1–5 pass.

## Phase 4: User Story 2 – Platform running and verifiably healthy (P2)

**Goal**: One request shows whether the API and DB are healthy.
**Independent Test**: `/health` returns ok, then returns 503 after the DB is stopped.

- [ ] T030 [P] [US2] Integration tests in `backend/tests/integration/test_health.py`: ok with the DB up, and 503 `degraded` when the DB dependency raises an OperationalError (simulated via dependency override)
- [ ] T031 [US2] Implement `GET /health` (`SELECT 1`; 200 ok or 503 degraded) in `backend/app/api/health.py`

## Phase 5: User Story 3 – Role-based access & operator-granted roles (P3)

**Goal**: Elevated roles can be granted only through the operator CLI, and role guards return 403.
**Independent Test**: Quickstart scenario 6.

- [ ] T032 [P] [US3] Integration tests in `backend/tests/integration/test_rbac.py` (tenant gets 403 on `/auth/admin-check`, platform_admin gets 200, no token gets 401) and in `backend/tests/integration/test_cli.py`:
  - create-user writes an audit row
  - grant-role adds the role and writes an audit row
  - granting a role the user already has is a no-op with no audit row
  - an unknown phone exits non-zero
- [ ] T033 [US3] Implement the `require_roles(*roles)` dependency in `backend/app/api/deps.py`, and the `GET /auth/admin-check` endpoint in `backend/app/api/auth.py`
- [ ] T034 [US3] Implement `create_user_by_operator` (audit `user.created_by_operator`) and `grant_role` (audit `user.role_granted` with details `{"role":...}` only when the roles change) in `backend/app/services/users.py`
- [ ] T035 [US3] Implement the operator CLI (`create-user` and `grant-role` subcommands; getpass when `--password` is omitted; `main(argv, session_factory)` so it is testable) in `backend/app/cli.py`

## Phase 6: User Story 4 – Tamper-proof audit trail (P3)

**Goal**: Audit rows cannot be changed or deleted at the DB level.
**Independent Test**: Quickstart scenario 7.

- [ ] T036 [US4] Integration tests in `backend/tests/integration/test_audit_append_only.py`:
  - registering creates a `user.registered` row whose details contain no phone
  - UPDATE, DELETE and TRUNCATE on audit_log each raise `audit_log is append-only`

## Phase 7: Polish & Cross-Cutting Concerns

- [ ] T037 [P] Write the root `README.md`: overview, prerequisites, PowerShell quickstart, project layout, and a note that the owner commits
- [ ] T038 Run all checks: backend `uv run ruff check .` and `uv run pytest`; frontend `npm run lint`, `npm run typecheck`, `npm test` and `npm run build`. Fix any failures.
- [ ] T039 Run quickstart scenarios 1–7 against the running stack and confirm no phone numbers or passwords appear in the backend console logs (SC-004)

## Dependencies & Execution Order

- Setup (T001–T005) → Foundational (T006–T015) → US1 → US2/US3/US4 (independent of each other; US3 and US4 reuse US1's services) → Polish.
- Within each story, tests come first (they should fail), then the implementation.

## Parallel Examples

- Setup: T002, T003 and T005 run alongside T004.
- Foundational: T007, T008, T010, T012 and T013 touch different files.
- US1: T016, T017, T023 and T024 can start together. Backend T018–T022 are sequential.

## Implementation Strategy

MVP = Phases 1–3 (US1). Then add US2, US3 and US4 in turn, re-running the test suite after each.
Stop at the end of Phase 7 so the owner can review and commit.
