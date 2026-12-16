# Feature Specification: Missed-Payment Rules

**Feature Branch**: `005-missed-payment-rules`

**Created**: 2026-12-16

**Status**: Draft

**Input**: User description: "Phase 005 – missed-payment rules for rent-to-own agreements. Each
agreement gets a grace period (7 days by default). Rent still unpaid when the grace period ends
makes the month late and earns a one-off late fee: a percentage of the rent still unpaid for that
month. The fee is owed to the landlord and is covered before rent when a payment is split.
Agreements move through current → late → in default. When an agreement is in default, an admin
decides whether to convert it to a standard lease or forfeit it. Nothing happens automatically.
On conversion or forfeiture, arrears and fees are paid to the landlord out of the equity escrow,
and the rest becomes credit owed back to the tenant."

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Late months and agreement status (Priority: P1)

A tenant's rent of TZS 200,000 falls due on the 5th. The agreement has a 7-day grace period, so
the tenant has until the end of the 12th (Dar es Salaam time) to cover that month. If the month is
still not fully covered after that, it is **late**. Everyone looking at the agreement sees one
status:
- **current**: no late months
- **late**: one or more late months
- **in default**: the number of late months has reached the agreement's default threshold
  (3 by default)

**Why this priority**: Every other part of this phase (fees, views and ending an agreement) depends
on one shared, deterministic answer to "is this tenant behind, and by how much?".

**Independent Test**: Create an agreement with a 7-day grace period that started in the past. Pay
nothing. Confirm that the status is "current" up to the end of the grace day, "late" from the next
day, and "in default" once three months are late. Pay off all arrears and confirm that the status
is "current" again.

**Acceptance Scenarios**:

1. **Given** rent due on 5 March, a 7-day grace period and nothing paid, **When** the status is
   checked on 12 March, **Then** it is "current". **When** it is checked on 13 March, **Then** it
   is "late", with 1 late month and 1 day late.
2. **Given** rent due on 5 March, **When** TZS 200,000 is credited on 10 March, **Then** March is
   never late.
3. **Given** a default threshold of 3 and rent unpaid for January, February and March, all past
   their grace periods, **When** the status is checked, **Then** it is "in default".
4. **Given** an agreement that is late or in default, **When** enough is paid to cover every late
   month, **Then** the status is "current" again. A status is never stored. It is always worked
   out from the agreement's terms, the ledger and the date.
5. **Given** a grace period of 0 days, **When** rent due on the 5th is unpaid at the end of the
   5th, **Then** the month is late from the 6th.

---

### User Story 2 - Late fees are charged once per late month (Priority: P1)

The agreement carries a late fee percentage (5% by default). The first time a month is found to
be late, a fee is charged for it. The fee is the percentage of the rent that was still unpaid for
that month when its grace period ended, rounded down to whole shillings. The fee is owed to the
landlord. It is charged once per month, however long the month stays late and however many times
lateness is checked.

**Why this priority**: The fee is the main consequence of paying late and must be exact and
charged only once. Otherwise tenants and landlords will dispute it.

**Independent Test**: With rent of TZS 200,000 and a 5% fee, credit TZS 50,000 for the month
before the grace period ends. After the grace period ends, run the lateness check several times.
Confirm that one fee of TZS 7,500 (5% of the 150,000 still unpaid) exists for that month.

**Acceptance Scenarios**:

1. **Given** rent of TZS 200,000, a 5% fee and nothing paid for March, **When** March becomes
   late, **Then** a fee of TZS 10,000 is charged for March.
2. **Given** TZS 150,000 still unpaid for March when its grace period ended, **When** the fee is
   charged, **Then** it is TZS 7,500. A payment that arrives after the grace period ended does
   not lower the fee, even if lateness is only checked later.
3. **Given** a fee was already charged for March, **When** lateness is checked again (by the daily
   run, an admin, or a payment), **Then** no second March fee is charged.
4. **Given** a fee rate of 0%, or a percentage that rounds down to 0 shillings, **When** a month
   becomes late, **Then** no fee is charged, but the month still counts as late.
5. **Given** a fee is charged, **When** anyone looks at the audit trail, **Then** it records the
   agreement, the month, the amount, when it was charged and what triggered the check.

---

### User Story 3 - Payments cover fees first, then rent, then equity (Priority: P1)

When a payment is credited to a tenant with an active agreement, the platform first charges any
fee that has become due by that moment. It then splits the payment:
1. late fees still owed, to the landlord
2. rent still owed, to the landlord (as in phase 004)
3. equity, up to the purchase price
4. anything left stays as unapplied credit

