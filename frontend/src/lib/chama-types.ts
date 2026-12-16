// Shapes of the /chama and /payees API (contracts of spec 007 chama-multisig-escrow).
// Kept free of server-only imports so client components can use the types.
import type { Money } from "./money";

/** Names only: the API never returns another person's phone number. */
export type Party = { user_id: string; name: string };

export type PayeeKind = "land_seller" | "surveyor";
export type DestinationKind = "mobile_money" | "bank_account";
export type PayeeStatus = "unverified" | "verified" | "revoked";

export const PAYEE_KIND_LABELS: Record<PayeeKind, string> = {
  land_seller: "Land seller",
  surveyor: "Surveyor",
};

export const DESTINATION_KIND_LABELS: Record<DestinationKind, string> = {
  mobile_money: "Mobile money",
  bank_account: "Bank account",
};

export type Payee = {
  id: string;
  name: string;
  kind: PayeeKind;
  destination_kind: DestinationKind;
  destination_masked: string;
  status: PayeeStatus;
  /** Platform admins only; omitted for everyone else. */
  destination?: string;
};

export type RequestStatus =
  | "pending"
  | "executed"
  | "rejected"
  | "expired"
  | "cancelled";

export const REQUEST_STATUS_LABELS: Record<RequestStatus, string> = {
  pending: "Pending",
  executed: "Paid out",
  rejected: "Rejected",
  expired: "Expired",
  cancelled: "Cancelled",
};

export const CLOSE_REASON_LABELS: Record<string, string> = {
  quorum_reached: "Quorum reached",
  quorum_unreachable: "Quorum can no longer be reached",
  expired: "Not decided within 7 days",
  requester_cancelled: "Withdrawn by the requester",
  admin_removed: "An admin was removed",
  payee_revoked: "Payee no longer verified",
};

export type Decision = {
  admin: Party;
  decision: "approve" | "reject";
  reason: string | null;
  decided_at: string;
};

export type MyRole = "requester" | "can_decide" | "decided" | "none";

export type DisbursementRequest = {
  id: string;
  payee: { id: string; name: string; kind: PayeeKind; status: PayeeStatus };
  amount: Money;
  purpose: string;
  requested_by: Party;
  created_at: string;
  expires_at: string;
  status: RequestStatus;
  close_reason: string | null;
  closed_at: string | null;
  approvals: number;
  quorum: number;
  eligible_admins: number;
  decisions: Decision[];
  entry_no: number | null;
  my_role: MyRole;
};

export type Deposit = {
  id: string;
  amount: Money;
  via: "receipt" | "allocation";
  provider_txn_id: string;
  received_at: string;
  entry_no: number;
};

export type MyMembership = {
  control_number: string | null;
  contribution: Money;
  deposits: Deposit[];
};

export type MemberRow = {
  user_id: string;
  name: string;
  contribution: Money;
  joined_at: string;
  removed_at: string | null;
};

export type ChamaSummary = {
  id: string;
  name: string;
  quorum: number;
  admin_count: number;
  member_count: number;
  pool_balance: Money;
  available: Money;
  is_admin: boolean;
  is_member: boolean;
};

export type ChamaDetail = ChamaSummary & {
  reserved: Money;
  total_disbursed: Money;
  admins: Party[];
  my_membership: MyMembership | null;
  /** Admins and platform admins only. */
  members: MemberRow[] | null;
  requests: DisbursementRequest[];
};

export type OtpSent = { sent_to: string; expires_at: string };

export type SmsMessage = {
  to_masked: string;
  to_name: string;
  message: string;
  sent_at: string;
};

/** Shared by every Chama server action and the client forms that call them. */
export type ChamaFormState = {
  error?: string;
  success?: string;
  fields?: Record<string, string>;
};
