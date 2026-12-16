# Feature Specification: Co-Buying Cap Table

**Feature Branch**: `006-co-buying-cap-table`

**Created**: 2026-12-16

**Status**: Draft

**Input**: User description: "Phase 006 – co-buying cap table. Several people (family members or
partners) co-buy one rent-to-own unit. Building on the existing RTO agreement (phase 004/005:
payments split fees → rent → equity escrow, equity vesting, missed-payment rules), an RTO
agreement can have multiple co-buyers. Each co-buyer has their own control number / payment
reference so deposits are attributed to them. A real-time capitalization table shows each
contributor's exact equity share based on the equity funds they actually deposited (not a fixed
agreed split). Tenants (co-buyers) see the cap table for their agreement; landlords see it
read-only for their agreements; admins manage co-buyers. Keep the ledger immutable and
double-entry; phone numbers never appear in logs or other parties' views."

## Clarifications

### Session 2026-12-16

- Q: Who carries the shared rent and fees, and what counts toward the cap table? → A: Whichever
  co-buyer's payment is split first covers the fees and rent owed at that moment. Only the equity
  portion counts toward the cap table (option A). Weighting by total deposits and per-co-buyer
  rent shares were rejected for this phase.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Admin adds co-buyers to an agreement (Priority: P1)

Amina has a rent-to-own agreement for a TZS 60,000,000 flat in Kigamboni. Her brother Juma and
her cousin Neema want to buy it with her. An admin adds Juma and Neema to the agreement as
co-buyers. Each already has their own control number from phase 003, so from now on every
payment they make with it counts toward this agreement and is attributed to them.

**Why this priority**: Nothing can be attributed to a person who is not on the agreement. This is
the prerequisite for the cap table.

**Independent Test**: Create an agreement for one tenant, then add two co-buyers. Confirm that
the agreement lists three co-buyers, with the original tenant as lead. Confirm that adding someone
who is already on another active agreement is refused.

**Acceptance Scenarios**:

1. **Given** an active agreement and a user with the tenant role who is not on any active
   agreement, **When** an admin adds them as a co-buyer, **Then** they appear on the agreement's
   co-buyer list with the date they joined. The audit trail records who added them and when.
2. **Given** an agreement created as in phase 004, **When** anyone views its co-buyers, **Then**
   the original tenant is listed as the lead co-buyer, and all equity they paid so far is
   attributed to them.
3. **Given** a user who is already a co-buyer (lead or not) on any active agreement, **When** an
   admin adds them to another agreement, **Then** it is refused and nothing changes.
4. **Given** a user without the tenant role, the agreement's own landlord, or an agreement that
   has ended, **When** an admin tries to add them, **Then** it is refused with a clear reason.
5. **Given** an agreement that already has 10 co-buyers, **When** an admin adds an 11th, **Then**
   it is refused.
6. **Given** a non-lead co-buyer who has not yet contributed any equity, **When** an admin removes
   them with a reason, **Then** they leave the agreement, and their later payments are no longer
   split under it. A co-buyer who has contributed equity, or the lead, cannot be removed.

---

### User Story 2 - Each co-buyer's payments are split and attributed to them (Priority: P1)

Juma pays TZS 500,000 with his control number. The platform splits it exactly as in phase 005:
fees owed first, then rent owed, then equity, up to the purchase price. Rent and fees are shared
obligations of the agreement, whoever pays them. The equity portion is attributed to Juma. Every
split still points back to the payment it came from, and now also to the co-buyer who paid.

**Why this priority**: Attribution is what makes a cap table possible. Without it, the system
would only know the total equity, which is the spreadsheet dispute the product exists to end.

**Independent Test**: With an agreement at TZS 200,000 rent whose current month is unpaid and two
co-buyers, simulate a payment of TZS 500,000 from co-buyer B. Confirm that rent payable rises by
200,000 and equity escrow by 300,000, attributed to B. Simulate TZS 100,000 from co-buyer A and
confirm that all 100,000 is equity attributed to A.

**Acceptance Scenarios**:

1. **Given** an agreement with co-buyers A and B and this month's rent of TZS 200,000 unpaid,
   **When** B pays TZS 500,000, **Then** one split entry posts 200,000 to rent and 300,000 to
   equity, and B's equity contribution rises by 300,000.
