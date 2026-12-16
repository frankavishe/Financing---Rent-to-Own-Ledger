# Specification Quality Checklist: Co-Buying Cap Table

**Purpose**: Validate specification completeness and quality before proceeding to planning
**Created**: 2026-12-16
**Feature**: [spec.md](../spec.md)

## Content Quality

- [x] No implementation details (languages, frameworks, APIs)
- [x] Focused on user value and business needs
- [x] Written for non-technical stakeholders
- [x] All mandatory sections completed

## Requirement Completeness

- [x] No [NEEDS CLARIFICATION] markers remain
- [x] Requirements are testable and unambiguous
- [x] Success criteria are measurable
- [x] Success criteria are technology-agnostic (no implementation details)
- [x] All acceptance scenarios are defined
- [x] Edge cases are identified
- [x] Scope is clearly bounded
- [x] Dependencies and assumptions identified

## Feature Readiness

- [x] All functional requirements have clear acceptance criteria
- [x] User scenarios cover primary flows
- [x] Feature meets measurable outcomes defined in Success Criteria
- [x] No implementation details leak into specification

## Notes

- FR-006 was resolved on 2026-12-16 (option A: payer-first shared rent; the cap table counts
  equity only). All items pass.

## Quickstart validation (T035, 2026-12-16)

Scenarios 1–8 were run against a live API (`uvicorn`, port 8016) on a throwaway database that was
migrated to `0005_late_rules`, seeded with a phase-005 agreement, upgraded to `0006_co_buyers`,
and then dropped. The run used the API plus the operator CLI. The web pages were not driven in a
browser; they are covered by component tests and `npm run build`. 14/14 checks passed:

1. Existing agreement: one lead row at 100.00%, with ownership 0.50 equal to the cap-table total.
2. Three co-buyers with Amina as lead. Duplicate (409) and landlord (422) were refused with the
   contract messages. The CLI refusal exits 1 with no phone number.
3. Juma 500,000 → rent 200,000 + equity 300,000; Amina 100,000 → equity 100,000. The payers are
   recorded.
4. Cap table: Juma 300,000 / 75.00% / 0.50%, Amina 100,000 / 25.00% / 0.16%, Neema 0. Total
   400,000 / 0.66%. Neema sees no splits; Juma sees only his own.
5. Neema removed. Her later 50,000 stays unsplit as her credit. Removing Juma (contributed) and
   Amina (lead) was refused.
6. The landlord sees names and the cap table, with no splits and no phone digits.
7. Start 2026-09-13, forfeited in default: X = 830,000 to the landlord; Asha 877,500 and
   Bakari 292,500 (75/25), sum exactly 2,000,000, in one entry. Each sees only their own return,
   and both joined a new agreement.
8. No phone digits in 53 audit rows or 43 CLI outputs and API responses.
