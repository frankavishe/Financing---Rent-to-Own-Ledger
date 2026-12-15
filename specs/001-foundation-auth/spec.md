# Feature Specification: Foundation & Authentication

**Feature Branch**: `001-foundation-auth`

**Created**: 2026-12-15

**Status**: Draft

**Input**: User description: "Foundation & authentication (Phase 001). Set up the platform foundation: a running local environment, a health check that confirms the service and its data store are reachable, and user accounts. Users register and sign in with a Tanzanian mobile phone number (+255, accepting local formats like 07XXXXXXXX/06XXXXXXXX) and a password. Each user has one or more roles: tenant, landlord, lender, chama_admin, chama_member, platform_admin. Self-registration may only choose tenant, landlord or chama_member; elevated roles are granted by an operator seed command. Signed-in users see a dashboard showing their name, phone and roles and can sign out; protected pages redirect anonymous visitors to sign-in. Role-restricted actions return forbidden for users lacking the role. Account-creation and role-grant events are recorded in an append-only audit log. Phone numbers and passwords must never appear in logs. Out of scope: OTP verification, password reset, NIDA identity verification, ledger and payments."

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Register and sign in with a phone number (Priority: P1)

A tenant, landlord or chama member in Dar es Salaam opens the web app, creates an account using
their full name, mobile phone number (in any common local format) and a password, chooses their
role, and is then able to sign in and see their personal dashboard showing their name, normalized
phone number and roles. They can sign out.

**Why this priority**: Every later module (ledger, rent-to-own, chama pooling, credit scoring)
needs a known, authenticated user. Without accounts nothing else can be attributed or audited.

**Independent Test**: Register a new account through the web app, sign out, sign back in, and
verify the dashboard shows the correct details.

**Acceptance Scenarios**:

1. **Given** no account exists for 0712 345 678, **When** a visitor registers with name "Amina
   Juma", phone "0712345678", a password of at least 8 characters and role "tenant", **Then** the
   account is created with phone stored as +255712345678 and the visitor is signed in and taken to
   the dashboard.
2. **Given** an account exists for +255712345678, **When** the user signs in with "+255712345678"
   or "255712345678" or "0712345678" and the correct password, **Then** they reach the dashboard
   showing name, phone and role "tenant".
