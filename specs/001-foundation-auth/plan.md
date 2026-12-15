# Implementation Plan: Foundation & Authentication

**Branch**: `001-foundation-auth` | **Date**: 2026-12-15 | **Spec**: [spec.md](./spec.md)

**Input**: Feature specification from `specs/001-foundation-auth/spec.md`

## Summary

Stand up the monorepo (PostgreSQL 16 in Docker Compose, FastAPI backend, Next.js frontend) and
deliver phone + password authentication with roles. The backend issues short-lived JWTs after
verifying Argon2 password hashes. Phone numbers are normalized to `+255XXXXXXXXX`. Roles are a
Postgres text array, self-service roles are limited at the API, and elevated roles are granted by
an operator CLI. Account events go to an `audit_log` table made append-only by Postgres triggers.
The Next.js app keeps the JWT in an httpOnly cookie set by server actions (backend-for-frontend
pattern), and route protection (`proxy.ts`/`middleware.ts`) redirects anonymous visitors.

## Technical Context

**Language/Version**: Python 3.13 (backend, pinned via uv); TypeScript 5 / Node 24 (frontend)

**Primary Dependencies**: FastAPI, SQLAlchemy 2, Alembic, psycopg 3, pydantic-settings, PyJWT,
pwdlib[argon2]; Next.js (App Router, latest stable), React, Tailwind CSS

**Storage**: PostgreSQL 16 (Docker Compose); databases `ledger` (dev) and `ledger_test` (tests)

**Testing**: pytest + httpx TestClient against real Postgres (per-test transaction rollback);
Vitest + Testing Library (frontend); ruff, eslint, tsc

**Target Platform**: Local dev on Windows 11 (PowerShell); Linux containers later

**Project Type**: Web application (frontend + backend)

**Performance Goals**: Auth endpoints < 500 ms p95 locally (Argon2 is the dominant cost);
health check responds < 5 s even when DB is down

**Constraints**: No PII (phone/password) in logs or audit details; audit table append-only at DB
level; money rules not applicable yet

**Scale/Scope**: Phase 001: ~6 API endpoints, 4 pages, 2 tables

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| Principle | Status | Notes |
|-----------|--------|-------|
| I. Immutable ledger | N/A (pattern seeded) | No ledger yet; `audit_log` gets DB-level append-only triggers, which Phase 002 reuses |
| II. Integer money | N/A | No monetary fields in this phase |
| III. Auditability | PASS | `user.registered`, `user.created_by_operator` and `user.role_granted` audit rows; UTC timestamps |
| IV. Test-first | PASS | DB guarantees (append-only, unique phone) tested against real Postgres; phone normalization unit-tested |
| V. Small vertical slice | PASS | DB → API → UI register/login/dashboard flow is demoable |
| VI. Adapters | N/A | No external integrations (OTP deferred) |
| VII. Security & privacy | PASS | Argon2 hashes, httpOnly cookie, generic login error, role guard, no PII logging, secrets in `.env` |
| Stack & workflow | PASS | Next.js/FastAPI/uv/SQLAlchemy/Alembic/Postgres 16; PowerShell docs; agent does not commit |

Post-design re-check: PASS. There are no violations, so Complexity Tracking is empty.

## Project Structure

### Documentation (this feature)

```text
specs/001-foundation-auth/
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── contracts/api.md
├── checklists/requirements.md
└── tasks.md            # /speckit-tasks
```

### Source Code (repository root)

```text
docker-compose.yml
db/init/01-create-test-db.sql
.env.example
README.md

backend/
├── pyproject.toml            # uv project
├── alembic.ini
├── alembic/
│   ├── env.py
│   └── versions/0001_users_audit.py
├── app/
│   ├── main.py               # create_app(), CORS, routers
│   ├── cli.py                # create-user / grant-role operator commands
│   ├── core/config.py        # Settings (pydantic-settings)
│   ├── core/security.py      # hash/verify password, create/decode JWT
│   ├── db/session.py         # engine, SessionLocal, get_db
│   ├── db/base.py            # DeclarativeBase
│   ├── models/user.py
│   ├── models/audit.py
│   ├── domain/phone.py       # normalize_tz_phone()
│   ├── domain/roles.py       # Role enum, SELF_SERVICE_ROLES
│   ├── services/users.py     # register_user, authenticate, grant_role (+ audit)
│   ├── services/audit.py     # record_audit()
│   ├── schemas/auth.py
│   └── api/{deps.py,health.py,auth.py}
└── tests/
    ├── conftest.py
    ├── unit/test_phone.py
    └── integration/{test_health.py,test_auth.py,test_rbac.py,test_audit_append_only.py,test_cli.py}

frontend/
├── package.json
├── vitest.config.ts
└── src/
    ├── proxy.ts (or middleware.ts, per Next version)   # protects /dashboard
    ├── lib/{api.ts,session.ts,phone.ts}
    ├── app/
    │   ├── layout.tsx, page.tsx
    │   ├── (auth)/actions.ts
    │   ├── (auth)/login/page.tsx, (auth)/register/page.tsx
    │   └── dashboard/page.tsx
    └── components/{LoginForm.tsx,RegisterForm.tsx}
    tests: src/**/*.test.ts(x)
```

**Structure Decision**: This is a web application with separate `backend/` and `frontend/`
projects in one repo. Postgres runs in Docker. The backend and frontend run natively for fast
reloads.

## Complexity Tracking

No violations.
