"use server";

import { refresh } from "next/cache";
import { redirect } from "next/navigation";

import { apiFetch, errorMessage } from "@/lib/api";
import { formatTzs, parseTzsInput } from "@/lib/money";
import type { AgreementDetail, Split } from "@/lib/rto-types";
import { getSessionToken } from "@/lib/session";

export type AgreementFormState = {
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

export async function createAgreementAction(
  _prev: AgreementFormState,
  formData: FormData,
): Promise<AgreementFormState> {
  const token = await requireToken();
  const fields = {
    tenant_phone: str(formData, "tenant_phone"),
    landlord_phone: str(formData, "landlord_phone"),
    property_label: str(formData, "property_label"),
    purchase_price: str(formData, "purchase_price"),
    monthly_rent: str(formData, "monthly_rent"),
    start_date: str(formData, "start_date"),
  };
  const price = parseTzsInput(fields.purchase_price);
  const rent = parseTzsInput(fields.monthly_rent);
  if (price === null || rent === null) {
    return { error: "Enter the price and rent in whole shillings", fields };
  }
  try {
    const agreement = await apiFetch<AgreementDetail>("/rto/agreements", {
      method: "POST",
      token,
      body: { ...fields, purchase_price: price, monthly_rent: rent },
    });
    refresh();
    // Names only: the confirmation never repeats a phone number.
    return {
      success: `Agreement created for ${agreement.tenant.name} (${agreement.property_label}) · escrow ${agreement.escrow_account_code}`,
    };
  } catch (err) {
    return { error: errorMessage(err), fields };
  }
}

export async function applyCreditAction(
  _prev: AgreementFormState,
  formData: FormData,
): Promise<AgreementFormState> {
  const token = await requireToken();
  const id = str(formData, "agreement_id");
  try {
    const split = await apiFetch<Split>(
      `/rto/agreements/${encodeURIComponent(id)}/apply-credit`,
      { method: "POST", token },
    );
    refresh();
    return {
      success: `Applied ${formatTzs(split.source_amount)}: rent ${formatTzs(split.rent)}, equity ${formatTzs(split.equity)} · entry #${split.entry_no}`,
    };
  } catch (err) {
    return { error: errorMessage(err) };
  }
}
