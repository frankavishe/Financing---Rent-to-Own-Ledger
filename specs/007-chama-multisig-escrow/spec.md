# Feature Specification: Chama Multi-Signature Escrow

**Feature Branch**: `007-chama-multisig-escrow`

**Created**: 2026-12-16

**Status**: Draft

**Input**: User description: "Chama multi-signature escrow (phase 007). Group land-pooling wallets for
chamas/cooperatives buying bulk acreage (Kigamboni, Kibaha, Bagamoyo). (1) Creating a Chama: a
name, a set of Chama admins (users with the existing chama_admin role) and a quorum of M-of-N
admins. Admins manage membership (members are chama_member users). (2) Deposits: each member gets
one persistent control number for each Chama. The existing mocked mobile-money intake (phase 003)
sends a matching signed notification to that Chama's escrow account in the double-entry ledger,
attributed to the member. Repeated notifications stay idempotent, and unmatched deposits go to
suspense as in 003. (3) Payee registry: land sellers and surveyors that a platform_admin marks as
verified. Only verified payees can receive funds. (4) Disbursement requests: an admin creates a
request with an amount up to the available balance, a verified payee and a purpose. Each admin
approves or rejects with a 6-digit OTP from a mocked SMS provider (visible in dev, never logged).
When the quorum of approvals is reached, one balanced ledger entry moves the funds from escrow to
payout. Requests can be rejected or expire. Whether the requester may approve their own request is
a clarification point. (5) Every approval, rejection and disbursement goes into the audit log.
Members see the pool balance, their own contributions and the history of disbursements. Out of
scope: subdivision calculator and legal vault (phase 008), and real bank, OTP or mobile-money APIs
(011+)."

## Clarifications

### Session 2026-12-16

- Q: May the requester's own approval count toward the quorum? → A: No (option A). Quorum
  approvals come only from Chama admins other than the requester. The requester cannot approve or
  reject their own request, gets no one-time code for it, and may only cancel it. As a result a
  Chama needs at least quorum + 1 admins. Counting the requester's approval, explicitly or
  automatically, was rejected.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - A platform admin sets up a Chama with its admins and quorum (Priority: P1)

A cooperative in Kibaha wants to pool money for 20 acres. A platform admin creates the Chama
"Kibaha Land Group" and names three of its leaders, each holding the chama_admin role, as Chama
admins. The quorum is 2 of 3: any money leaving the pool needs two of the three admins to approve.
The Chama admins then add members: people holding the chama_member role (or an admin who also
contributes). Each member receives their own control number for this Chama.

**Why this priority**: Nothing else works without a Chama, its admins, its quorum and its members.
The quorum is what members rely on to trust that no single person can move the money.

**Independent Test**: Create a Chama with 3 admins and quorum 2. Add two members. Confirm the Chama
has a zero-balance escrow pool, each member has exactly one active control number for it, and the
setup appears in the audit log.

**Acceptance Scenarios**:

1. **Given** three users with the chama_admin role, **When** a platform admin creates a Chama naming
   them as admins with quorum 2, **Then** the Chama exists with a zero pool balance, 3 admins and a
   quorum of 2-of-3, and the creation is audited.
2. **Given** a quorum lower than 2, or higher than the number of admins minus 1 (the requester never
   counts), **When** a platform admin tries to create the Chama, **Then** it is refused with a clear
   message and nothing is created. For example, 2 admins with quorum 2 is refused.
3. **Given** a user without the chama_admin role, **When** someone tries to name them a Chama admin,
   **Then** it is refused.
4. **Given** an existing Chama, **When** one of its admins adds a chama_member user as a member,
   **Then** that member gets one persistent control number for this Chama, and the addition is
   audited.
5. **Given** a member already belongs to the Chama, **When** an admin adds them again, **Then** it is
   refused and they still have exactly one control number for it.
6. **Given** a user who is not an admin of this Chama (a member, an admin of another Chama, a
   tenant), **When** they try to add or remove members, **Then** it is refused.
7. **Given** a Chama with 3 admins and quorum 2, **When** a platform admin tries to remove an admin,
   **Then** it is refused, because with 2 admins the other admins could never reach the quorum of 2
   on each other's requests. Adding another admin first is allowed. Every admin and quorum change is
   audited.

---

### User Story 2 - Members deposit into the pool with their control number (Priority: P1)

