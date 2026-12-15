// Shapes of the /ledger API (specs/002-double-entry-ledger/contracts/api.md).
// Kept free of server-only imports so client components can use the types.
import type { Money } from "./money";

export type AccountType = "asset" | "liability" | "equity" | "income" | "expense";
export type Side = "D" | "C";

export const ACCOUNT_TYPES: { value: AccountType; label: string }[] = [
  { value: "asset", label: "Asset" },
  { value: "liability", label: "Liability" },
  { value: "equity", label: "Equity" },
  { value: "income", label: "Income" },
  { value: "expense", label: "Expense" },
];

export type Account = {
  id: string;
  code: string;
  name: string;
  type: AccountType;
  currency: "TZS";
  owner_user_id: string | null;
  is_active: boolean;
  created_at: string;
  balance: Money;
};

export type Posting = {
  account_id: string;
  account_code: string;
  account_name: string;
  side: Side;
  amount: Money;
};

export type Entry = {
  id: string;
  entry_no: number;
  posted_at: string;
  description: string;
  source_type: "manual_adjustment" | "reversal" | string;
  source_ref: string;
  reverses_entry_id: string | null;
  reversed_by_entry_id: string | null;
  actor_type: string;
  actor_id: string | null;
  total: Money;
  postings: Posting[];
};

export type EntryPage = { items: Entry[]; total: number; limit: number; offset: number };

export type StatementLine = {
  entry_id: string;
  entry_no: number;
  posted_at: string;
  description: string;
  side: Side;
  amount: Money;
  running_balance: Money;
};

export type Statement = {
  account: Account;
  lines: StatementLine[];
  total_lines: number;
  limit: number;
  offset: number;
};

export type TrialBalance = {
  rows: {
    account_id: string;
    code: string;
    name: string;
    type: AccountType;
    debits: Money;
    credits: Money;
    balance: Money;
  }[];
  total_debits: Money;
  total_credits: Money;
  balanced: boolean;
};

/** Minimal account info passed to client forms. */
export type AccountOption = Pick<Account, "id" | "code" | "name" | "type" | "is_active">;
