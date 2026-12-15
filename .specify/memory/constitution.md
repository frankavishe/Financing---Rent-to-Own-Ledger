# Alternative Financing & Rent-to-Own Ledger Constitution

## Core Principles

### I. Immutable Double-Entry Ledger (NON-NEGOTIABLE)
- Every movement of money MUST be recorded as a journal entry with two or more postings whose
  debits equal credits. An unbalanced entry MUST be rejected, enforced in PostgreSQL
  (constraint or deferred trigger) and not only in application code.
- Posted journal entries and postings are append-only. UPDATE and DELETE on them MUST be blocked
  at the database level. Corrections are made only through new reversing/adjusting entries that
  reference the original.
- Derived figures (balances, equity percentages, cap tables, plot allocations, credit metrics)
  MUST be computable from the ledger. Cached projections are allowed only if they can be rebuilt.

Rationale: the product's value is turning informal cash flow into bank-grade proof. A ledger that
can be edited proves nothing.

### II. Integer Money & Deterministic Calculations
- Monetary amounts MUST be stored and computed as integers in the smallest unit (TZS, BIGINT).
  Floating-point types MUST NOT be used for money, in the DB, API or frontend.
- Ratios (equity %, contribution share, scores) MUST use `Decimal`/`NUMERIC` with an explicitly
  documented rounding mode. Remainders from splits MUST be allocated by a documented, deterministic
  rule so totals always reconcile to the source amount.
- Every API response carrying money MUST state its currency.

### III. Auditability & Traceable Provenance
- Every ledger entry MUST reference its source event (payment webhook ID, control number, manual
  adjustment with actor and reason). Ingestion of external events MUST be idempotent on the
  provider's transaction reference.
- Actions that change financial state or permissions (approvals, disbursements, forfeitures, role
  changes) MUST write an audit record: actor, timestamp (UTC), action and before/after reference.
- Timestamps are stored in UTC. They are displayed in Africa/Dar_es_Salaam time.

### IV. Test-First for Financial Logic
- Ledger posting, payment splitting, equity vesting, missed-payment rules, subdivision allocation and
  credit scoring MUST have tests written before or with the implementation. These cover balance
  invariants, rounding and remainder handling, idempotency and rejection paths.
- Database-level guarantees (balance enforcement, append-only) MUST be covered by integration tests
  against real PostgreSQL. SQLite and mocks MUST NOT be used for this.
- A phase is not done while any test fails.

### V. Small Vertical Slices
- Work is delivered in small, numbered Spec Kit features (`specs/NNN-name/`). Each one is a working
  slice across DB migration, API and UI, and is independently demoable.
- Each feature MUST follow specify → (clarify) → plan → tasks → (analyze) → implement.
- YAGNI: build only what the current feature's spec requires. Future modules are not scaffolded
  early.

### VI. Integrations Behind Adapters
- External systems (Selcom, AzamPay, ClickPesa, CRDB/NMB, GePG, NIDA, BRELA, SMS gateways) MUST be
  accessed through an adapter interface with a mock implementation used in development and tests.
- Inbound webhooks MUST be signature-verified (mock adapters simulate this) and MUST be safe to
  replay.
- Provider-specific payload shapes MUST NOT leak past the adapter boundary into domain logic.

### VII. Security & Privacy of Identity Data
- Secrets live in environment variables (`.env`, never committed; `.env.example` documents them).
- NIDA numbers, phone numbers and identity documents are personal data. They MUST be access
  controlled by role and MUST NOT appear in logs.
- Authorization is role-based (e.g. tenant, landlord/developer, lender, chama_admin, chama_member,
  platform_admin). Lender access to a borrower's data is read-only and MUST require that
  borrower's consent.

## Technology Stack & Constraints

- **Frontend**: Next.js (App Router, TypeScript, strict mode) in `frontend/`.
- **Backend**: FastAPI (Python, dependencies managed with `uv`) in `backend/`. SQLAlchemy 2.x,
  Alembic migrations, Pydantic v2 schemas.
- **Database**: PostgreSQL 16, run locally through `docker-compose.yml`. Every schema change MUST
  go through an Alembic migration.
- **Testing**: pytest (backend, against Postgres). Vitest and/or Playwright (frontend).
- **Contracts**: The backend OpenAPI schema is the API contract. Each feature documents its
  endpoints in `specs/NNN-*/contracts/`.
- **Locale**: Currency TZS. UI copy in English first, structured so it can support Swahili later.
- **Platform**: Development happens on Windows. Scripts and docs MUST give PowerShell-compatible
  commands.

## Development Workflow & Quality Gates

- **Git ownership**: The project owner commits and pushes all changes. AI agents MUST NOT run
  `git commit`, `git push` or other history-rewriting commands. At the end of each feature or phase
  the agent stops, summarizes the changed files and proposes a commit message.
- **Review checkpoints**: The agent pauses for the owner's review after the spec, after the plan
  and after implementation of each feature.
- **Definition of done** for a feature:
  1. Migrations apply cleanly from an empty database.
  2. Backend tests pass (`uv run pytest`). Frontend lint, type-check and tests pass.
  3. The feature's UI flow works end-to-end against the running API.
  4. All tasks in `tasks.md` are checked off, or deferrals are documented in the spec.

## Governance

- This constitution supersedes other practices. Plans MUST include a Constitution Check, and
  violations MUST be justified in the plan's Complexity Tracking section.
- Amendments are made with `/speckit-constitution`, approved by the project owner, and versioned
  semantically: MAJOR for removing or redefining principles, MINOR for adding or expanding them,
  PATCH for clarifications.
- `project source of truth.md` is the product vision. Where a spec conflicts with it, the owner
  decides, and the spec records the decision.

**Version**: 1.0.0 | **Ratified**: 2026-12-15 | **Last Amended**: 2026-12-15
