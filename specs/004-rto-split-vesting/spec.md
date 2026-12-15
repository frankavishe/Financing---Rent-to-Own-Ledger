# Feature Specification: Rent-to-Own Split and Equity Vesting

**Feature Branch**: `004-rto-split-vesting`

**Created**: 2026-12-15

**Status**: Draft

**Input**: User description: "Phase 004 – rent-to-own split and vesting. An admin records a
rent-to-own agreement between a tenant and a landlord for one property: purchase price, monthly
rent and start date. Every payment credited to that tenant is then split automatically. Rent still
owed is covered first and goes to the landlord's rent payable. Whatever is left goes to the
agreement's equity escrow, locked toward the purchase price. The tenant's ownership percentage is
equity escrow ÷ purchase price, computed from the ledger. Tenants see their equity; landlords see
their agreements read-only. Missed-payment rules come in phase 005; co-buying in phase 006."

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Admin sets up a rent-to-own agreement (Priority: P1)

A tenant and a landlord agree a rent-to-own deal for a house in Kigamboni. The price is
TZS 60,000,000, the rent is TZS 200,000 a month, and the agreement starts on 5 January. An admin
records the agreement on the platform. From then on the platform knows how to treat that
tenant's payments.

**Why this priority**: Nothing can be split without an agreement that states the rent and the
price. This is the prerequisite for every other story.

**Independent Test**: Create an agreement for a tenant and a landlord. Confirm it is active, that
the tenant has a zero-balance equity escrow for it, and that the landlord has a rent payable
balance. Confirm that a second active agreement for the same tenant is refused.

**Acceptance Scenarios**:

1. **Given** a user with the tenant role and a user with the landlord role, **When** an admin
   creates an agreement with a property label, purchase price, monthly rent and start date,
   **Then** the agreement is active. An equity escrow account for this agreement exists with a
   zero balance, and a rent payable account for the landlord exists. If the landlord already had
   one from another agreement, it is reused.
2. **Given** a tenant who already has an active agreement, **When** an admin creates another one
   for them, **Then** the request is refused and nothing is created.
3. **Given** the chosen tenant lacks the tenant role, or the chosen landlord lacks the landlord
   role, or both are the same person, **When** an admin creates the agreement, **Then** it is
   refused with a clear reason.
4. **Given** a purchase price or monthly rent that is zero, negative or not a whole number of
   shillings, or a rent that is not less than the price, **When** an admin submits it, **Then**
   it is refused.
5. **Given** an agreement was created, **When** anyone looks at the audit trail, **Then** there is
   a record of who created it, when, and with which terms.

---

### User Story 2 - Each payment is split into rent and equity automatically (Priority: P1)

The tenant pays through mobile money as in phase 003. As soon as the payment is credited to the
tenant, the platform splits it, with no human step. Any rent still owed for months that have come
due is paid to the landlord first. The rest goes into the tenant's equity escrow for this
agreement. Every split is its own balanced ledger entry that points back to the payment it came
from.

**Why this priority**: This is the product's core promise. It ends spreadsheet disputes about how
much of each payment was rent and how much was equity.

**Independent Test**: With an agreement at TZS 200,000 rent that started this month, simulate a
payment of TZS 500,000. Confirm that rent payable rises by 200,000, equity escrow rises by
300,000, and the tenant's receipts account goes back to its earlier balance. Simulate a second
payment of TZS 100,000 in the same month. Confirm that all of it goes to equity. Replay either
notification and confirm that nothing is split twice.

**Acceptance Scenarios**:

1. **Given** an active agreement whose current month's rent (TZS 200,000) is unpaid, **When** a
   payment of TZS 500,000 is credited to the tenant, **Then** one split entry is posted: debit the
   tenant's receipts 500,000, credit the landlord's rent payable 200,000, and credit the
   agreement's equity escrow 300,000.
