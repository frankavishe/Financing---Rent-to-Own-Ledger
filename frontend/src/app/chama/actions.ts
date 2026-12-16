"use server";

import { refresh } from "next/cache";
import { redirect } from "next/navigation";

import { apiFetch, errorMessage } from "@/lib/api";
import { decisionErrorMessage } from "@/lib/chama-messages";
import type {
  ChamaDetail,
  ChamaFormState,
  DisbursementRequest,
  OtpSent,
} from "@/lib/chama-types";
import { formatDarTime, formatTzs, parseTzsInput } from "@/lib/money";
import { getSessionToken } from "@/lib/session";

const str = (fd: FormData, key: string) => String(fd.get(key) ?? "").trim();
const enc = encodeURIComponent;

async function requireToken(): Promise<string> {
  const token = await getSessionToken();
  if (!token) redirect("/login");
  return token;
}

function outcome(r: DisbursementRequest): string {
  if (r.status === "executed") {
    return `Quorum reached: ${formatTzs(r.amount)} paid out to ${r.payee.name}${r.entry_no ? ` · entry #${r.entry_no}` : ""}`;
  }
  if (r.status === "rejected") return "Request rejected: the quorum can no longer be reached";
  return `Recorded: ${r.approvals} of ${r.quorum} approvals`;
}

// ---- membership (Chama admins) ----

export async function addMemberAction(
  _prev: ChamaFormState,
  formData: FormData,
): Promise<ChamaFormState> {
  const token = await requireToken();
  const id = str(formData, "chama_id");
  const phone = str(formData, "phone");
  if (!phone) return { error: "Enter the member's phone number" };
  try {
    const chama = await apiFetch<ChamaDetail>(`/chama/${enc(id)}/members`, {
      method: "POST",
      token,
      body: { phone },
    });
    refresh();
    // Names only: the confirmation never repeats the phone number.
    return { success: `Member added; ${chama.member_count} members now` };
  } catch (err) {
    return { error: errorMessage(err), fields: { phone } };
  }
}

export async function removeMemberAction(
  _prev: ChamaFormState,
  formData: FormData,
): Promise<ChamaFormState> {
  const token = await requireToken();
  const id = str(formData, "chama_id");
  const userId = str(formData, "user_id");
  try {
    const chama = await apiFetch<ChamaDetail>(
      `/chama/${enc(id)}/members/${enc(userId)}/remove`,
      { method: "POST", token, body: {} },
    );
    refresh();
    return { success: `Member removed; ${chama.member_count} members now` };
  } catch (err) {
    return { error: errorMessage(err) };
  }
}

// ---- admins and quorum (platform admins) ----

export async function addAdminAction(
  _prev: ChamaFormState,
  formData: FormData,
): Promise<ChamaFormState> {
  const token = await requireToken();
  const id = str(formData, "chama_id");
  const phone = str(formData, "phone");
  if (!phone) return { error: "Enter the admin's phone number" };
  try {
    const chama = await apiFetch<ChamaDetail>(`/chama/${enc(id)}/admins`, {
      method: "POST",
      token,
      body: { phone },
    });
    refresh();
    return { success: `Admin added; ${chama.admin_count} admins now` };
  } catch (err) {
    return { error: errorMessage(err), fields: { phone } };
  }
}

export async function removeAdminAction(
  _prev: ChamaFormState,
  formData: FormData,
): Promise<ChamaFormState> {
  const token = await requireToken();
  const id = str(formData, "chama_id");
  const userId = str(formData, "user_id");
  try {
    const chama = await apiFetch<ChamaDetail>(
      `/chama/${enc(id)}/admins/${enc(userId)}/remove`,
      { method: "POST", token, body: {} },
    );
    refresh();
    return { success: `Admin removed; ${chama.admin_count} admins now` };
  } catch (err) {
    return { error: errorMessage(err) };
  }
}