It is still one split entry per payment, posted automatically.

**Why this priority**: Without this, fees would be charged but never collected. The split is where
the money actually moves.

**Independent Test**: With TZS 10,000 in fees owed and TZS 200,000 of rent owed, credit
TZS 300,000. Confirm that one split entry sends 210,000 to the landlord's rent payable and 90,000
to equity escrow, and that the split history shows fee 10,000, rent 200,000 and equity 90,000.

**Acceptance Scenarios**:

1. **Given** fees owed of TZS 10,000 and rent owed of TZS 200,000, **When** TZS 300,000 is
   credited, **Then** the split is fee 10,000, rent 200,000, equity 90,000 and unapplied 0, in one
   balanced entry.
2. **Given** fees owed of TZS 10,000, **When** TZS 6,000 is credited, **Then** all 6,000 pays the
   fee and TZS 4,000 of fees is still owed. Rent owed is unchanged.
3. **Given** a month became late yesterday and its fee has not been charged yet, **When** a
   payment is credited today, **Then** the fee is charged first and the same payment covers it.
4. **Given** the "apply unapplied credit" action from phase 004, **When** an admin applies credit,
   **Then** it follows the same fee → rent → equity order.
5. **Given** the same payment notification delivered repeatedly, **When** it is processed,
   **Then** there is still exactly one split and no fee is charged twice.

---

### User Story 4 - Admin converts or forfeits an agreement in default (Priority: P2)

When an agreement is in default, an admin decides what happens next. They can either **convert it
to a standard lease** (the tenant stays but stops building equity) or **forfeit** it (the deal
ends). The admin must give a reason. In both cases the equity escrow is settled in one ledger
entry:
- arrears (rent owed now) and unpaid fees go to the landlord, up to what the escrow holds
- whatever remains goes back to the tenant as unapplied credit

The agreement then ends. Later payments are no longer split, and the tenant can be given a new
agreement.

**Why this priority**: This is the end of the escalation ladder and it carries real money, but it
is used rarely and only by admins. Statuses, fees and splits work without it.

**Independent Test**: Put an agreement into default with TZS 600,000 of rent arrears,
TZS 30,000 of fees and TZS 2,000,000 of equity. Forfeit it. Confirm that one entry moves 630,000
from escrow to the landlord's rent payable and 1,370,000 to the tenant's receipts. Confirm that
escrow is zero, the agreement is no longer active, and the next payment is not split.

**Acceptance Scenarios**:

1. **Given** an agreement in default with equity of TZS 2,000,000, arrears of 600,000 and fees of
   30,000, **When** an admin forfeits it with a reason, **Then** one entry debits escrow
   2,000,000, credits the landlord's rent payable 630,000 and credits the tenant's receipts
   1,370,000.
2. **Given** equity of TZS 400,000 and arrears plus fees of 630,000, **When** the agreement is
   converted, **Then** all 400,000 goes to the landlord and nothing goes back to the tenant. The
   230,000 shortfall is recorded on the ending record but is not collected by this phase.
3. **Given** an agreement that is current or only late (not in default), **When** an admin tries
   to convert or forfeit it, **Then** it is refused with a clear reason.
4. **Given** an agreement that has already ended, **When** an admin tries to end it again, **Then**
   it is refused and nothing is posted.
5. **Given** an equity escrow of zero, **When** the agreement is ended, **Then** no ledger entry
   is posted, but the agreement still ends and the outcome is recorded.
6. **Given** an ended agreement, **When** the tenant later pays, **Then** the payment stays in
   their receipts unsplit, as for a tenant with no agreement.
7. **Given** a landlord or tenant, **When** they try to end an agreement, **Then** they are refused
   as forbidden.
8. **Given** an agreement was ended, **When** anyone looks at the audit trail, **Then** it records
   who ended it, the outcome (converted or forfeited), the reason, and the amounts to the landlord,
   to the tenant and the shortfall.

---

### User Story 5 - Tenants, landlords and admins see where each agreement stands (Priority: P2)

- **Tenant ("My home")**: status, number of late months, days late, rent arrears, fees owed, the
  next due date and its grace deadline, plus the fee portion of each split in their history. An
  ended agreement shows its outcome and the credit returned.
- **Landlord**: for each agreement, status, rent arrears and fees owed, read-only, with tenant
  names only, never phone numbers.
- **Admin**: the agreements list shows status and can be filtered by status. The detail page shows
  the fee history and, when the agreement is in default, the convert or forfeit action. A "check
  lateness now" action charges any fees that are due across all active agreements.
- **Operator command**: does the same lateness check, so it can run daily. It prints counts only,
  never phone numbers.

