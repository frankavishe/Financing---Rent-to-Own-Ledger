# Data Model: Foundation & Authentication

## users
| Column | Type | Rules |
|--------|------|-------|
| id | uuid PK | default `gen_random_uuid()` |
| full_name | varchar(120) | NOT NULL, 2–120 chars after trim (API) |
| phone_e164 | varchar(13) | NOT NULL, UNIQUE, CHECK `~ '^\+255[67][0-9]{8}$'` |
| password_hash | text | NOT NULL (Argon2id) |
| roles | text[] | NOT NULL, non-empty, CHECK `roles <@ ARRAY['tenant','landlord','lender','chama_admin','chama_member','platform_admin']` |
| is_active | boolean | NOT NULL default true |
| created_at | timestamptz | NOT NULL default `now()` (UTC) |

**Validation (API layer)**:
- The password must be 8–128 characters.
- Self-registration accepts exactly one role, and it must be in `{tenant, landlord, chama_member}`.

**Lifecycle**: created (active) → deactivated (`is_active=false`, set by an operator; not exposed
in this phase). A deactivated user can't sign in, and their existing tokens are rejected.

## audit_log (append-only)
| Column | Type | Rules |
|--------|------|-------|
| id | bigint identity PK | |
| occurred_at | timestamptz | NOT NULL default `now()` |
| actor_type | varchar(16) | `user` \| `operator` \| `system` |
| actor_id | uuid NULL | FK-less reference to users.id. It stays valid even if users change later. |
| action | varchar(64) | e.g. `user.registered`, `user.created_by_operator`, `user.role_granted` |
| entity_type | varchar(32) | e.g. `user` |
| entity_id | text | id of the affected entity |
| details | jsonb | NOT NULL default `{}`; never contains phone numbers or passwords |

**DB guarantees**: triggers `audit_log_no_update_delete` (row-level, BEFORE UPDATE OR DELETE) and
`audit_log_no_truncate` (statement-level, BEFORE TRUNCATE) call `forbid_mutation()`, which raises
`audit_log is append-only`.

## Role (enum, application)
`tenant, landlord, lender, chama_admin, chama_member, platform_admin`.
`SELF_SERVICE_ROLES = {tenant, landlord, chama_member}`.
