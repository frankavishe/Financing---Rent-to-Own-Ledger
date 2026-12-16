"use server";

import { refresh } from "next/cache";
import { redirect } from "next/navigation";

import { apiFetch, errorMessage } from "@/lib/api";
import type { ChamaDetail, ChamaFormState } from "@/lib/chama-types";
import { getSessionToken } from "@/lib/session";

const str = (fd: FormData, key: string) => String(fd.get(key) ?? "").trim();

export async function createChamaAction(
  _prev: ChamaFormState,
  formData: FormData,
): Promise<ChamaFormState> {
  const token = await getSessionToken();
  if (!token) redirect("/login");
  const fields = {
    name: str(formData, "name"),
    admin_phones: str(formData, "admin_phones"),
    quorum: str(formData, "quorum"),
  };
  const phones = fields.admin_phones
    .split(/[\n,;]+/)
    .map((p) => p.trim())
    .filter(Boolean);
  if (phones.length < 3) return { error: "A Chama needs at least 3 admins", fields };
  if (!/^\d{1,2}$/.test(fields.quorum)) {
    return { error: "The quorum must be a whole number", fields };
  }
  try {
    const chama = await apiFetch<ChamaDetail>("/chama", {
      method: "POST",
      token,
      body: { name: fields.name, admin_phones: phones, quorum: Number(fields.quorum) },
    });
    refresh();
    // Names only: the confirmation never repeats a phone number.
    return {
      success: `Created ${chama.name}: ${chama.quorum} of ${chama.admin_count} admins must approve each payout`,
    };
  } catch (err) {
    return { error: errorMessage(err), fields };
  }
}