**Why this priority**: Visibility prevents disputes, but the rules work without the screens.

**Independent Test**: With one current, one late and one in-default agreement, open each view.
Confirm that the statuses and figures match the ledger and the fee records, that the admin filter
returns the right agreements, and that only the in-default one offers convert or forfeit.

**Acceptance Scenarios**:

1. **Given** a late tenant, **When** they open "My home", **Then** they see "Late", the days late,
   arrears, fees owed and the date by which the next rent must be paid to avoid a fee.
2. **Given** a landlord with a late and a current agreement, **When** they view their agreements,
   **Then** each shows its own status, arrears and fees.
3. **Given** the admin list filtered to "in default", **When** it loads, **Then** only agreements
   in default are listed.
4. **Given** the operator command, **When** it runs, **Then** it reports how many agreements were
   checked and how many fees were charged. Running it twice on the same day charges nothing the
   second time.

### Edge Cases

- **Month order**: rent is applied to months oldest first. Month *n* is covered once total rent
  applied reaches *n* × monthly rent. A partly covered month is the oldest uncovered one.
- **Grace deadline**: the end of the day (Dar es Salaam calendar) that falls `grace days` after
  the due date. Due dates keep the phase 004 rule: the start day of each month, clamped to the
  month's last day. A grace period may run into the next month.
- **Fee basis**: the rent unpaid for a month at its grace deadline is worked out from the splits
  posted up to that moment, so it does not depend on when lateness is checked.
- **Lazy checking**: if the daily check did not run, the next payment, apply action or manual
  check charges any missed fees, with the same amounts they would have had on time. Views never
  change anything: they already show fees that are due but not yet charged as owed.
- **Overlapping months**: a new month can come due while an older one is still late. Each month
  has its own deadline and its own fee.
- **Days late**: counted from the grace deadline of the oldest month that is still not covered.
- **Concurrency**: lateness checks and splits for the same agreement run one at a time, so two
  checks never charge the same fee twice, and a fee never escapes a payment being split at the
  same moment.
- **Ending vs payment race**: a payment credited while an agreement is being ended is either split
  before the ending (and included in the settlement) or left unsplit after it, never both.
- **Unapplied credit at ending**: credit already sitting in the tenant's receipts is not used by
  the settlement. Admins can apply it before ending the agreement.
- **Equity full**: an agreement whose equity has reached the purchase price can still be late and
  owe fees. Fees and rent are still covered first.
- **Agreements created before this phase** get the default terms (7 days grace, 5% fee, default
  after 3 late months). Fees are charged only for months whose grace deadline falls on or after
  the day this phase goes live, never retroactively for older ones.
- **Reversed receipts**: as in phase 004, reversing a receipt does not automatically undo its
  split, and fees already charged are not undone either.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: Agreements MUST carry three additional terms, set at creation and not editable
  afterwards:
  - grace period: whole days, 0–28, default 7
  - late fee rate: a percentage from 0.00 to 25.00 with at most 2 decimal places, default 5.00
  - default threshold: whole late months, 1–12, default 3

  Out-of-range values MUST be refused with a clear reason. Existing agreements MUST get the
  defaults.
- **FR-002**: A month MUST be late when its rent is not fully covered by the end of its grace
  deadline. The late months, days late, arrears and status of an agreement MUST be computed from
  its terms, the splits in the ledger and the Dar es Salaam date. They MUST never be stored.
- **FR-003**: The status MUST be one of: current, late, in default (late months ≥ threshold),
  converted or forfeited (ended).
- **FR-004**: The first time a month is found late, exactly one late fee MUST be charged:
  floor(rate × rent unpaid for that month at its grace deadline). No fee is recorded when it
  comes to 0. Fees MUST be unique per agreement and month.
- **FR-005**: Fee charges MUST be append-only records. A fee is an amount owed and MUST NOT be
  posted to the ledger when charged. It moves money only when a split pays it.
- **FR-006**: Fees owed MUST equal fees charged minus fee portions already paid by splits.
- **FR-007**: Lateness MUST be checked, and due fees charged:
  - before every split (payment, suspense allocation or apply)
  - when an admin or operator triggers a check
  - by an operator command intended to run daily

  Every check MUST be idempotent.
- **FR-008**: The split MUST cover fees owed first, then rent owed, then equity up to the price.
  The rest stays unapplied. The fee and rent portions MUST be credited to the landlord's rent
  payable in the same single split entry. The split record MUST keep the fee portion.
  Idempotency and per-agreement serialization from phase 004 MUST still hold.
