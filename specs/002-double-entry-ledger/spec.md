# Feature Specification: Immutable Double-Entry Ledger

**Feature Branch**: `002-double-entry-ledger`

**Created**: 2026-12-15

**Status**: Draft

**Input**: User description: "Phase 002 – immutable double-entry ledger. Typed accounts (asset, liability, equity, income, expense) with a unique code, TZS currency and an optional owner user. Every money movement is a journal entry of two or more postings whose debits equal credits, enforced by the data store. Entries and postings are append-only; corrections are made by reversing entries that reference the original. Platform admins create accounts, post manual adjusting entries with a reason and a reference (idempotent), reverse entries, and see a trial balance, via the API, an operator command and an admin page. Account owners see their own accounts, balances and statements. Payments intake, rent-to-own splitting and other automatic posting come in later phases."

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Admin records a balanced adjusting entry (Priority: P1)

A platform admin needs to record money that has already moved (for example, an opening balance
for a tenant who has paid deposits outside the platform). They create the accounts involved, then
post a journal entry with a reason and a reference. Each line debits or credits an account in whole
Tanzanian shillings. The entry is accepted only if total debits equal total credits. Afterwards
the account balances and the trial balance reflect it.

**Why this priority**: Every later module (payments intake, rent-to-own split, cap tables,
chama escrow, credit scoring) writes into this ledger. A trustworthy posting path and balances are
the minimum viable ledger.

**Independent Test**: As an admin, create a tenant-owned escrow account, post a balanced entry
against the mobile-money clearing account, and confirm both balances and a balanced trial balance.

**Acceptance Scenarios**:

1. **Given** accounts "1100 Mobile money clearing" (asset) and "2100-T1 Tenant escrow" (liability),
   **When** an admin posts "Opening deposit", reference "ADJ-0001", debit 1100 by TZS 150,000 and
   credit 2100-T1 by TZS 150,000, **Then** the entry is recorded with a sequential entry number and
   both accounts show a balance of TZS 150,000.
2. **Given** the same accounts, **When** an admin submits lines that do not balance (debit 150,000,
   credit 140,000), **Then** the entry is rejected and no balance changes.
3. **Given** entry "ADJ-0001" was posted, **When** the same request is submitted again (for
   example, after a network retry), **Then** no second entry is created and the original is
   returned.
4. **Given** entry "ADJ-0001" was posted, **When** a different entry is submitted with reference
   "ADJ-0001", **Then** it is rejected as a conflicting reference.
5. **Given** any set of posted entries, **When** the admin views the trial balance, **Then** total
   debits equal total credits.

---

### User Story 2 - Ledger history cannot be edited; mistakes are reversed (Priority: P1)

A posted entry can never be changed or deleted, by the application or by anyone with direct
data-store access. When an admin finds a mistake, they reverse the entry with a reason. This
creates a new entry with the opposite lines that points to the original, so the history shows
both.

**Why this priority**: The product's value is bank-grade proof. A ledger that can be silently
edited proves nothing (Constitution I).

**Independent Test**: Post an entry, attempt to update and delete it directly in the data store
(rejected), reverse it through the admin page, and confirm balances return to their prior values
while both entries remain visible.

**Acceptance Scenarios**:

1. **Given** a posted entry, **When** anyone attempts to modify or delete the entry or any of its
   lines directly in the data store, **Then** the attempt is rejected.
2. **Given** a posted entry, **When** an admin reverses it with reason "Posted to wrong tenant",
   **Then** a new entry with mirrored lines is recorded, it references the original, and the
   affected balances return to what they were before the original.
3. **Given** an entry that has already been reversed, **When** an admin tries to reverse it again,
   **Then** the request is rejected. A reversal entry cannot itself be reversed.
4. **Given** someone writes lines directly to the data store, bypassing the application, **When**
   their debits and credits do not balance or there is only one line, **Then** the data store
   rejects the entry.

---

### User Story 3 - Account owners see their own balances and statements (Priority: P2)

A tenant (or landlord or chama member) who owns ledger accounts signs in, opens "My accounts",
sees each account's balance in TZS, and opens a statement listing every posting with date (in
Dar es Salaam time), description, debit or credit, and running balance. They cannot see accounts
that belong to anyone else.

**Why this priority**: Transparency for tenants is the anti-dispute feature that later phases
build on, but it is only useful once US1 entries exist.

**Independent Test**: After US1, sign in as the owning tenant, see the escrow account and
statement; sign in as another tenant and confirm the account is not visible or reachable.

**Acceptance Scenarios**:

1. **Given** a tenant owns account 2100-T1 with one posting, **When** they open "My accounts",
   **Then** they see 2100-T1 with balance TZS 150,000, and the statement shows the posting.
2. **Given** a second tenant, **When** they request account 2100-T1 directly, **Then** it is
   treated as not found.
3. **Given** a tenant, **When** they try to post an entry, create an account, reverse an entry or
   view the trial balance, **Then** the action is refused as forbidden.

---

### User Story 4 - Operator command-line access (Priority: P3)

An operator can create accounts, post adjusting entries and reverse entries from the command
line, for example to seed a demo or to correct data during an incident. These go through the same
rules and audit trail as the admin page.

**Why this priority**: Useful for seeding and operations, but the admin page covers the same
ground for day-to-day use.

**Independent Test**: Create an account and post and reverse an entry using the operator commands;
confirm results and audit records.

**Acceptance Scenarios**:

1. **Given** an operator, **When** they create an account with a code, name, type and optional
   owner phone number, **Then** the account exists and an audit record is written.
2. **Given** accounts exist, **When** the operator posts an entry with lines given as account code,
   side and amount, **Then** it is accepted only if balanced. **When** they reverse it by entry
   number, **Then** a reversal is recorded.

### Edge Cases

- Amounts are whole shillings only. Zero, negative, fractional or non-numeric amounts are rejected.
- An entry with lines on the same account on both sides is allowed if it balances. It is
  pointless but harmless.
- Posting to an unknown or deactivated account is rejected.
- An account cannot be deleted, and its code, type, currency and owner cannot be changed once
  created. Only its name and active flag can change.
- Account codes are unique. Creating a duplicate code is rejected.
- Only TZS is supported. Any other currency is rejected.
- Reason/description is required: 3–200 characters. Reference is required: 1–64 characters.
- Very large amounts (up to 9 quadrillion shillings) are stored exactly, with no rounding.
- Two simultaneous submissions with the same reference result in exactly one entry.
- An entry has at most 50 lines.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: The system MUST support ledger accounts with a unique code, a name, a type (asset,
  liability, equity, income, expense), currency TZS, an optional owning user and an active flag.
- **FR-002**: Every money movement MUST be recorded as a journal entry of 2–50 lines (postings),
  each a debit or credit of a positive whole number of shillings on one account.
- **FR-003**: The data store MUST reject any entry whose total debits differ from total credits or
  that has fewer than two lines, even when written without the application.
- **FR-004**: Journal entries and their lines MUST be append-only. Modification and deletion MUST
  be rejected by the data store.
- **FR-005**: Accounts MUST NOT be deletable, and their code, type, currency and owner MUST NOT be
  changeable after creation.
- **FR-006**: Every entry MUST record its source (manual adjustment or reversal for now), a
  source reference, a description/reason, the actor and a UTC timestamp, and MUST receive a
  sequential human-readable entry number.
- **FR-007**: Posting MUST be idempotent on (source, reference). Replaying an identical request
  returns the original entry. A different request with a used reference is rejected as a
  conflict.
- **FR-008**: Admins MUST be able to reverse an entry with a reason. The reversal mirrors the
  original's lines and references the original. An entry can be reversed at most once, and a
  reversal cannot be reversed.
- **FR-009**: Account balances MUST be computed from postings, positive in the account's normal
  direction (debit for asset and expense; credit for liability, equity and income).
- **FR-010**: Admins MUST be able to view a trial balance showing each account's debit and credit
  totals and overall totals, with an indicator that they are equal.
- **FR-011**: Only platform admins MAY create accounts, post entries, reverse entries, list all
  entries and view the trial balance.
- **FR-012**: Any signed-in user MUST be able to list the accounts they own with balances and view
  each one's statement (postings with timestamp, entry number, description, side, amount and
  running balance). Accounts owned by others MUST be treated as not found.
- **FR-013**: Every response carrying money MUST state the currency, and money MUST be represented
  as whole shillings, never as fractional numbers.
- **FR-014**: Account creation, entry posting and entry reversal MUST each write an audit record
  with actor, action, entity and UTC timestamp. Audit details MUST NOT contain phone numbers.
- **FR-015**: Operators MUST be able to create accounts, post entries and reverse entries via an
  operator command subject to the same rules and auditing.
- **FR-016**: Times MUST be shown in Africa/Dar_es_Salaam time in the web front-end.

### Key Entities

- **Ledger Account**: Where balances accumulate. Attributes: identifier, unique code, name,
  type, currency (TZS), optional owner (user), active flag, creation time.
- **Journal Entry**: One atomic, balanced money movement. Attributes: identifier, sequential entry
  number, posting time (UTC), description/reason, source type, source reference, the entry it
  reverses (if any), actor.
- **Posting**: One line of an entry. Attributes: entry, account, side (debit or credit), positive
  amount in shillings.
- **Trial Balance**: A derived view of per-account debit and credit totals. It is never stored.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: 100% of unbalanced or single-line entries are rejected, including those written
  directly to the data store, verified by automated tests.
- **SC-002**: 100% of attempts to modify or delete posted entries or lines are rejected.
- **SC-003**: After any sequence of postings and reversals, the trial balance shows total debits
  equal to total credits.
- **SC-004**: Replaying a posting request with the same reference 10 times results in exactly one
  entry.
- **SC-005**: An admin can create two accounts and post a balanced entry from the admin page in
  under 3 minutes.
- **SC-006**: 0 cases where a non-admin user can see another user's account or statement,
  verified by automated tests.

## Assumptions

- Owner decisions (2026-12-15): platform admins post manual adjustments in this phase; accounts
  are typed with an optional owner; the phase runs straight through without review pauses.
- Single currency (TZS) for now. The currency column exists so multi-currency is a later change,
  not a redesign.
- A small starter chart of accounts is seeded: "1100 Mobile money clearing" (asset) and "3000
  Opening balances" (equity). Admins create all others, including owner accounts.
- No account editing UI in this phase (renaming and deactivating come with later admin tooling).
  Deactivation is supported in the data model only.
- Balances are computed on demand from postings. No cached projections in this phase.
- Statements are paginated (most recent first). Exports such as PDF and CSV are out of scope.
- Out of scope: payments intake and control numbers (003), rent/escrow splitting and vesting
  (004), missed-payment rules (005), cap tables (006), chama multi-sig (007).