Mwajuma, a member, pays TZS 500,000 through her mobile-money app, entering her control number for
"Kibaha Land Group" as the reference. The provider notifies the platform. The money lands in the
Chama's escrow pool and is credited to Mwajuma as her contribution. If the provider sends the same
notification again, nothing changes. A payment whose reference matches no active control number
goes to suspense, where an operator can later allocate it to the right member's contribution, as in
phase 003.

**Why this priority**: A pool without deposits has nothing to protect. Attributing each deposit to
its member is the foundation for the subdivision allocation in phase 008.

**Independent Test**: Simulate a payment against a member's Chama control number. Confirm the pool
balance and the member's contribution both rise by the amount, and that resending the same
notification changes nothing.

**Acceptance Scenarios**:

1. **Given** Mwajuma's control number for Chama K, **When** a genuine notification for TZS 500,000
   arrives, **Then** exactly one balanced ledger entry credits Chama K's escrow pool, attributed to
   Mwajuma, and her contribution to Chama K becomes 500,000.
2. **Given** that notification was already processed, **When** the same notification arrives again,
   **Then** no new entry is created and the balances are unchanged.
3. **Given** a notification whose signature is invalid, **When** it arrives, **Then** it is refused
   and nothing is recorded.
4. **Given** a reference that matches no active control number, **When** a genuine notification
   arrives, **Then** it is recorded in suspense, as in phase 003, and an operator can allocate it to
   a member of a Chama, which moves it into that Chama's pool as that member's contribution.
5. **Given** a member who belongs to two Chamas, **When** they pay with the control number of one,
   **Then** only that Chama's pool and their contribution to it change.

---

### User Story 3 - Admins approve a disbursement to a verified payee by quorum (Priority: P1)

The group agrees to pay the land seller a TZS 8,000,000 deposit. Chama admin Baraka creates a
disbursement request for 8,000,000 to the verified seller "Mzee Salum Land Sales", purpose "Deposit
on 20 acres, Kibaha". Each of the other admins asks for a 6-digit one-time code, sent by SMS (mocked). Admin Rehema
approves, confirming with her code. Admin Juma approves with his. With 2-of-3 approvals the quorum
is reached: the pool pays out 8,000,000 to the seller in one balanced ledger entry, and the request
is marked executed.

**Why this priority**: This is the core promise of the module. Money leaves the pool only for a
verified recipient and only when enough admins agree.

**Independent Test**: With a funded pool of 10,000,000 and a 2-of-3 Chama, create a request for
8,000,000 to a verified payee. Approve it with two admins' OTPs. Confirm exactly one payout entry,
a pool balance of 2,000,000, an "executed" request, and audit records for every step.

**Acceptance Scenarios**:

1. **Given** a pool with 10,000,000 available, **When** an admin requests 8,000,000 to a verified
   payee with a purpose, **Then** a pending request is created, 8,000,000 is reserved so the
   available balance shows 2,000,000, and the pool balance itself is still 10,000,000.
2. **Given** a pending request, **When** an admin approves and enters the correct, unexpired OTP
   issued to them for that request, **Then** their approval is recorded and audited.
3. **Given** a pending request, **When** an admin enters a wrong or expired code, **Then** the
   approval is refused, nothing is recorded as approved, and the failed attempt is audited.
4. **Given** quorum 2 and one approval so far, **When** a second, different admin approves with a
   valid OTP, **Then** exactly one balanced ledger entry moves 8,000,000 from the Chama's escrow pool
   to the payout for that payee, the request becomes "executed", and the execution is audited.
5. **Given** an admin has already approved a request, **When** they approve it again, **Then** it
   does not count twice.
6. **Given** a request for more than the available balance (pool balance minus other pending
   requests), **When** an admin submits it, **Then** it is refused with a clear message.
7. **Given** a payee that is unverified, or whose verification was revoked, **When** an admin
   creates a request to them, **Then** it is refused. If verification is revoked while a request is
   pending, the request cannot execute and is cancelled.
8. **Given** a member who is not an admin, or an admin of a different Chama, **When** they try to
   create or approve a request, **Then** it is refused.
9. **Given** an admin who created the request, **When** they try to approve it, **Then** it is
   refused with a clear message ("You created this request; other admins must approve it"), and no
   one-time code was issued to them for it.