2. **Given** this month's rent is already fully covered, **When** a payment of TZS 100,000 is
   credited, **Then** the whole 100,000 goes to equity escrow.
3. **Given** a payment smaller than the rent still owed, for example TZS 150,000 against 200,000
   owed, **When** it is credited, **Then** all 150,000 goes to rent, and 50,000 is still owed for
   the month.
4. **Given** two months have come due and neither rent has been paid, **When** TZS 500,000 is
   credited, **Then** 400,000 goes to rent and 100,000 goes to equity.
5. **Given** a suspense payment from phase 003, **When** an admin allocates it to a tenant with
   an active agreement, **Then** it is split by the same rule, exactly as if it had matched
   directly.
6. **Given** a payment was already split, **When** the provider resends the notification or the
   split is attempted again for any reason, **Then** no second split is posted.
7. **Given** a tenant with no active agreement, **When** a payment is credited to them, **Then**
   it stays in their receipts account unsplit, exactly as in phase 003.

---

### User Story 3 - Tenant sees their equity grow (Priority: P1)

The tenant opens "My home" and sees how much of the house they own, as a percentage. They also
see:
- the equity paid so far and how much of the price remains
- whether this month's rent is covered, and how much rent is still owed
- any unapplied credit
- a history of their payments, each showing how it was split

**Why this priority**: Trust comes from the tenant being able to see exactly what each payment
bought. This is the "how much equity do I own" answer the product promises.

**Independent Test**: As a tenant with an agreement and two split payments, open "My home".
Confirm that the ownership percentage equals equity ÷ price, and that each payment's split is
shown.

**Acceptance Scenarios**:

1. **Given** a price of TZS 60,000,000 and equity escrow of TZS 300,000, **When** the tenant opens
   "My home", **Then** they see ownership of 0.50%, equity of TZS 300,000 and TZS 59,700,000
   remaining.
2. **Given** equity of TZS 1 on a price of TZS 60,000,000, **When** the tenant views ownership,
   **Then** it shows 0.00%. Percentages are always rounded down, never up.
3. **Given** a tenant without an agreement, **When** they open "My home", **Then** they see a "no
   rent-to-own agreement yet" message.
4. **Given** any tenant, **When** they try to see another tenant's agreement or equity, **Then**
   they are refused.

---

### User Story 4 - Landlord sees their agreements (read-only) (Priority: P2)

A landlord signs in and sees each of their rent-to-own agreements: property, tenant name, rent,
price, rent received to date, rent owed now and the tenant's ownership percentage. They cannot
change anything.

**Why this priority**: Landlords need the same transparency as tenants to avoid disputes, but the
split works without this view.

**Independent Test**: As a landlord with two agreements, open the landlord view. Confirm that both
appear with figures that match the ledger, and that no tenant phone numbers are shown.

**Acceptance Scenarios**:

1. **Given** a landlord with agreements A and B, **When** they open their agreements, **Then**
   they see A and B only, never another landlord's.
2. **Given** a landlord, **When** they try to create or change an agreement, **Then** they are
   refused as forbidden.
3. **Given** the landlord view, **When** it lists tenants, **Then** it shows names only, never
   phone numbers.

---

### User Story 5 - Admin agreements desk, operator command, and applying unapplied credit (Priority: P2)

An admin opens the agreements desk. From there they can:
- create an agreement, finding the tenant and the landlord by phone number
- list all agreements with their equity and rent figures
- open one agreement to see its split history

The same creation is available as an operator command for seeding demos. The admin can also apply
a tenant's unapplied credit to their agreement. This is money that sat in the receipts account
before the agreement existed, or that was left over when the equity was full. Applying it uses the
same rent-first rule.

**Why this priority**: This makes the phase demoable end to end. Applying unapplied credit covers
tenants who paid before their agreement was recorded.

**Independent Test**: Simulate a payment for a tenant with no agreement, then create an agreement
for them. Apply their unapplied credit and confirm it splits by the rent-first rule. Confirm that
a second apply with nothing left is refused.