3. **Given** an account exists, **When** someone signs in with the wrong password or an
   unregistered number, **Then** sign-in fails with the same generic message ("Invalid phone
   number or password") so it does not reveal which numbers are registered.
4. **Given** an account already exists for a number, **When** someone tries to register the same
   number in a different format, **Then** registration is refused with a "number already
   registered" message.
5. **Given** a signed-in user on the dashboard, **When** they sign out, **Then** their session ends
   and visiting the dashboard redirects them to sign-in.

---

### User Story 2 - Platform is running and verifiably healthy (Priority: P2)

A developer or operator starts the whole platform locally with documented commands and can confirm
in one request that the service is up and its data store is reachable.

**Why this priority**: The owner must be able to run, verify and demo each phase reliably. It is
needed alongside P1 but delivers no end-user value on its own.

**Independent Test**: Follow the quickstart on a clean machine with the prerequisites installed;
the health check reports healthy. Stop the data store; the health check reports it as unavailable.

**Acceptance Scenarios**:

1. **Given** the platform is started per the quickstart, **When** the health check is requested,
   **Then** it reports overall status "ok" and data store "ok".
2. **Given** the data store is stopped, **When** the health check is requested, **Then** it
   reports a degraded/unavailable status instead of hanging or crashing.

---

### User Story 3 - Role-based access and operator-granted roles (Priority: P3)

An operator grants elevated roles (lender, chama_admin, platform_admin) to a user using an
operator command. Actions reserved for a role are refused for users without it.

**Why this priority**: Lender and chama-admin capabilities in later phases depend on trustworthy
role assignment. Self-service elevation would let anyone read borrower data or approve
disbursements.

**Independent Test**: Use the operator command to create a platform_admin; confirm that user can
access an admin-only check while a tenant receives "forbidden".

**Acceptance Scenarios**:

1. **Given** a visitor registering, **When** they try to choose "lender", "chama_admin" or
   "platform_admin", **Then** registration is refused (these options are not offered in the UI and
   are rejected if submitted).
2. **Given** an operator runs the role-grant command for an existing user with role
   "platform_admin", **Then** that user's roles include platform_admin and an audit record of the
   grant exists.
3. **Given** a tenant is signed in, **When** they call an action restricted to platform_admin,
   **Then** the action is refused as forbidden; **Given** a platform_admin, **Then** it succeeds.

---

### User Story 4 - Tamper-proof audit trail of account events (Priority: P3)

Every account creation and role grant is written to an audit log that cannot be edited or deleted,
so that later disputes about who had which permission can be settled from the record.

**Why this priority**: Required by the constitution (auditability) and establishes the
append-only pattern the ledger in Phase 002 depends on.

**Independent Test**: Register a user and grant a role; confirm two audit records exist; attempt to
modify or delete an audit record directly in the data store and confirm it is rejected.

**Acceptance Scenarios**:

1. **Given** a successful registration, **Then** an audit record "user.registered" exists with the
   actor, the affected user and a UTC timestamp, and without the phone number or password.
2. **Given** any existing audit record, **When** anyone (including a database user of the
   application) attempts to change or delete it, **Then** the attempt is rejected.

### Edge Cases

- Phone numbers with spaces, dashes or a leading "+" (e.g. "+255 712-345-678") are accepted and
  normalized; numbers that are not Tanzanian mobile numbers (wrong length, landline prefixes,
  other country codes, letters) are rejected with a clear validation message.
- Passwords shorter than 8 characters or longer than 128 characters are rejected.
- Full name must be 2–120 characters after trimming whitespace.
- A session token that is expired, malformed or signed with a different key is treated as signed
  out (no error page leak; redirect to sign-in).
- A deactivated account cannot sign in and existing sessions stop working.
- Granting a role a user already has is a no-op and does not duplicate the role (still audited
  once per command run that changes something; no record if nothing changed).
- Two simultaneous registrations for the same number result in exactly one account.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: The platform MUST be startable locally with documented commands, including its data
  store, back-end service and web front-end.
- **FR-002**: The system MUST expose a health check reporting service status and data-store
  reachability, responding within 5 seconds even when the data store is down.
- **FR-003**: Visitors MUST be able to register with full name, Tanzanian mobile phone number,
  password and one self-service role (tenant, landlord or chama_member).
- **FR-004**: The system MUST normalize phone numbers to international format (+255 followed by 9
  digits, starting with 6 or 7) and treat all accepted local formats of the same number as the
  same identity.
- **FR-005**: The system MUST reject registration for a phone number that already has an account.
- **FR-006**: The system MUST store passwords only as salted, slow one-way hashes; plain passwords
  MUST never be stored or logged.
- **FR-007**: Registered users MUST be able to sign in with phone number and password and receive
  a session that expires after a configurable period (default 60 minutes).
- **FR-008**: Failed sign-in MUST return the same generic message regardless of whether the phone
  number exists.
- **FR-009**: Signed-in users MUST be able to view a dashboard showing their full name, normalized
  phone number and roles, and MUST be able to sign out.
- **FR-010**: Protected pages MUST redirect visitors without a valid session to sign-in.
- **FR-011**: Each user MUST hold one or more roles from: tenant, landlord, lender, chama_admin,
  chama_member, platform_admin.
- **FR-012**: Elevated roles (lender, chama_admin, platform_admin) MUST NOT be obtainable through
  self-registration; they MUST be grantable only via an operator command, which can also create a
  new user directly.
- **FR-013**: Actions restricted to specific roles MUST be refused as "forbidden" for users lacking
  those roles, and as "unauthenticated" for visitors without a session.
- **FR-014**: The system MUST record an audit entry for each account creation and each role grant,
  containing action, actor (or "system/operator"), affected user, and UTC timestamp.
- **FR-015**: Audit entries MUST be append-only: modification and deletion MUST be rejected by the
  data store itself, not only by application code.
- **FR-016**: Phone numbers and passwords MUST NOT appear in application logs or audit entries
  details.
- **FR-017**: Deactivated accounts MUST NOT be able to sign in or use existing sessions.

### Key Entities

- **User**: A person using the platform. Attributes: unique identifier, full name, normalized
  phone number (unique), password hash, set of roles, active flag, creation time (UTC).
- **Role**: One of the fixed values tenant, landlord, lender, chama_admin, chama_member,
  platform_admin. Some are self-service, others operator-granted.
- **Audit Entry**: An immutable record of a security- or finance-relevant action. Attributes:
  identifier, action name, actor (user or operator), affected entity type and id, non-sensitive
  details, timestamp (UTC).
- **Session**: Proof that a user signed in, with an expiry; it carries the user identity, not the
  phone number or password.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: A first-time visitor can create an account and reach their dashboard in under 2
  minutes.
- **SC-002**: A developer with prerequisites installed can start the full platform and see a
  healthy health check within 10 minutes by following the quickstart.
- **SC-003**: 100% of the documented accepted phone formats for the same number resolve to one
  account; 100% of the documented invalid formats are rejected.
- **SC-004**: 0 occurrences of phone numbers or passwords in application logs during a full
  register → sign-in → dashboard → sign-out run.
- **SC-005**: 100% of attempts to modify or delete audit entries are rejected.
- **SC-006**: 100% of role-restricted checks refuse users lacking the role, verified by automated
  tests.

## Assumptions

- Login identifier is the phone number (owner decision); email is not collected in this phase.
- No OTP/SMS verification of phone ownership yet; it will be added later behind an adapter.
  Until then, accounts are unverified.
- No password reset, account editing or role revocation in this phase (role revocation will come
  with the admin tooling in a later phase).
- Sessions are bearer sessions held by the web front-end in a cookie not readable by page
  scripts; no "remember me" or refresh tokens in this phase.
- UI language is English; copy is kept simple so Swahili can be added later.
- Single-tenant deployment; development runs on the owner's Windows machine with Docker.
- Out of scope: NIDA/BRELA identity verification, ledger, payments, rent-to-own, chama, credit
  scoring (Phases 002+).