- **FR-009**: Admins and operators MUST be able to end an agreement that is in default, choosing
  "convert to standard lease" or "forfeit" and giving a reason (3–500 characters). Any other
  status MUST be refused.
- **FR-010**: Ending MUST post at most one balanced entry in the same unit of work as the ending:
  - debit equity escrow for its full balance
  - credit the landlord's rent payable with min(escrow, arrears + fees owed)
  - credit the tenant's receipts with the remainder

  It MUST record the outcome, reason, actor, time, amounts to each party and any shortfall. The
  agreement MUST become inactive, and later payments MUST NOT be split under it.
- **FR-011**: Ending an agreement MUST NOT be possible twice, and MUST NOT be reversible through
  this feature.
- **FR-012**: Tenants MUST see their own agreement's status, late months, days late, arrears, fees
  owed, the next due date and grace deadline, the fee portion of each split, and for an ended
  agreement, its outcome and the credit returned.
- **FR-013**: Landlords MUST see status, arrears and fees owed for their own agreements only,
  read-only, without tenant phone numbers.
- **FR-014**: Admins MUST be able to filter the agreements list by status, see an agreement's fee
  history, trigger a lateness check, and end an agreement in default.
- **FR-015**: An operator command MUST run the lateness check across all active agreements and
  print only counts (agreements checked, fees charged, total fee amount).
- **FR-016**: Each fee charged and each agreement ended MUST write an audit record. Audit records,
  logs and command output MUST NOT contain phone numbers.
- **FR-017**: Money MUST be whole shillings with the currency stated, rates exact decimal text with
  2 places, and dates in Dar es Salaam time, as in phase 004.

### Key Entities

- **Rent-to-Own Agreement** (extended): adds grace days, late fee rate and default threshold, plus
  ending details (outcome, reason, ended by, ended at).
- **Late Fee**: one charge for one late month of one agreement. Attributes: agreement, month (its
  due date), rent unpaid at the grace deadline, rate, amount, what triggered the check, time.
- **Split** (extended): adds the fee portion alongside rent, equity and unapplied.
- **Agreement Ending**: the settlement of an agreement in default. Attributes: outcome, reason,
  actor, time, escrow balance, amount to the landlord, amount returned to the tenant, shortfall,
  and the ledger entry (if any).
- **Agreement Status** (computed, not stored): current, late, in default, converted, forfeited.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: For any sequence of payments and dates, each late month is charged at most one fee,
  and its amount does not depend on when or how often lateness is checked, as verified by tests
  over randomized sequences.
- **SC-002**: For every agreement, fees paid + rent applied + equity + unapplied credit equals the
  total credited and applied, to the shilling. The trial balance stays balanced after any sequence
  of payments, checks and endings.
- **SC-003**: Status boundaries are exact. A month is not late at the last moment of its grace
  deadline and is late one day later, as verified for grace periods of 0, 7 and 28 days, month-end
  start dates and deadlines that cross a month boundary.
- **SC-004**: After an agreement ends, escrow is zero, landlord amount + tenant amount equals the
  escrow balance before ending, and no later payment is split under it.
- **SC-005**: Running the daily check 10 times on the same day charges the same fees as running
  it once.
- **SC-006**: An admin can find the in-default agreements and end one in under 2 minutes.
- **SC-007**: 0 phone numbers appear in audit records, logs, command output or landlord views
  produced by this feature.

## Assumptions

- Owner decisions (2026-12-16):
  - Grace period is per agreement, 7 days by default.
  - The late fee is a percentage of the overdue rent, charged once per late month, owed to the
    landlord and covered before rent.
  - Status ladder current → late → in default. In default, an admin decides between converting to
    a standard lease and forfeiting. Nothing ends automatically.
  - On ending, arrears and fees are paid from escrow to the landlord, and the rest becomes tenant
    credit.
- Proposed defaults for review: grace capped at 28 days, fee rate capped at 25%, default after 3
  late months (range 1–12).
- Fees are paid into the landlord's existing rent payable account rather than a separate fee
  account, which keeps one balance per landlord. The split record keeps fee and rent apart.
- "Convert" and "forfeit" settle money identically and differ only in the recorded outcome. A
  standard-lease record, and billing rent after conversion, are later phases. After conversion,
  the tenant's payments simply stay in their receipts.
- Shortfalls (arrears and fees above the escrow balance) are recorded but not collected in this
  phase.
- Out of scope: paying out refunds or landlord balances, SMS or other reminders, waiving or
  reducing fees, reinstating an ended agreement, compounding fees, and fees on fees.
- Review pauses continue: after this spec, after the plan and tasks, and after implementation.