2. **Given** rent and fees are fully covered, **When** A pays TZS 100,000, **Then** all of it is
   equity attributed to A.
3. **Given** a co-buyer's unapplied credit (money in their receipts), **When** an admin applies
   it, **Then** it is split by the same rule and any equity is attributed to that co-buyer.
4. **Given** a suspense payment, **When** an admin allocates it to a co-buyer, **Then** it is
   split and attributed exactly as if it had matched directly.
5. **Given** the equity escrow is full, **When** a co-buyer pays, **Then** after fees and rent the
   rest stays in that co-buyer's own receipts as their unapplied credit.
6. **Given** any notification replayed or any split attempted twice, **When** it is processed
   again, **Then** no second split or attribution happens.
7. **Given** a removed co-buyer, **When** they later pay, **Then** the payment stays in their
   receipts unsplit.

---

### User Story 3 - Co-buyers see the cap table (Priority: P1)

Neema opens "My home". Alongside the agreement status and total ownership from phases 004 and
005, she sees the cap table. It has one row per co-buyer, with these columns:
- name
- equity contributed (TZS)
- share of the equity paid so far (%)
- share of the property owned (%)

Totals are shown at the bottom. The table updates the moment any co-buyer's payment is split.

**Why this priority**: This is the feature's promise: each contributor's exact equity share,
based on the money they actually put in.

**Independent Test**: With a price of TZS 60,000,000, A contributing 300,000 equity and B
contributing 100,000, open "My home" as either co-buyer. Confirm A shows 75.00% of equity and
0.50% of the property, and B shows 25.00% and 0.16%.

**Acceptance Scenarios**:

1. **Given** the example above, **When** any co-buyer opens "My home", **Then** they see both
   rows with names, amounts and percentages, and totals of TZS 400,000 equity and 0.66% of the
   property.
2. **Given** equity shares that do not divide evenly (for example, three co-buyers with 1
   shilling each), **When** shown, **Then** each percentage is rounded down (33.33%), and a note
   explains that rounding may make the shares sum to slightly less than 100%. The shilling amounts
   always add up exactly to the equity escrow.
3. **Given** no equity paid yet, **When** the cap table is shown, **Then** every co-buyer shows
   TZS 0 and 0.00%. There is no division by zero.
4. **Given** a co-buyer, **When** they view the cap table, **Then** they see other co-buyers'
   names but never their phone numbers.
5. **Given** a user who is not a co-buyer on the agreement, **When** they try to see its cap
   table, **Then** they are refused.
6. **Given** a single-tenant agreement, **When** the tenant opens "My home", **Then** the cap
   table shows one row at 100.00% of equity. Everything from phases 004 and 005 is unchanged.

---

### User Story 4 - Ending an agreement settles each co-buyer's share (Priority: P2)

A co-bought agreement goes into default, and an admin forfeits it or converts it to a standard
lease, as in phase 005. Arrears and fees are still paid to the landlord out of the escrow first.
The remainder is returned to the co-buyers as unapplied credit, in proportion to their equity
contributions, in the same single ledger entry.

**Why this priority**: The money returned on ending must follow the cap table, or the cap table
means nothing. It is rare and admin-only, so it ranks below the everyday flows.

**Independent Test**: An agreement in default has escrow of TZS 2,000,000 (A 1,500,000,
B 500,000) and arrears plus fees of TZS 630,000. Forfeit it. Confirm that one entry pays 630,000 to
the landlord, 1,027,500 to A's receipts and 342,500 to B's receipts.

**Acceptance Scenarios**:

1. **Given** the example above, **When** it is forfeited, **Then** the amounts returned are
   proportional to each co-buyer's equity share, and landlord + all returns = escrow, to the
   shilling.
2. **Given** a remainder that does not divide evenly in whole shillings, **When** it is returned,
   **Then** each co-buyer gets their share rounded down. Leftover shillings go one each to the
   co-buyers with the largest fractional remainders, with ties going to whoever joined earliest.
3. **Given** a co-buyer with zero equity contributed, **When** the agreement ends, **Then** they
   receive nothing.
4. **Given** an ended agreement, **When** a co-buyer views it, **Then** they see the outcome and
   the credit returned to them. The ended cap table is kept as it stood at ending.

---

### User Story 5 - Landlords and admins see the cap table (Priority: P2)