**Acceptance Scenarios**:

1. **Given** the desk, **When** an admin creates an agreement by entering the tenant's and the
   landlord's phone numbers, **Then** the agreement appears in the list.
2. **Given** a tenant whose receipts account holds TZS 400,000 of unapplied credit and an active
   agreement, **When** an admin applies it, **Then** it is split rent-first like a payment, and
   the unapplied credit drops to zero.
3. **Given** a tenant with no unapplied credit, **When** an admin applies credit, **Then** it is
   refused and nothing is posted.
4. **Given** the operator command with tenant phone, landlord phone and terms, **When** it runs,
   **Then** it prints the agreement reference and never prints phone numbers.

### Edge Cases

- Due dates: rent for a month falls due on the agreement's start day of that month, or on the
  last day of the month when the month is shorter (for example, start on the 31st). The first
  month is due on the start date itself. A payment received before the start date covers no rent:
  no rent is owed yet, so it all goes to equity.
- "Now" for deciding which months have come due is the moment the payment is credited, judged on
  the Dar es Salaam calendar.
- The equity escrow is full (it equals the purchase price): after rent is covered, the rest of the
  payment stays in the tenant's receipts account as unapplied credit. Equity never exceeds the
  price, and ownership never exceeds 100.00%.
- Rent is never prepaid automatically. Once all due rent is covered, extra money goes to equity,
  not to next month's rent.
- A receipt that is later reversed (the phase 002 correction) does not automatically reverse its
  split. An admin reverses the split entry separately. This phase adds no automatic action.
- Very large amounts (up to 9 quadrillion shillings) are handled exactly. All splits are in whole
  shillings, so no rounding is needed and rent + equity + unapplied always equals the payment.
- Two payments credited to the same tenant at the same moment must not both cover the same rent:
  the rent owed is worked out one payment at a time.
- Ending, pausing or converting an agreement back to a standard lease, missed-payment penalties
  and forfeiture are out of scope (phase 005). Agreements cannot be ended through the UI in this
  phase.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: Admins and operators MUST be able to create a rent-to-own agreement. Its terms are
  tenant, landlord, property label (3–120 characters), purchase price, monthly rent and start
  date. Price and rent are positive whole shillings, and rent is less than price.
- **FR-002**: A tenant MUST have at most one active agreement. The tenant MUST hold the tenant
  role, the landlord MUST hold the landlord role, and they MUST be different people.
- **FR-003**: An agreement's terms MUST NOT be editable once created. Corrections are made through
  a new agreement (handled in later phases).
- **FR-004**: Creating an agreement MUST make sure there is an equity escrow account (a liability
  held for that agreement) and a rent payable account for the landlord (a liability owed to the
  landlord, shared across their agreements). Either is created if it doesn't exist.
- **FR-005**: Whenever a payment is credited to a tenant who has an active agreement, whether
  matched directly or allocated from suspense, the system MUST post exactly one split entry in the
  same unit of work. The split debits the tenant's receipts account and credits:
  - rent payable with min(payment, rent owed)
  - equity escrow with min(remainder, price − equity so far)

  Anything left after that stays in receipts.
- **FR-006**: Rent owed MUST be (number of months due so far × monthly rent) − rent already
  applied under this agreement. Due dates follow the rule in Edge Cases.
- **FR-007**: Splitting MUST be idempotent per credited payment. Whatever the cause of a repeat,
  one payment yields at most one split.
- **FR-008**: The split MUST be computed one payment at a time per agreement, so that concurrent
  payments never double-count the rent owed or overfill the equity escrow.
- **FR-009**: Admins MUST be able to apply a tenant's unapplied credit (their receipts balance) to
  their active agreement. This uses the same rent-first rule and posts one split entry. When the
  balance is zero, it is refused.