---

### User Story 4 - Rejected and expired requests release the reserved funds (Priority: P2)

Admin Juma doubts the surveyor's invoice and rejects the request with a reason, confirming with his
OTP. Once enough admins have rejected that the quorum can no longer be reached, the request is
closed as "rejected", and its reserved amount becomes available again. In a 2-of-3 Chama only the
two admins other than the requester can approve, so Juma's single rejection already closes it. A
request that nobody acts on expires after 7 days and is also released.

**Why this priority**: Without rejection and expiry, stalled requests would lock up the pool. It
depends on User Story 3.

**Independent Test**: In a 2-of-3 Chama, create a request and have one non-requesting admin reject
it. Confirm
the request is "rejected", no ledger entry was created, and the available balance is restored. Let
another request pass its expiry and confirm the same.

**Acceptance Scenarios**:

1. **Given** a pending request in a 2-of-3 Chama, **When** one admin other than the requester
   rejects it with a valid OTP and a reason, **Then** the quorum can no longer be reached, the
   request becomes "rejected", no money moves, the reserve is released, and the rejection is
   audited with its reason.
2. **Given** a pending request in a 2-of-4 Chama, **When** one admin rejects it, **Then** it stays
   pending (two admins other than the requester can still approve). **When** a second admin rejects
   it, **Then** it becomes "rejected".
3. **Given** a pending request older than 7 days without reaching quorum, **When** it is next read
   or the expiry check runs, **Then** it is "expired", no money moves, and the reserve is released.
4. **Given** a rejected, expired, cancelled or executed request, **When** an admin tries to approve
   or reject it, **Then** it is refused.
5. **Given** a pending request, **When** the admin who created it cancels it, **Then** it becomes
   "cancelled" and the reserve is released.

---

### User Story 5 - A platform admin maintains the verified payee registry (Priority: P2)

Before money can go to a land seller or surveyor, a platform admin records them in the payee
registry with their name, type (land seller or surveyor), and the payout destination (a mobile
money number or bank account, mocked), and marks them verified after checking their documents
offline. A platform admin can also revoke verification.

**Why this priority**: The "verified payee" rule is the second safeguard after the quorum. It can be
seeded for the first demo, so it ranks after the approval flow.

**Independent Test**: Add a surveyor, try a request to them (refused while unverified), verify them,
and try again (allowed).

**Acceptance Scenarios**:

1. **Given** a platform admin, **When** they add a payee with a name, type and payout destination,
   **Then** the payee exists as "unverified", and the action is audited.
2. **Given** an unverified payee, **When** a platform admin marks them verified, **Then** Chama admins
   can choose them for disbursement requests.
3. **Given** a user who is not a platform admin, including Chama admins, **When** they try to add,
   verify or revoke a payee, **Then** it is refused.
4. **Given** a payee's payout destination, **When** it is shown to Chama admins, **Then** only a
   masked form is shown (for example, the last 3 digits), and it never appears in logs.

---

### User Story 6 - Members see the pool, their contributions and the disbursement history (Priority: P2)

Mwajuma opens her Chama page. She sees the pool balance, the amount reserved by pending requests,
her own total contribution and deposit history, and every disbursement request with its payee,
amount, purpose, status and how many approvals it has (for example, "1 of 2"). Chama admins also
see each member's total contribution.

**Why this priority**: Transparency is what lets members trust the group. It reads data the earlier
stories produce.

**Independent Test**: With deposits from two members and one executed and one pending request,
confirm each member sees the pool figures, only their own deposit history, and the full request
history. Confirm admins see every member's total.

**Acceptance Scenarios**:

1. **Given** a member of Chama K, **When** they open Chama K, **Then** they see the pool balance, the
   reserved amount, the available amount, their own contribution total and deposits, and all of the
   Chama's disbursement requests with status and approval count, in TZS.
2. **Given** a member, **When** they view the Chama, **Then** they do not see other members' deposit
   histories or any phone numbers. Admins see each member's name and contribution total, without
   phone numbers.
3. **Given** a user who does not belong to Chama K, **When** they try to view it, **Then** it is
   refused.
4. **Given** the pool figures, **When** they are compared with the ledger, **Then** the pool balance
   equals the escrow account's ledger balance and the sum of member contributions minus executed
   disbursements.

---

### Edge Cases

