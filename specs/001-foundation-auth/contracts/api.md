# API Contract: Foundation & Authentication

Base URL (dev): `http://localhost:8000`. JSON in and out. Errors follow the FastAPI default
`{"detail": ...}`. The authoritative schema is served at `/openapi.json`.

## GET /health
- 200 `{"status":"ok","database":"ok"}`
- 503 `{"status":"degraded","database":"unavailable"}`

## POST /auth/register
Request: `{"full_name": str, "phone": str, "password": str, "role": "tenant"|"landlord"|"chama_member"}`
- 201 → `UserOut`
- 409 `{"detail":"Phone number already registered"}`
- 422 invalid phone, name, password length, or a non-self-service role

## POST /auth/login
Request: `{"phone": str, "password": str}`
- 200 `{"access_token": str, "token_type": "bearer", "expires_in": int}` (seconds)
- 401 `{"detail":"Invalid phone number or password"}`. This is also returned for an unknown
  number, a malformed number and an inactive account.

## GET /auth/me  (Bearer)
- 200 → `UserOut`
- 401 missing, invalid or expired token, or an inactive user

## GET /auth/admin-check  (Bearer, role `platform_admin`)
- 200 `{"ok": true}`
- 401 unauthenticated · 403 `{"detail":"Forbidden"}`

## UserOut
`{"id": uuid, "full_name": str, "phone": "+255XXXXXXXXX", "roles": [str], "is_active": bool, "created_at": iso8601}`

## Operator CLI (backend)
- `uv run python -m app.cli create-user --phone P --name N --role R [--role R2 ...] [--password X]`
- `uv run python -m app.cli grant-role --phone P --role R`

Both exit 0 on success and non-zero with a message on error. Both write audit rows. Granting a
role the user already has changes nothing and writes no audit row.
