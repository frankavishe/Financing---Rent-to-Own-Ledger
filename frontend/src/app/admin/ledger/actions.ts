"use server";

import { refresh } from "next/cache";
import { redirect } from "next/navigation";

import { apiFetch, errorMessage } from "@/lib/api";
import type { Account, Entry } from "@/lib/ledger-types";
import { parseTzsInput } from "@/lib/money";
import { getSessionToken } from "@/lib/session";

export type LedgerFormState = {
  error?: string;
  success?: string;
  fields?: Record<string, string>;
};

const str = (fd: FormData, key: string) => String(fd.get(key) ?? "").trim();

async function requireToken(): Promise<string> {
  const token = await getSessionToken();
  if (!token) redirect("/login");
  return token;
}

export async function createAccountAction(
  _prev: LedgerFormState,
  formData: FormData,
): Promise<LedgerFormState> {
  const token = await requireToken();
  const fields = {
    code: str(formData, "code"),
    name: str(formData, "name"),
    type: str(formData, "type"),
    owner_user_id: str(formData, "owner_user_id"),
  };
  try {
    const account = await apiFetch<Account>("/ledger/accounts", {
      method: "POST",
      token,
      body: { ...fields, owner_user_id: fields.owner_user_id || null },
    });
    refresh();
    return { success: `Created account ${account.code}` };
  } catch (err) {
    return { error: errorMessage(err), fields };
  }
}

export async function postEntryAction(
  _prev: LedgerFormState,
  formData: FormData,
): Promise<LedgerFormState> {
  const token = await requireToken();
  const description = str(formData, "description");
  const reference = str(formData, "reference");
  const accountIds = formData.getAll("account_id").map(String);
  const sides = formData.getAll("side").map(String);
  const amounts = formData.getAll("amount").map(String);

  const lines = [];
  for (let i = 0; i < accountIds.length; i++) {
    const amount = parseTzsInput(amounts[i] ?? "");
    if (!accountIds[i] || amount === null) {
      return {
        error: `Line ${i + 1}: choose an account and enter whole shillings`,
        fields: { description, reference },
      };
    }
    lines.push({ account_id: accountIds[i], side: sides[i], amount });
  }

  try {
    const entry = await apiFetch<Entry>("/ledger/entries", {
      method: "POST",
      token,
      body: { description, reference, lines },
    });
    refresh();
    return { success: `Posted entry #${entry.entry_no} (${entry.source_ref})` };
  } catch (err) {
    return { error: errorMessage(err), fields: { description, reference } };
  }
}

export async function reverseEntryAction(
  _prev: LedgerFormState,
  formData: FormData,
): Promise<LedgerFormState> {
  const token = await requireToken();
  const entryId = str(formData, "entry_id");
  const reason = str(formData, "reason");
  try {
    const reversal = await apiFetch<Entry>(
      `/ledger/entries/${encodeURIComponent(entryId)}/reverse`,
      { method: "POST", token, body: { reason } },
    );
    refresh();
    return { success: `Reversed with entry #${reversal.entry_no}` };
  } catch (err) {
    return { error: errorMessage(err), fields: { reason } };
  }
}