- **FR-010**: Ownership percentage MUST be equity escrow ÷ purchase price × 100, rounded down to 2
  decimal places, capped at 100.00, and computed from the ledger, never stored.
- **FR-011**: Tenants MUST be able to see their own agreement terms, ownership %, equity paid,
  remaining price, rent owed now, unapplied credit and per-payment split history, and nobody
  else's.
- **FR-012**: Landlords MUST be able to see, read-only, their own agreements with rent received,
  rent owed and the tenant's ownership %. Tenant phone numbers MUST NOT be shown to landlords.
- **FR-013**: Admins MUST be able to list all agreements and open one with its split history.
- **FR-014**: Every split entry MUST record its source (rent-to-own split) and a reference that
  traces to the payment it split, or to the apply action, plus the actor (system for automatic
  splits; the admin or operator for apply).
- **FR-015**: Creating an agreement, posting each split and applying unapplied credit MUST each
  write an audit record. Audit records and logs MUST NOT contain phone numbers.
- **FR-016**: Money in every response MUST be whole shillings with the currency stated.
  Percentages are given as exact decimal text with 2 places. Dates are shown in Dar es Salaam time.

### Key Entities

- **Rent-to-Own Agreement**: The deal between one tenant and one landlord for one property.
  Attributes: tenant, landlord, property label, purchase price, monthly rent, start date, active
  flag, the equity escrow account, the landlord's rent payable account, creator and creation time.
- **Split**: The one-time division of one credited payment, or one apply action, under an
  agreement. Attributes: agreement, source payment (or apply reference), rent portion, equity
  portion, unapplied portion, ledger entry and time.
- **Equity Escrow Account**: A liability account per agreement holding the tenant's locked
  equity. Its balance is the tenant's equity.
- **Rent Payable Account**: A liability account per landlord holding rent owed to them (paying
  it out comes later).
- **Receipts Account** (from 003): Now acts as the tenant's unapplied credit once splits are
  posted.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: For every tenant, rent applied + equity + unapplied credit equals the total credited
  to them, to the shilling, as verified by automated tests over randomized payment sequences.
- **SC-002**: Delivering the same payment 10 times produces exactly one split.
- **SC-003**: After any sequence of payments, allocations and applies, the trial balance stays
  balanced, and no agreement's equity exceeds its purchase price.
- **SC-004**: The ownership percentage shown to a tenant always matches equity ÷ price rounded
  down, as verified by tests including boundary values (0, 1 shilling, exactly the price).
- **SC-005**: An admin can create an agreement, simulate a payment and see the tenant's new
  ownership percentage in under 3 minutes.
- **SC-006**: 0 phone numbers appear in audit records, logs or landlord views produced by this
  feature.

## Assumptions

- Owner decisions (2026-12-15):
  - Rent first, the rest to equity.
  - Ownership = equity ÷ price, rounded down.
  - Agreements are created by platform admins (and operators) only. Landlords are read-only.
  - Per-landlord rent payable and per-agreement equity escrow accounts. The split is its own
    ledger entry, posted automatically.
  - Review pauses after the spec, after the plan and tasks, and after implementation.
- A property is identified by a free-text label on the agreement. A separate property register
  comes with co-buying (phase 006) or later, if needed.
- One tenant (one payer) per agreement. Multiple contributors are phase 006.
- Rent is a fixed monthly amount for the life of the agreement. Escalations are out of scope.
- Payments credited before an agreement existed are not split retroactively and automatically.
  They are brought in through "apply unapplied credit" (US5).
- Paying rent out to landlords, releasing escrow, and transferring title at 100% are out of scope.
  The balances simply accumulate in the liability accounts.
- Grace periods, late fees, forfeiture and lease conversion are phase 005.
- Splitting runs inside the same unit of work as crediting the payment. If the split cannot be
  posted, the payment is not credited either, so the ledger never holds a credited-but-unsplit
  payment for a tenant with an active agreement.
