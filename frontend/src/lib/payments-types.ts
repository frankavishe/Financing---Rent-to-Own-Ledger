// Shapes of the /payments API (specs/003-payments-intake/contracts/api.md).
// Kept free of server-only imports so client components can use the types.
import type { Money } from "./money";

export type PaymentStatus = "matched" | "suspense" | "allocated" | "rejected";
export type Outcome = "matched" | "suspense" | "rejected";

export const PAYMENT_STATUSES: { value: PaymentStatus | ""; label: string }[] = [
  { value: "", label: "All" },
  { value: "matched", label: "Matched" },
  { value: "suspense", label: "In suspense" },
  { value: "allocated", label: "Allocated" },
  { value: "rejected", label: "Rejected" },
];

export type ControlNumber = {
  id: string;
  number: string;
  tenant_user_id: string;
  tenant_name: string;
  receipts_account_id: string;
  receipts_account_code: string;
  is_active: boolean;
  created_at: string;
};

export type PaymentEvent = {
  id: string;
  provider: string;
  provider_txn_id: string;
  control_number_raw: string | null;
  amount: Money | null;
  payer_masked: string;
  provider_paid_at: string | null;
  received_at: string;
  status: PaymentStatus;
  reject_reason: string | null;
  tenant_user_id: string | null;
  entry_no: number | null;
  allocation_entry_no: number | null;
  split_entry_no: number | null;
};

export type PaymentEventPage = {
  items: PaymentEvent[];
  total: number;
  limit: number;
  offset: number;
  simulator_enabled: boolean;
};

export type IngestResult = {
  event_id: string | null;
  outcome: Outcome;
  duplicate: boolean;
  mismatch: boolean;
  entry_no: number | null;
  split_entry_no: number | null;
  /** Phase 007: the Chama whose control number was paid, if any. */
  chama_name?: string | null;
};

/** `912345678903` → `9123 4567 8903` (easier to read out and type on a phone). */
export function groupControlNumber(number: string): string {
  return number.replace(/(\d{4})(?=\d)/g, "$1 ");
}

/** Mirrors the backend check: 12 digits after stripping spaces and dashes. */
export function looksLikeControlNumber(raw: string): boolean {
  return /^\d{12}$/.test(raw.replace(/[\s-]/g, ""));
}
