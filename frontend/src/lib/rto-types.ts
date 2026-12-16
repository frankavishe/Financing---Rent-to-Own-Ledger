// Shapes of the /rto API (specs/004-rto-split-vesting/contracts/api.md).
// Kept free of server-only imports so client components can use the types.
import type { Money } from "./money";

/** Names only: the API never returns another party's phone number. */
export type Party = { user_id: string; name: string };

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
};

export type Split = {
  id: string;
  kind: "payment" | "apply";
  created_at: string;
  entry_no: number;
  payment_event_id: string | null;
  provider_txn_id: string | null;
  source_amount: Money;
  rent: Money;
  equity: Money;
  unapplied: Money;
  reversed: boolean;
};

export type AgreementDetail = AgreementSummary & { splits: Split[] };

export type AgreementPage = {
  items: AgreementSummary[];
  total: number;
  limit: number;
  offset: number;
};

export type LandlordAgreements = { items: AgreementSummary[] };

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
