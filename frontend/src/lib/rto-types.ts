// Shapes of the /rto API (contracts of specs 004 rto-split-vesting, 005 missed-payment-rules and
// 006 co-buying-cap-table).
// Kept free of server-only imports so client components can use the types.
import type { Money } from "./money";

/** Names only: the API never returns another party's phone number. */
export type Party = { user_id: string; name: string };

export type AgreementStatus =
  "current" | "late" | "in_default" | "converted" | "forfeited";
export type Outcome = "converted" | "forfeited";

export const STATUS_LABELS: Record<AgreementStatus, string> = {
  current: "Current",
  late: "Late",
  in_default: "In default",
  converted: "Converted",
  forfeited: "Forfeited",
};

/** One co-buyer's share of the escrow returned at an ending (phase 006). */
export type EndingReturn = { user_id: string; name: string; amount: Money };

export type Ending = {
  outcome: Outcome;
  reason: string | null; // null for landlords
  ended_at: string;
  ended_by: Party | null;
  escrow_balance: Money;
  rent_owed: Money;
  fees_owed: Money;
  to_landlord: Money;
  to_tenant: Money;
  shortfall: Money;
  entry_no: number | null;
  /** Admins see every return, a co-buyer only their own, landlords none. */
  returns: EndingReturn[];
};

export type LeftReason = "removed" | "ended";

export type CoBuyer = {
  user_id: string;
  name: string;
  is_lead: boolean;
  joined_at: string;
  left_at: string | null;
  left_reason: LeftReason | null;
  unapplied_credit: Money | null; // admins only
};

export type CapTableRow = {
  user_id: string;
  name: string;
  is_lead: boolean;
  left_reason: LeftReason | null;
  contributed: Money;
  equity_share_pct: string; // two decimals, rounded down
  property_pct: string; // two decimals, rounded down
};

export type CapTable = {
  rows: CapTableRow[]; // ordered by joined_at
  unattributed: Money | null; // only when escrow ≠ Σ contributed (a manual adjustment)
  total_contributed: Money;
  total_property_pct: string;
  shares_sum_below_100: boolean; // show the rounding note
};

export type LateFee = {
  id: string;
  month_index: number;
  due_date: string;
  grace_deadline: string;
  unpaid_at_deadline: Money;
  late_fee_pct: string;
  amount: Money;
  trigger: "payment" | "apply" | "check" | "operator" | "ending";
  created_at: string;
};

export type LateCheckResult = {
  agreements_checked: number;
  fees_charged: number;
  fee_total: Money;
};

export type AgreementSummary = {
  id: string;
  property_label: string;
  tenant: Party;
  landlord: Party;
  purchase_price: Money;
  monthly_rent: Money;
  start_date: string; // YYYY-MM-DD
  is_active: boolean;
  created_at: string;
  escrow_account_code: string;
  rent_payable_account_code: string;
  equity: Money;
  remaining: Money;
  ownership_pct: string; // exactly two decimals, rounded down, e.g. "0.50"
  rent_applied: Money;
  months_due: number;
  rent_owed_now: Money;
  unapplied_credit: Money;
  grace_days: number;
  late_fee_pct: string; // exactly two decimals, e.g. "5.00"
  default_after_months: number;
  status: AgreementStatus;
  late_months: number;
  days_late: number;
  fees_owed: Money;
  next_due_date: string | null;
  next_grace_deadline: string | null; // never in the past: late months are skipped
  paid_to_landlord: Money; // rent + fees from splits, plus the settlement's landlord part
  overdue_amount: Money; // unpaid rent of late months plus fees owed; 0 when not late
  ending: Ending | null;
  co_buyer_count: number;
};

export type Split = {
  id: string;
  kind: "payment" | "apply";
  created_at: string; // when the split was posted
  effective_at: string; // when the payment was received (may be back-dated)
  entry_no: number;
  payment_event_id: string | null;
  provider_txn_id: string | null;
  source_amount: Money;
  fee: Money;
  rent: Money;
  equity: Money;
  unapplied: Money;
  reversed: boolean;
  payer?: Party; // the co-buyer whose payment or credit was split
};

export type AgreementDetail = AgreementSummary & {
  splits: Split[];
  late_fees: LateFee[];
  co_buyers: CoBuyer[];
  cap_table: CapTable;
};

export type AgreementPage = {
  items: AgreementSummary[];
  total: number;
  limit: number;
  offset: number;
};

export type LandlordAgreement = AgreementSummary & {
  co_buyers: CoBuyer[];
  cap_table: CapTable;
};

export type LandlordAgreements = { items: LandlordAgreement[] };

const dateFormatter = new Intl.DateTimeFormat("en-GB", {
  timeZone: "UTC", // a calendar date, not an instant: never shift it
  year: "numeric",
  month: "short",
  day: "2-digit",
});

/** `"2027-01-05"` → `"05 Jan 2027"`. */
export function formatCalendarDate(isoDate: string): string {
  return dateFormatter.format(new Date(`${isoDate}T00:00:00Z`));
}

/** Width for a progress bar from an ownership string, clamped to 0–100. */
export function ownershipWidth(pct: string): string {
  const value = Number(pct);
  if (!Number.isFinite(value)) return "0%";
  return `${Math.min(100, Math.max(0, value))}%`;
}
