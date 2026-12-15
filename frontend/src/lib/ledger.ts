import "server-only";

import { redirect } from "next/navigation";

import { ApiError, apiFetch } from "./api";
import type { Account, EntryPage, Statement, TrialBalance } from "./ledger-types";
import { getSessionToken } from "./session";

/** Authenticated GET against the ledger API; an expired session goes to /login. */
async function ledgerGet<T>(path: string): Promise<T> {
  const token = await getSessionToken();
  if (!token) redirect("/login");
  try {
    return await apiFetch<T>(path, { token });
  } catch (err) {
    if (err instanceof ApiError && err.status === 401) redirect("/login");
    throw err;
  }
}

export const listAccounts = () => ledgerGet<Account[]>("/ledger/accounts");

/** null when the account does not exist or is not visible to this user. */
export async function getStatement(id: string, limit = 50, offset = 0): Promise<Statement | null> {
  try {
    return await ledgerGet<Statement>(
      `/ledger/accounts/${encodeURIComponent(id)}?limit=${limit}&offset=${offset}`,
    );
  } catch (err) {
    if (err instanceof ApiError && (err.status === 404 || err.status === 422)) return null;
    throw err;
  }
}

export const listEntries = (limit = 20) => ledgerGet<EntryPage>(`/ledger/entries?limit=${limit}`);

export const getTrialBalance = () => ledgerGet<TrialBalance>("/ledger/trial-balance");
