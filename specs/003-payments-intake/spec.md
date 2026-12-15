# Feature Specification: Payments Intake (Mocked Mobile Money + Control Numbers)

**Feature Branch**: `003-payments-intake`

**Created**: 2026-12-15

**Status**: Draft

**Input**: User description: "Phase 003 – mocked payments intake. Each tenant gets one persistent
control number, the reference they enter when they pay through mobile money. A (mocked) mobile-money
provider notifies the platform of each payment with a signed notification. Every genuine
notification becomes exactly one balanced ledger entry, even if it is delivered many times. A
payment with a known control number is credited to that tenant's receipts account. A payment with
an unknown or inactive control number is still recorded, in an 'Unallocated receipts' suspense
account, and an admin later allocates it to the right tenant. Admins issue control numbers,
review incoming payments and allocate suspense. In development they can also simulate a payment.
Tenants see their control number, how to pay, and their receipts. Splitting receipts into rent
and equity comes in phase 004."

## User Scenarios & Testing *(mandatory)*

### User Story 1 - A tenant's mobile-money payment lands in the ledger (Priority: P1)

An admin issues a control number to a tenant. The tenant pays TZS 250,000 through their
mobile-money app, entering that control number as the reference. The provider notifies the
platform. The platform checks that the notification is genuine, records it, and posts one
balanced ledger entry: the mobile-money clearing account goes up, and so does the tenant's
receipts account. If the provider sends the same notification again, nothing is posted twice.

**Why this priority**: This is the core value proposition. It turns fragmented mobile-money
payments into an auditable ledger trail. Phase 004 (the rent-to-own split) consumes these receipts.

**Independent Test**: Issue a control number for a tenant. Simulate a payment against it. Confirm
that the tenant's receipts balance rises by the paid amount and that the trial balance stays
balanced. Replay the notification and confirm that no second entry appears.

**Acceptance Scenarios**:

1. **Given** a tenant with no control number, **When** an admin issues one, **Then** the tenant has
   exactly one active control number and a receipts account that the tenant owns, with a zero
   balance.
2. **Given** a tenant with control number N, **When** a genuine notification arrives for TZS 250,000
   with reference N, **Then** one entry is posted: debit "1100 Mobile money clearing" 250,000 and
   credit the tenant's receipts account 250,000. The entry refers to the provider's transaction
   reference.
3. **Given** that notification was already processed, **When** the provider delivers it again (once
   or many times), **Then** no new entry is created, and the response tells the provider that it
   was already processed.
4. **Given** a notification whose signature is missing or wrong, **When** it arrives, **Then** it
   is refused, nothing is posted to the ledger, and the attempt is logged without personal data.
5. **Given** a tenant already has an active control number, **When** an admin tries to issue
   another, **Then** the existing number is returned and no second number is created.

---

### User Story 2 - Unmatched payments go to suspense and are allocated by an admin (Priority: P1)

Sometimes a payer types the reference wrong, or uses a number that has been deactivated. The money
has still arrived, so the platform still records it. It goes to an "Unallocated receipts"
suspense account. An admin sees it in the incoming-payments list, works out who paid, and
allocates it to the right tenant. Allocation moves the amount from suspense into that tenant's
receipts account. A receipt can be allocated only once.

**Why this priority**: If unmatched money isn't recorded, the ledger no longer matches the cash
the platform actually holds. That breaks the "bank-grade proof" promise (Constitution I and III).

**Independent Test**: Simulate a payment with an unknown control number. Confirm that it shows as
"in suspense" and that the suspense balance went up. Allocate it to a tenant. Confirm that suspense
goes back to zero, the tenant's balance goes up, and a second allocation is refused.

**Acceptance Scenarios**:

1. **Given** no tenant holds control number X, **When** a genuine notification for TZS 80,000 with
   reference X arrives, **Then** one entry is posted: debit 1100 for 80,000 and credit "2900
   Unallocated receipts" for 80,000. The payment's status is "in suspense".
2. **Given** a payment in suspense, **When** an admin allocates it to tenant T with a note,
   **Then** one entry is posted: debit 2900 for 80,000 and credit T's receipts account for 80,000.
   The payment's status becomes "allocated", and the entry records who allocated it and why.
3. **Given** an allocated payment, **When** an admin tries to allocate it again, including two
   attempts at the same moment, **Then** only one allocation succeeds and the other is refused.
4. **Given** a payment that was matched directly to a tenant, **When** an admin tries to allocate
   it, **Then** the request is refused, because it isn't in suspense.
5. **Given** tenant T has no control number or receipts account, **When** an admin allocates a
   suspense payment to T, **Then** T's receipts account is created and credited. Allocation does
   not issue a control number.

---

### User Story 3 - Tenant sees how to pay and their receipts (Priority: P2)

A tenant signs in and opens "Payments". They see their control number in large type, step-by-step
"how to pay" instructions, and a list of their recent receipts: date in Dar es Salaam time,
amount in TZS, and provider reference. If no number has been issued yet, they are told to contact
the platform.