A landlord sees, read-only, the co-buyers and cap table for each of their agreements, with names
only. An admin desk lets admins add and remove co-buyers, finding them by phone number, and see
any agreement's cap table and per-co-buyer contribution history. Operator commands do the same,
for demos.

**Why this priority**: Transparency for landlords, and the tools that make the phase demoable,
but the cap table works without them.

**Independent Test**: As a landlord with one co-bought agreement, open the landlord view. Confirm
the cap table appears with names only. As an admin, add a co-buyer from the desk and see them in
the cap table.

**Acceptance Scenarios**:

1. **Given** a landlord, **When** they open their agreements, **Then** they see each agreement's
   co-buyer names and cap table for their own agreements only, with no phone numbers.
2. **Given** a landlord or co-buyer, **When** they try to add or remove a co-buyer, **Then** they
   are refused as forbidden.
3. **Given** the admin desk, **When** an admin opens an agreement, **Then** they see the cap table
   and, for each split, which co-buyer paid.
4. **Given** the operator command to add a co-buyer, **When** it runs, **Then** it prints the
   agreement reference and the co-buyer count, never phone numbers.

### Edge Cases

- **Shared obligations**: Rent and late fees belong to the agreement, not to individual
  co-buyers. Whichever co-buyer's payment is split first covers what is owed at that moment
  (see FR-006). Lateness, fees and status stay agreement-level, as in phase 005.
- **Concurrent payments**: Two co-buyers paying at the same moment are split one at a time per
  agreement, so rent is never double-covered and escrow never exceeds the price.
- **Joining late**: A co-buyer added mid-agreement starts at zero. Equity paid before they joined
  stays with whoever paid it. Money in their receipts from before they joined is brought in only
  through "apply unapplied credit".
- **Removal**: Removal is allowed only for a non-lead co-buyer with zero equity contributed.
  Transferring or selling equity between co-buyers, and buyouts, are out of scope.
- **Reversals**: As in phase 004, reversing a receipt does not reverse its split automatically.
  If an admin reverses a split entry, the attributed contribution falls with it, so the cap table
  always matches the ledger.
- **Rounding**: Percentages are always rounded down to 2 decimal places, never up. Shilling
  amounts are never rounded, because they come straight from the ledger.
- **Ending**: When an agreement ends, all co-buyers are freed and can join or lead a new
  agreement.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: An agreement MUST have one or more co-buyers. The tenant named at creation is the
  lead co-buyer. Every existing agreement MUST become a one-co-buyer agreement, with all its
  existing equity attributed to its tenant.
- **FR-002**: Admins and operators MUST be able to add a co-buyer to an active agreement. The
  co-buyer MUST hold the tenant role, MUST NOT be the agreement's landlord, and MUST NOT already
  be a co-buyer on any active agreement. An agreement MUST have at most 10 co-buyers.
- **FR-003**: Admins and operators MUST be able to remove a non-lead co-buyer with zero equity
  contributed, giving a reason (3–500 characters). Removing the lead, or a co-buyer with any equity
  contributed, MUST be refused.
- **FR-004**: A payment credited to any current co-buyer, whether matched directly or allocated
  from suspense, MUST be split under their agreement by the phase 005 rule (fees → rent → equity
  up to the price), in one balanced entry, idempotently and in the same unit of work.
- **FR-005**: Each split MUST record which co-buyer paid it. The equity portion MUST be attributed
  to that co-buyer, in a way that can be rebuilt from the ledger and its split records.
- **FR-006**: Rent and fees MUST be shared obligations of the agreement. Whichever co-buyer's
  payment is split first covers the fees and rent owed at that moment. Only the equity portion of
  a split counts toward the cap table. There are no per-co-buyer rent shares, fees or lateness.
- **FR-007**: Splits MUST be computed one payment at a time per agreement, across all its
  co-buyers.
- **FR-008**: The cap table MUST be computed from the ledger and never stored. Each row MUST show:
  - the co-buyer's equity contributed
  - their share of equity paid: contributed ÷ total equity × 100, rounded down to 2 places, or
    0.00 when total equity is 0
  - their share of the property: contributed ÷ price × 100, rounded down to 2 places

  Contributions MUST sum exactly to the equity escrow balance.