- A member is removed from the Chama: their past contributions stay in the pool and remain credited
  to them. Their control number is deactivated, so later payments with it go to suspense.
- An admin who is removed from the Chama no longer counts toward approvals. Approvals
  they already gave on a pending request no longer count, and the request is re-evaluated against
  the quorum. If the remaining admins other than the requester can no longer reach the quorum, the
  request is cancelled and its reserve released. If the requester leaves, their pending requests
  are cancelled.
- Two admins approve at the same moment and both are the deciding approval: the payout happens
  exactly once.
- Two requests are created at the same moment that together exceed the available balance: only the
  first one that fits is accepted.
- An OTP is reused for a second request or by another admin: it is refused. Each code belongs to one
  admin and one request, is valid for 5 minutes, and is spent after one successful use. After 5
  wrong attempts on a request, that admin's code is locked and a new one must be requested.
- A deposit arrives while a request is pending: the available balance rises, and nothing else
  changes.
- An amount of zero, a negative amount, or a non-integer TZS amount is refused.
- The Chama's pool must never go below zero, whatever the order of events.

## Requirements *(mandatory)*

### Functional Requirements

**Chama setup and membership**

- **FR-001**: Platform admins MUST be able to create a Chama with a name, at least 3 Chama admins
  (each holding the chama_admin role) and a quorum M where 2 ≤ M ≤ number of admins − 1, so the
  admins other than any requester can always reach the quorum.
- **FR-002**: Platform admins MUST be able to add or remove Chama admins and change the quorum, but
  never in a way that breaks 2 ≤ M ≤ number of admins − 1.
- **FR-003**: A Chama's admins MUST be able to add and remove members. A member is a user with the
  chama_member or chama_admin role. Each member MUST be a member at most once.
- **FR-004**: Every Chama MUST have its own escrow pool account in the ledger, created with the
  Chama, starting at zero.

**Deposits**

- **FR-005**: Each member MUST have exactly one active control number for each Chama they belong to,
  issued when they join and deactivated when they leave.
- **FR-006**: A genuine payment notification referencing an active Chama control number MUST produce
  exactly one balanced ledger entry crediting that Chama's escrow pool, attributed to that member,
  with the notification as its source.
- **FR-007**: Processing MUST be idempotent on the provider's transaction reference. Notifications
  with invalid signatures MUST be refused.
- **FR-008**: Notifications referencing no active control number MUST go to the existing suspense
  account. Operators (platform admins in the app, or the operator CLI) MUST be able to allocate them to a member of a Chama, which moves the amount
  into that Chama's pool as that member's contribution.

**Payee registry**

- **FR-009**: Platform admins MUST be able to add payees (name, type: land seller or surveyor, payout
  destination) and to mark them verified or revoke verification. Only platform admins can do this.
- **FR-010**: Payout destinations MUST be shown only in masked form outside the platform admin
  screens and MUST never appear in logs.

**Disbursement requests and approvals**

- **FR-011**: A Chama admin MUST be able to create a disbursement request with a whole TZS amount
  greater than zero, a verified payee and a purpose (required text).
- **FR-012**: A request's amount MUST NOT exceed the Chama's available balance, defined as the pool
  balance minus the amounts of all pending requests. Pending requests reserve their amount.
- **FR-013**: The system MUST issue each Chama admin other than the requester a 6-digit one-time code per request on demand (when the admin
  chooses to approve or reject), through the (mocked) SMS channel. A code is valid for 5 minutes, works only for that admin and that request,
  is spent after one successful use, and locks after 5 wrong attempts. Codes MUST never appear in
  logs; in development the mock SMS outbox shows them.
- **FR-014**: An admin of the Chama MUST be able to approve or reject a pending request by entering a
  valid code. A rejection MUST include a reason. Each admin's decision counts at most once.
- **FR-015**: The requester MUST NOT approve or reject their own request. Quorum approvals come only
  from other admins of the Chama. The requester may cancel the request (FR-017).
- **FR-016**: When the number of approvals reaches the quorum, the system MUST, exactly once and in
  the same step, post one balanced ledger entry moving the amount from the Chama's escrow pool to
  the payout for that payee, and mark the request "executed". The entry references the request.
