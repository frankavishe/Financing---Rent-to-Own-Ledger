"use server";

import { refresh } from "next/cache";
import { redirect } from "next/navigation";

import { apiFetch, errorMessage } from "@/lib/api";
import { formatTzs, parseTzsInput } from "@/lib/money";
import type { AgreementDetail, LateCheckResult, Split } from "@/lib/rto-types";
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
    grace_days: str(formData, "grace_days"),
    late_fee_pct: str(formData, "late_fee_pct"),
    default_after_months: str(formData, "default_after_months"),
  };
  const price = parseTzsInput(fields.purchase_price);
  const rent = parseTzsInput(fields.monthly_rent);
  if (price === null || rent === null) {
    return { error: "Enter the price and rent in whole shillings", fields };
  }
  const grace = wholeNumber(fields.grace_days);
  const defaultAfter = wholeNumber(fields.default_after_months);
  if (grace === null || defaultAfter === null) {
    return {
      error: "Grace days and the default threshold must be whole numbers",
      fields,
    };
  }
  try {
    const agreement = await apiFetch<AgreementDetail>("/rto/agreements", {
      method: "POST",
      token,
      body: {
        ...fields,
        purchase_price: price,
        monthly_rent: rent,
        grace_days: grace,
        default_after_months: defaultAfter,
      },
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
    const split = await apiFetch<Split>(`/rto/agreements/${encodeURIComponent(id)}/apply-credit`, {
      method: "POST",
      token,
    });
    refresh();
    return {
      success: `Applied ${formatTzs(split.source_amount)}: rent ${formatTzs(split.rent)}, equity ${formatTzs(split.equity)} · entry #${split.entry_no}`,
    };
  } catch (err) {
    return { error: errorMessage(err) };
  }
}

export async function endAgreementAction(
  _prev: AgreementFormState,
  formData: FormData,
): Promise<AgreementFormState> {
  const token = await requireToken();
  const id = str(formData, "agreement_id");
  const outcome = str(formData, "outcome");
  if (outcome !== "converted" && outcome !== "forfeited") {
    return { error: "Choose convert or forfeit" };
  }
  try {
    const agreement = await apiFetch<AgreementDetail>(
      `/rto/agreements/${encodeURIComponent(id)}/end`,
      {
        method: "POST",
        token,
        body: { outcome, reason: str(formData, "reason") },
      },
    );
    refresh();
    const e = agreement.ending;
    return {
      success: e
        ? `Agreement ${e.outcome}: ${formatTzs(e.to_landlord)} to the landlord, ${formatTzs(e.to_tenant)} back to the tenant${e.entry_no ? ` · entry #${e.entry_no}` : ""}`
        : "Agreement ended",
    };
  } catch (err) {
    return { error: errorMessage(err) };
  }
}

/** Takes no input; used with useActionState, which passes (state, formData). */
export async function runLateCheckAction(): Promise<AgreementFormState> {
  const token = await requireToken();
  try {
    const r = await apiFetch<LateCheckResult>("/rto/late-check", {
      method: "POST",
      token,
    });
    refresh();
    return {
      success: `Checked ${r.agreements_checked} agreements: charged ${r.fees_charged} late fees (${formatTzs(r.fee_total)})`,
    };
  } catch (err) {
    return { error: errorMessage(err) };
  }
}

function wholeNumber(text: string): number | null {
  return /^\d{1,3}$/.test(text) ? Number(text) : null;
}