export async function setQuorumAction(
  _prev: ChamaFormState,
  formData: FormData,
): Promise<ChamaFormState> {
  const token = await requireToken();
  const id = str(formData, "chama_id");
  const raw = str(formData, "quorum");
  if (!/^\d{1,2}$/.test(raw)) return { error: "The quorum must be a whole number" };
  try {
    const chama = await apiFetch<ChamaDetail>(`/chama/${enc(id)}/quorum`, {
      method: "POST",
      token,
      body: { quorum: Number(raw) },
    });
    refresh();
    return { success: `Quorum is now ${chama.quorum} of ${chama.admin_count}` };
  } catch (err) {
    return { error: errorMessage(err) };
  }
}

// ---- disbursements (Chama admins) ----

export async function createRequestAction(
  _prev: ChamaFormState,
  formData: FormData,
): Promise<ChamaFormState> {
  const token = await requireToken();
  const id = str(formData, "chama_id");
  const fields = {
    payee_id: str(formData, "payee_id"),
    amount: str(formData, "amount"),
    purpose: str(formData, "purpose"),
  };
  const amount = parseTzsInput(fields.amount);
  if (amount === null) return { error: "Enter the amount in whole shillings", fields };
  if (!fields.payee_id) return { error: "Choose a verified payee", fields };
  try {
    const r = await apiFetch<DisbursementRequest>(`/chama/${enc(id)}/requests`, {
      method: "POST",
      token,
      body: { payee_id: fields.payee_id, amount, purpose: fields.purpose },
    });
    refresh();
    return {
      success: `Requested ${formatTzs(r.amount)} to ${r.payee.name}; it needs ${r.quorum} approvals from the other admins`,
    };
  } catch (err) {
    return { error: errorMessage(err), fields };
  }
}

export async function requestCodeAction(
  _prev: ChamaFormState,
  formData: FormData,
): Promise<ChamaFormState> {
  const token = await requireToken();
  const id = str(formData, "chama_id");
  const rid = str(formData, "request_id");
  try {
    const sent = await apiFetch<OtpSent>(`/chama/${enc(id)}/requests/${enc(rid)}/otp`, {
      method: "POST",
      token,
    });
    refresh();
    return {
      success: `Code sent by SMS to ${sent.sent_to}; valid until ${formatDarTime(sent.expires_at)}`,
    };
  } catch (err) {
    return { error: errorMessage(err) };
  }
}

async function decide(
  formData: FormData,
  decision: "approve" | "reject",
): Promise<ChamaFormState> {
  const token = await requireToken();
  const id = str(formData, "chama_id");
  const rid = str(formData, "request_id");
  const code = str(formData, "code");
  if (!/^\d{6}$/.test(code)) return { error: "Enter the 6-digit code from your SMS" };
  const body =
    decision === "approve" ? { code } : { code, reason: str(formData, "reason") };
  try {
    const r = await apiFetch<DisbursementRequest>(
      `/chama/${enc(id)}/requests/${enc(rid)}/${decision}`,
      { method: "POST", token, body },
    );
    refresh();
    return { success: outcome(r) };
  } catch (err) {
    return { error: decisionErrorMessage(err) };
  }
}

export async function approveAction(
  _prev: ChamaFormState,
  formData: FormData,
): Promise<ChamaFormState> {
  return decide(formData, "approve");
}

export async function rejectAction(
  _prev: ChamaFormState,
  formData: FormData,
): Promise<ChamaFormState> {
  return decide(formData, "reject");
}

export async function cancelRequestAction(
  _prev: ChamaFormState,
  formData: FormData,
): Promise<ChamaFormState> {
  const token = await requireToken();
  const id = str(formData, "chama_id");
  const rid = str(formData, "request_id");
  try {
    await apiFetch<DisbursementRequest>(`/chama/${enc(id)}/requests/${enc(rid)}/cancel`, {
      method: "POST",
      token,
    });
    refresh();
    return { success: "Request withdrawn; the reserved amount is available again" };
  } catch (err) {
    return { error: errorMessage(err) };
  }
}