- **FR-017**: When the admins other than the requester who have not rejected a request are fewer
  than the quorum, so the quorum can no longer be reached, the request MUST become "rejected". A request still pending 7 days after creation MUST become
  "expired". The requester MUST be able to cancel their own pending request. In all three cases no
  money moves and the reserve is released.
- **FR-018**: A request MUST NOT execute if its payee is no longer verified, or if the payout would
  take the pool below zero. If the payee's verification is revoked, its pending requests MUST be
  cancelled.

**Visibility and audit**

- **FR-019**: Members MUST see their Chama's pool balance, reserved and available amounts, their own
  contribution total and deposits, and the full list of requests with payee name, amount, purpose,
  status, approvals versus quorum and dates.
- **FR-020**: Chama admins MUST additionally see each member's contribution total. No one but the
  member sees that member's deposit history. Phone numbers MUST not appear in any of these views.
- **FR-021**: Users who do not belong to a Chama MUST NOT see it, except platform admins.
- **FR-022**: Chama creation and changes, member and admin changes, quorum changes, payee changes,
  request creation, each approval, rejection and failed code attempt, cancellation, expiry and
  execution MUST be written to the audit log with actor, time and the affected Chama or request.
  Phone numbers and codes MUST never appear in the audit log.
- **FR-023**: All derived figures (pool balance, member contributions, total disbursed) MUST be
  computable from the ledger.
- **FR-024**: Operators MUST have command-line commands to create a Chama, add a payee, simulate a deposit and list
  requests, consistent with earlier phases.

### Key Entities

- **Chama**: a land-pooling group. Name, quorum, status, its escrow pool account, its admins and
  members.
- **Chama admin**: a user with the chama_admin role who can create, approve and reject the Chama's
  disbursement requests (never their own) and manage its members.
- **Chama member**: a user in the Chama with their own control number for it. Their contribution
  total is the sum of their deposits into its pool.
- **Payee**: a land seller or surveyor with a name, type, masked payout destination and verification
  status.
- **Disbursement request**: an amount, payee, purpose, requester, status (pending, executed,
  rejected, expired, cancelled), creation and expiry times, and the resulting ledger entry once
  executed.
- **Approval decision**: one admin's approve or reject on one request, with time and, for a
  rejection, a reason.
- **One-time code**: a short-lived 6-digit code for one admin and one request, stored so that it
  cannot be read back.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: 100% of attempts to move money out of a pool without a quorum of valid approvals, or to
  an unverified payee, are refused in testing, and no such attempt creates a ledger entry.
- **SC-002**: A deposit shows in the pool and in the member's contribution within 5 seconds of the
  notification, and replaying the same notification 10 times changes nothing.
- **SC-003**: Every request that reaches its quorum produces exactly one payout, including when
  admins approve at the same moment.
- **SC-004**: For every Chama, the pool balance shown equals the ledger balance and equals
  contributions minus executed disbursements, to the shilling.
- **SC-005**: An admin can create a request in under 1 minute, and another admin can approve it with
  a code in under 1 minute.
- **SC-006**: No phone number, payout destination or one-time code appears in any log, audit record
  or other user's view.

## Assumptions

- Platform admins (operators) create Chamas and grant the chama_admin role, as elevated roles are
  granted only by operators since phase 001. Chama admins manage members.
- A quorum of at least 2 is required, because a 1-of-N "multi-signature" would let a single person
  move funds. Because requesters cannot approve their own requests (Clarifications), a Chama needs
  at least quorum + 1 admins, so at least 3.
- Pending requests expire after 7 days; codes expire after 5 minutes and lock after 5 wrong
  attempts. These are defaults and can be tuned later.
- Payouts are recorded in the ledger as moving from the Chama's escrow pool to a payout (clearing)
  account for the payee. Actually sending money through a bank or mobile-money API is mocked and
  comes in phase 011+.
- The one-time-code SMS provider is a mock behind an adapter. In development its outbox shows the
  codes; real SMS comes in phase 011+.
- Members' contribution totals are shown as amounts. Converting them into shares of land is phase 008.
- Deposit intake reuses the signed mocked notifications, idempotency and suspense of phase 003.
- Removing a member does not refund their contribution in this phase. Refunds and exits are deferred.
- Money is whole TZS, and times are stored in UTC and shown in Africa/Dar_es_Salaam time.
- Revoking a user's global role does not exist yet. A Chama admin's status changes only through
  removal from the Chama.
