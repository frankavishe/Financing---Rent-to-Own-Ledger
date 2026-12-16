"use server";

import { refresh } from "next/cache";
import { redirect } from "next/navigation";

import { apiFetch, errorMessage } from "@/lib/api";
import type { ChamaFormState, Payee } from "@/lib/chama-types";
import { getSessionToken } from "@/lib/session";

const str = (fd: FormData, key: string) => String(fd.get(key) ?? "").trim();
const enc = encodeURIComponent;

async function requireToken(): Promise<string> {
  const token = await getSessionToken();
  if (!token) redirect("/login");
  return token;
}

export async function addPayeeAction(
  _prev: ChamaFormState,
  formData: FormData,
): Promise<ChamaFormState> {
  const token = await requireToken();
  const fields = {
    name: str(formData, "name"),
    kind: str(formData, "kind"),
    destination_kind: str(formData, "destination_kind"),
    destination: str(formData, "destination"),
  };
  try {
    const payee = await apiFetch<Payee>("/payees", { method: "POST", token, body: fields });
    refresh();
    return {
      success: `Added ${payee.name} (${payee.destination_masked}); verify it before it can be paid`,
    };
  } catch (err) {
    return { error: errorMessage(err), fields };
  }
}

export async function verifyPayeeAction(
  _prev: ChamaFormState,
  formData: FormData,
): Promise<ChamaFormState> {
  const token = await requireToken();
  try {
    const payee = await apiFetch<Payee>(`/payees/${enc(str(formData, "payee_id"))}/verify`, {
      method: "POST",
      token,
    });
    refresh();
    return { success: `${payee.name} is verified` };
  } catch (err) {
    return { error: errorMessage(err) };
  }
}

export async function revokePayeeAction(
  _prev: ChamaFormState,
  formData: FormData,
): Promise<ChamaFormState> {
  const token = await requireToken();
  try {
    const payee = await apiFetch<Payee>(`/payees/${enc(str(formData, "payee_id"))}/revoke`, {
      method: "POST",
      token,
      body: { reason: str(formData, "reason") },
    });
    refresh();
    return { success: `${payee.name} is revoked; its pending requests were cancelled` };
  } catch (err) {
    return { error: errorMessage(err) };
  }
}
