# Research: Foundation & Authentication

## Password hashing
- **Decision**: Argon2id via `pwdlib[argon2]` (`PasswordHash.recommended()`).
- **Rationale**: Current FastAPI docs recommend it. It is a memory-hard KDF and the library is
  maintained.
- **Alternatives**: passlib + bcrypt (passlib is unmaintained); raw bcrypt (72-byte limit).

## Session tokens
- **Decision**: HS256 JWT (PyJWT) with `sub` = user UUID and `exp` (default 60 min). The token
  holds no phone number or roles; roles are loaded from the DB on each request, so deactivation
  and role grants take effect immediately.
- **Alternatives**: server-side session table (more state; reconsider when refresh/revocation is
  needed); OAuth2 provider (overkill for phase 1).

## Web session handling
- **Decision**: Backend-for-frontend. Next.js server actions call FastAPI and store the JWT in an
  httpOnly, SameSite=Lax cookie (`Secure` in production). Server components read the cookie and
  call the API server-side. A route guard (`proxy.ts` in Next 16+, `middleware.ts` before it)
  redirects visitors without a cookie, and pages also redirect when `/auth/me` returns 401
  (expired or invalid token).
- **Rationale**: Page JavaScript never sees the token (prevents XSS token theft), and the browser
  never calls FastAPI directly, so CORS stays minimal.
- **Alternatives**: localStorage token (XSS-exposed); NextAuth/Auth.js (an extra abstraction on
  top of our own backend auth).

## Phone normalization
- **Decision**: Strip spaces, dashes, dots and parentheses. Accept `0[67]XXXXXXXX`,
  `255[67]XXXXXXXX` and `+255[67]XXXXXXXX`, and output `+255[67]XXXXXXXX`. Reject everything
  else.
- **Rationale**: Tanzanian mobile numbers are 9 digits after the country code and start with 6 or
  7 (Vodacom, Airtel, Tigo/Yas, Halotel, TTCL). Being strict keeps identities unique.
- **Alternatives**: the `phonenumbers` library (heavy; the rule set here is small and fixed).

## Roles storage
- **Decision**: `roles text[]` on `users` with a CHECK constraint that every element is in the
  allowed set (`roles <@ ARRAY[...]`) and the array is non-empty.
- **Alternatives**: a user_roles join table (more normalized; not needed until scoped roles such
  as per-chama admin; revisit in Phase 007).

## Append-only audit log
- **Decision**: Postgres `BEFORE UPDATE OR DELETE` row trigger and `BEFORE TRUNCATE` statement
  trigger that `RAISE EXCEPTION`. A generic function `forbid_mutation()` is reused by ledger
  tables in Phase 002.
- **Rationale**: This is enforced by the DB itself, as the constitution requires (FR-015).
- **Testing implication**: Tests cannot TRUNCATE between runs. Each test runs inside an outer
  transaction that is rolled back (SQLAlchemy `join_transaction_mode="create_savepoint"`).

## Test database
- **Decision**: A separate `ledger_test` database, created by the Compose init script. The pytest
  session runs `alembic upgrade head` on it, which also proves migrations apply from empty.

## Health check
- **Decision**: `GET /health` runs `SELECT 1` with `connect_timeout=3`. It returns 200
  `{"status":"ok","database":"ok"}`, or 503 `{"status":"degraded","database":"unavailable"}`.

## Logging / PII
- **Decision**: No request-body logging. Auth errors log only the user UUID, never the phone
  number. Audit `details` hold role names and the source (`self`/`operator`) only.

## Operator commands
- **Decision**: `uv run python -m app.cli create-user ...` and `grant-role ...` (argparse). The
  password is read with `getpass` when `--password` is not given.
