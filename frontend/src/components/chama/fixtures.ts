import type { ChamaDetail, DisbursementRequest, MemberRow, Payee } from "@/lib/chama-types";

export const tzs = (amount: number) => ({ amount, currency: "TZS" as const });

export function member(over: Partial<MemberRow> = {}): MemberRow {
  return {
    user_id: "m1",
    name: "Mwajuma Said",
    contribution: tzs(500_000),
    joined_at: "2026-12-16T09:00:00Z",
    removed_at: null,
    ...over,
  };
}

export function request(over: Partial<DisbursementRequest> = {}): DisbursementRequest {
  return {
    id: "r1",
    payee: { id: "p1", name: "Mzee Salum Land Sales", kind: "land_seller", status: "verified" },
    amount: tzs(8_000_000),
    purpose: "Deposit on 20 acres, Kibaha",
    requested_by: { user_id: "a1", name: "Rehema Ally" },
    created_at: "2026-12-16T09:00:00Z",
    expires_at: "2026-12-23T09:00:00Z",
    status: "pending",
    close_reason: null,
    closed_at: null,
    approvals: 1,
    quorum: 2,
    eligible_admins: 2,
    decisions: [],
    entry_no: null,
    my_role: "can_decide",
    ...over,
  };
}

export function payee(over: Partial<Payee> = {}): Payee {
  return {
    id: "p1",
    name: "Mzee Salum Land Sales",
    kind: "land_seller",
    destination_kind: "mobile_money",
    destination_masked: "•••• 123",
    status: "verified",
    ...over,
  };
}

export function chamaDetail(over: Partial<ChamaDetail> = {}): ChamaDetail {
  return {
    id: "c1",
    name: "Kibaha Land Group",
    quorum: 2,
    admin_count: 3,
    member_count: 2,
    pool_balance: tzs(10_000_000),
    available: tzs(2_000_000),
    is_admin: true,
    is_member: false,
    reserved: tzs(8_000_000),
    total_disbursed: tzs(0),
    admins: [],
    my_membership: null,
    members: [],
    requests: [],
    ...over,
  };
}
