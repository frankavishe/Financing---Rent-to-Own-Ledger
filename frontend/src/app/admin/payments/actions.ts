"use server";

import { refresh } from "next/cache";
import { redirect } from "next/navigation";

import { apiFetch, errorMessage } from "@/lib/api";
import { parseTzsInput } from "@/lib/money";
import {
  type ControlNumber,
  groupControlNumber,
  type IngestResult,
  type PaymentEvent,
} from "@/lib/payments-types";
import { getSessionToken } from "@/lib/session";

export type PaymentsFormState = {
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

export async function issueControlNumberAction(
  _prev: PaymentsFormState,
  formData: FormData,
): Promise<PaymentsFormState> {
  const token = await requireToken();
  const phone = str(formData, "phone");
  try {
    const control = await apiFetch<ControlNumber>("/payments/control-numbers", {
      method: "POST",
      token,
      body: { phone },
    });
    refresh();
    // The tenant's name is shown, never their phone number.
    return {
      success: `${control.tenant_name}: control number ${groupControlNumber(control.number)} (receipts ${control.receipts_account_code})`,
    };
  } catch (err) {
    return { error: errorMessage(err), fields: { phone } };
  }
}

function describeIngest(result: IngestResult): string {
  const split = result.split_entry_no ? ` · rent-to-own split #${result.split_entry_no}` : "";
  const entry = (result.entry_no ? ` · entry #${result.entry_no}` : "") + split;
  if (result.duplicate) {
    return `Already processed (${result.outcome}${entry})${result.mismatch ? " · content differed from the original" : ""}`;
  }
  const label = { matched: "Matched to tenant", suspense: "Sent to suspense", rejected: "Rejected" };
  return `${label[result.outcome]}${entry}`;
}

export async function simulatePaymentAction(
  _prev: PaymentsFormState,
  formData: FormData,
): Promise<PaymentsFormState> {
  const token = await requireToken();
  const fields = {
    control_number: str(formData, "control_number"),
    amount: str(formData, "amount"),
    transaction_id: str(formData, "transaction_id"),
  };
  const amount = parseTzsInput(fields.amount);
  if (amount === null) return { error: "Enter the amount in whole shillings", fields };
  try {
    const result = await apiFetch<IngestResult>("/payments/simulate", {
      method: "POST",
      token,
      body: {
        control_number: fields.control_number,
        amount,
        transaction_id: fields.transaction_id || null,
      },
    });
    refresh();
    return { success: describeIngest(result) };
  } catch (err) {
    return { error: errorMessage(err), fields };
  }
}

export async function allocatePaymentAction(
  _prev: PaymentsFormState,
  formData: FormData,
): Promise<PaymentsFormState> {
  const token = await requireToken();
  const eventId = str(formData, "event_id");
  if (str(formData, "target") === "chama") return allocateToChama(token, eventId, formData);
  const fields = { tenant_phone: str(formData, "tenant_phone"), note: str(formData, "note") };
  try {
    const event = await apiFetch<PaymentEvent>(
      `/payments/events/${encodeURIComponent(eventId)}/allocate`,
      { method: "POST", token, body: fields },
    );
    refresh();
    const split = event.split_entry_no ? ` · rent-to-own split #${event.split_entry_no}` : "";
    return { success: `Allocated with entry #${event.allocation_entry_no}${split}` };
  } catch (err) {
    return { error: errorMessage(err), fields };
  }
}

/** Phase 007: credit a suspense payment to a Chama member's contribution. */
async function allocateToChama(
  token: string,
  eventId: string,
  formData: FormData,
): Promise<PaymentsFormState> {
  const fields = {
    target: "chama",
    chama_id: str(formData, "chama_id"),
    user_id: str(formData, "user_id"),
    note: str(formData, "note"),
  };
  if (!fields.chama_id || !fields.user_id) {
    return { error: "Choose a Chama and one of its members", fields };
  }
  try {
    const event = await apiFetch<PaymentEvent>(
      `/payments/events/${encodeURIComponent(eventId)}/allocate-chama`,
      {
        method: "POST",
        token,
        body: { chama_id: fields.chama_id, user_id: fields.user_id, note: fields.note },
      },
    );
    refresh();
    return { success: `Allocated to the Chama pool with entry #${event.allocation_entry_no}` };
  } catch (err) {
    return { error: errorMessage(err), fields };
  }
}