**Why this priority**: Tenants need the number in order to pay correctly, and seeing their receipts
builds trust. But US1 and US2 can be demoed without this page.

**Independent Test**: As a tenant with a control number and one receipt, open Payments and check
the number, the instructions and the receipt. As a tenant without one, check that the "not issued"
message appears.

**Acceptance Scenarios**:

1. **Given** tenant T has control number N and one receipt of TZS 250,000, **When** T opens
   Payments, **Then** T sees N, the payment steps and the receipt.
2. **Given** a tenant without a control number, **When** they open Payments, **Then** they see a
   "not issued yet" message and no number.
3. **Given** a receipt in suspense that has not yet been allocated to anyone, **When** any tenant
   opens Payments, **Then** they don't see it. After it is allocated to T, it appears for T only.
4. **Given** any tenant, **When** they try to view incoming payments, allocate, simulate or issue
   control numbers, **Then** they are refused as forbidden.

---

### User Story 4 - Admin payments desk and simulator (Priority: P2)

An admin opens the payments desk. From there they can:
- issue a control number to a tenant, looked up by phone number
- list incoming payments, filtered by status (all, matched, in suspense, allocated)
- allocate a suspense payment
- in development only, simulate a payment by entering a control number and an amount

The simulator goes through exactly the same path as a real provider notification, signature check
included.

**Why this priority**: This makes the phase demoable end to end without a real provider. The same
work is also available via the operator commands (US5).

**Independent Test**: From the desk, issue a control number to a tenant. Simulate one matched and
one unmatched payment. Filter by "in suspense" and allocate the unmatched one. Check the trial
balance.

**Acceptance Scenarios**:

1. **Given** the desk, **When** the admin simulates TZS 250,000 against tenant T's number, **Then**
   a matched payment appears in the list and T's balance rises.
2. **Given** the platform runs in a production configuration, **When** anyone tries to simulate a
   payment, **Then** the simulator is unavailable.
3. **Given** the admin enters a phone number that doesn't belong to any tenant, **When** they issue a
   control number, **Then** they get a clear error and nothing is created.

---

### User Story 5 - Operator commands (Priority: P3)

An operator can issue a control number to a tenant by phone number, and can simulate a payment
from the command line, for example to seed a demo. Both use the same rules and audit trail as the
admin desk.

**Why this priority**: This is convenient for seeding and operations, but the desk covers the same
ground.

**Independent Test**: Use the commands to issue a control number and simulate a payment, then
check the balance and the audit records.

**Acceptance Scenarios**:

1. **Given** a tenant's phone number, **When** the operator issues a control number, **Then** the
   command prints the number, never the phone number, and an audit record is written.
2. **Given** a control number, **When** the operator simulates a payment, **Then** it is processed
   exactly like a provider notification, and the command prints the outcome and the entry number.

### Edge Cases

- Amount is zero, negative, fractional, non-numeric, or in a currency other than TZS: the
  notification fails validation. It is recorded as rejected and nothing is posted. Even if
  re-sent, it posts nothing and the response is the same.
- The same provider transaction reference arrives again with a different amount or control number:
  the original outcome stands. The mismatch is flagged in the response and in the audit trail, and
  nothing new is posted.
- Two identical notifications arrive at the same time: exactly one entry is posted.
- Control number formatting: spaces, dashes and surrounding whitespace are ignored when matching. A
  number that fails the check digit cannot belong to anyone, so the payment goes to suspense.
- A control number that has been deactivated still exists, but payments against it go to suspense.
  Deactivating and reissuing numbers is a data-model capability only in this phase, with no UI.
- Only users with the tenant role can be issued control numbers or receive allocations.
- The payer's phone number is masked (for example `+255 7•• ••• 123`) before it is stored, and is
  never written to logs or audit details.
- A notification for a payment made in the past is posted with its arrival time. The provider's
  payment time is kept alongside for reference.
- Very large amounts (up to 9 quadrillion shillings) are handled exactly.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: The system MUST let an admin or operator issue a control number to a user with the
  tenant role. Each tenant has at most one active control number at a time. Issuing again returns
  the existing active number.
- **FR-002**: Control numbers MUST be unique, purely numeric, a fixed 12 digits, and end with a
  check digit, so that most mistyped numbers can be detected.
- **FR-003**: Issuing a control number MUST make sure the tenant has a receipts account (a liability
  the tenant owns). If they don't have one, it is created.
- **FR-004**: The system MUST accept payment notifications from the mobile-money provider only
  through a provider adapter that verifies the notification's signature against a shared secret.
  Notifications that fail verification MUST be refused and MUST NOT affect the ledger.
- **FR-005**: The provider's notification format MUST be translated by the adapter into a
  provider-independent payment record: provider, provider transaction reference, control number,
  amount, currency, masked payer number and payment time. Nothing past the adapter depends on
  the provider's format.