- **FR-009**: Applying unapplied credit (phase 004) MUST work per co-buyer, from that co-buyer's
  receipts, and attribute the resulting equity to them.
- **FR-010**: Ending an agreement (phase 005) MUST still post at most one balanced entry. Arrears
  and fees are paid to the landlord first, and the remainder is credited to each co-buyer's
  receipts in proportion to their contributions. Whole shillings are allocated by the
  largest-remainder rule, with ties going to the earliest joined. The amount returned to each
  co-buyer MUST be recorded on the ending.
- **FR-011**: Co-buyers MUST be able to see their agreement's cap table, co-buyer names and join
  dates, their own contribution history, and for an ended agreement, the credit returned to them.
  They MUST NOT see other co-buyers' phone numbers or other co-buyers' individual payment
  receipts.
- **FR-012**: Landlords MUST be able to see the cap table of their own agreements only, read-only,
  without phone numbers.
- **FR-013**: Admins MUST be able to add and remove co-buyers, find a person by phone number, and
  see any agreement's cap table and which co-buyer paid each split.
- **FR-014**: Adding a co-buyer, removing a co-buyer, and each attributed split MUST write an
  audit record. Audit records, logs and command output MUST NOT contain phone numbers.
- **FR-015**: Money MUST be whole shillings with the currency stated, percentages exact decimal
  text with 2 places, and dates in Dar es Salaam time, as in phases 004 and 005.

### Key Entities

- **Co-Buyer** (membership): A person on an agreement. Attributes: agreement, user, lead flag,
  joined at, added by, removed at / removed by / reason (if removed).
- **Split** (extended): adds the co-buyer whose payment, or applied credit, was split.
- **Cap Table** (computed, not stored): one row per co-buyer, with equity contributed, share of
  equity and share of the property, plus totals.
- **Agreement Ending** (extended): adds the amount returned to each co-buyer.
- **Rent-to-Own Agreement** (unchanged terms): its tenant becomes the lead co-buyer.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: For every agreement, the sum of co-buyers' equity contributions equals the equity
  escrow balance to the shilling, after any sequence of payments, applies, allocations and
  endings, as verified by tests over randomized sequences with up to 10 co-buyers.
- **SC-002**: For every co-buyer, fees + rent + equity + unapplied credit from their payments
  equals the total credited to them, to the shilling. The trial balance stays balanced.
- **SC-003**: On ending, landlord amount + the sum of returns to co-buyers equals the escrow
  balance, and no co-buyer's return differs from their exact proportional share by 1 shilling or
  more.
- **SC-004**: A co-buyer sees an updated cap table immediately after their payment is credited,
  with no manual step.
- **SC-005**: Every existing single-tenant agreement shows exactly the same figures as before this
  phase, with a one-row cap table at 100.00%.
- **SC-006**: An admin can add two co-buyers to an agreement, simulate a payment from each and see
  the resulting cap table in under 3 minutes.
- **SC-007**: 0 phone numbers appear in audit records, logs, command output, co-buyer views or
  landlord views produced by this feature.

## Assumptions

- Owner decisions (2026-12-16):
  - Shared rent and fees are covered by whichever co-buyer's payment is split first. The cap
    table counts equity only (FR-006).
  - The proposed defaults are kept: at most 10 co-buyers, removal only before any equity is
    contributed, and co-buyers see one another's names.
- The phase 004/005 rule "a tenant has at most one active agreement" becomes "a person is a
  co-buyer on at most one active agreement". This keeps payment routing unambiguous: each control
  number leads to at most one agreement.
- Co-buyers use their existing personal control numbers from phase 003. No new payment reference
  is created per agreement.
- The cap table share is based on equity actually contributed (as the owner stated), not on a
  fixed agreed split. Agreed target splits, per-co-buyer rent shares and per-co-buyer late
  status are out of scope.
- The equity escrow stays one account per agreement. Per-co-buyer attribution comes from the
  split records. The plan will decide the exact way to keep it rebuildable from the ledger.
- The limit of 10 co-buyers per agreement is a proposed default for review.
- Equity transfers between co-buyers, buyouts, inheritance, co-buyer consent workflows and
  changing the lead are out of scope.
- Co-buyers see one another's names because they are buying together. Individual receipts stay
  private to their owner, and to admins.
- Review pauses continue: after this spec, after the plan and tasks, and after implementation.