- **FR-006**: Every notification that passes the signature check MUST be stored permanently as a
  payment event, keyed by (provider, provider transaction reference). Payment events MUST NOT be
  modifiable or deletable.
- **FR-007**: Processing MUST be idempotent on (provider, provider transaction reference). A
  repeated notification returns the original outcome and posts nothing.
- **FR-008**: A valid payment whose control number belongs to an active control number MUST post
  exactly one entry: debit "1100 Mobile money clearing" and credit that tenant's receipts account,
  for the full amount.
- **FR-009**: A valid payment whose control number is unknown, malformed or inactive MUST post
  exactly one entry: debit 1100 and credit "2900 Unallocated receipts", for the full amount.
- **FR-010**: A notification that fails validation (amount or currency) after passing the signature
  check MUST be recorded as rejected, with a reason, and MUST NOT post an entry.
- **FR-011**: Admins MUST be able to allocate a suspense payment to a tenant with a note (3–200
  characters). This posts one entry: debit 2900 and credit the tenant's receipts account. Each
  suspense payment can be allocated at most once, and only suspense payments can be allocated.
- **FR-012**: Each payment MUST show a status: matched, in suspense, allocated or rejected. Status
  is derived from recorded facts, never edited in place.
- **FR-013**: Every ledger entry from this feature MUST record its source (mobile-money receipt or
  suspense allocation), a reference that traces back to the provider transaction, and the actor
  (system for receipts; the admin or operator for allocations).
- **FR-014**: Admins MUST be able to list payment events, newest first, filtered by status and
  paginated, and see each event's amount, control number as received, status, entry number and
  times.
- **FR-015**: A tenant MUST be able to see their own control number and the receipts credited to
  their receipts account, and nobody else's.
- **FR-016**: In non-production configurations, admins and operators MUST be able to simulate a
  payment. The simulation produces a correctly signed notification and processes it through
  the same path as a real one. In production configurations the simulator MUST be unavailable.
- **FR-017**: Issuing a control number, processing a payment (posted, suspense, rejected or
  duplicate-mismatch) and allocating suspense MUST each write an audit record. Audit records and
  logs MUST NOT contain phone numbers.
- **FR-018**: Money in every response MUST be whole shillings with the currency stated. Times are
  stored in UTC and shown in Africa/Dar_es_Salaam time in the web front end.

### Key Entities

- **Control Number**: The persistent payment reference a tenant uses. Attributes: the 12-digit
  number, the tenant, the tenant's receipts account, active flag and issue time.
- **Payment Event**: One verified notification from the provider. Attributes: provider, provider
  transaction reference, control number as received, amount and currency, masked payer number,
  provider payment time, arrival time, outcome (matched, suspense or rejected, plus a reason),
  the resulting ledger entry, and a fingerprint of the original payload.
- **Suspense Allocation**: The one-time assignment of a suspense payment to a tenant. Attributes:
  payment event, tenant, note, ledger entry, actor and time.
- **Receipts Account** (from 002): A liability ledger account owned by the tenant that holds
  credited payments. Phase 004 will split it into rent and equity.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: Delivering the same notification 10 times results in exactly one ledger entry, as
  verified by automated tests.
- **SC-002**: 100% of notifications with a missing or invalid signature are refused with no
  ledger effect.
- **SC-003**: 100% of valid payments are recorded in the ledger, either credited to a tenant or
  held in suspense. No received money goes unrecorded.
- **SC-004**: After any sequence of payments and allocations, the trial balance stays balanced,
  and the clearing balance equals the total of all valid payments received.
- **SC-005**: An admin can issue a control number, simulate a payment and see it on the tenant's
  balance in under 2 minutes.
- **SC-006**: A suspense payment is allocated at most once, even under concurrent attempts.
- **SC-007**: 0 phone numbers appear in audit records or application logs produced by this
  feature, as verified by automated tests.

## Assumptions

- Owner decisions (2026-12-15):
  - one persistent control number per tenant
  - unmatched payments post to an "Unallocated receipts" suspense account and are allocated by
    admins
  - review pauses after the spec, after the plan and tasks, and after implementation
- A single mocked mobile-money provider ("mock"). Real providers (Selcom, AzamPay, ClickPesa) and
  GePG bill-bound numbers are out of scope until phase 011+. The adapter boundary is designed so
  they can be added without changing domain logic.
- The full receipt is credited to the tenant's receipts account. Splitting into operating rent and
  equity escrow, and any linkage to agreements or properties, comes in phase 004.
- Seeded starter account: "2900 Unallocated receipts" (liability), alongside 1100 and 3000 from
  phase 002.
- Mobile-money clearing (1100) is not settled against a bank account in this phase. Settlement
  and reconciliation come later.
- Wrongly allocated suspense payments are corrected with the existing ledger reversal from phase
  002. This phase adds no "unallocate" action.
- Refunds, chargebacks, partial payments against bills, payment reminders and SMS notifications
  are out of scope.
- The simulator is enabled by an environment setting that defaults to on in development and must
  be off in production.
