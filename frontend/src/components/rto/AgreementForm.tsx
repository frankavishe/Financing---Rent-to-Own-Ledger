"use client";

import { useActionState, useState } from "react";

import type { AgreementFormState } from "@/app/admin/agreements/actions";
import { formatTzs, parseTzsInput } from "@/lib/money";

import { Field, FormError, FormSuccess } from "../ui";

type Action = (prev: AgreementFormState, formData: FormData) => Promise<AgreementFormState>;

/** Create a rent-to-own agreement. Terms cannot be edited afterwards. */
export function AgreementForm({ action }: { action: Action }) {
  const [state, formAction, pending] = useActionState(action, {});
  const f = state.fields ?? {};
  const [tenantPhone, setTenantPhone] = useState(f.tenant_phone ?? "");
  const [landlordPhone, setLandlordPhone] = useState(f.landlord_phone ?? "");
  const [label, setLabel] = useState(f.property_label ?? "");
  const [priceText, setPriceText] = useState(f.purchase_price ?? "");
  const [rentText, setRentText] = useState(f.monthly_rent ?? "");
  const [start, setStart] = useState(f.start_date ?? "");
  const [graceText, setGraceText] = useState(f.grace_days ?? "7");
  const [feeText, setFeeText] = useState(f.late_fee_pct ?? "5.00");
  const [defaultText, setDefaultText] = useState(f.default_after_months ?? "3");

  const price = parseTzsInput(priceText);
  const rent = parseTzsInput(rentText);
  const rentTooHigh = price !== null && rent !== null && rent >= price;
  const graceOk = wholeInRange(graceText, 0, 28);
  const feeOk = feePctOk(feeText);
  const defaultOk = wholeInRange(defaultText, 1, 12);
  const ready =
    tenantPhone.trim() !== "" &&
    landlordPhone.trim() !== "" &&
    label.trim().length >= 3 &&
    price !== null &&
    rent !== null &&
    !rentTooHigh &&
    start !== "" &&
    graceOk &&
    feeOk &&
    defaultOk;

  return (
    <form action={formAction} className="flex flex-col gap-3">
      <FormError message={state.error} />
      <FormSuccess message={state.success} />
      <div className="grid gap-3 sm:grid-cols-2">
        <Field
          label="Tenant phone"
          name="tenant_phone"
          inputMode="tel"
          value={tenantPhone}
          onChange={(e) => setTenantPhone(e.target.value)}
          placeholder="0712 345 678"
          required
        />
        <Field
          label="Landlord phone"
          name="landlord_phone"
          inputMode="tel"
          value={landlordPhone}
          onChange={(e) => setLandlordPhone(e.target.value)}
          placeholder="0754 222 333"
          required
        />
      </div>
      <Field
        label="Property"
        name="property_label"
        value={label}
        onChange={(e) => setLabel(e.target.value)}
        placeholder="Kigamboni plot 12, house B"
        minLength={3}
        maxLength={120}
        required
      />
      <div className="grid gap-3 sm:grid-cols-3">
        <Field
          label="Purchase price (TZS)"
          name="purchase_price"
          inputMode="numeric"
          value={priceText}
          onChange={(e) => setPriceText(e.target.value)}
          placeholder="60,000,000"
          hint={price !== null ? formatTzs(price) : "Whole shillings only"}
          required
        />
        <Field
          label="Monthly rent (TZS)"
          name="monthly_rent"
          inputMode="numeric"
          value={rentText}
          onChange={(e) => setRentText(e.target.value)}
          placeholder="200,000"
          hint={
            rentTooHigh
              ? "Rent must be less than the purchase price"
              : rent !== null
                ? formatTzs(rent)
                : "Whole shillings only"
          }
          required
        />
        <Field
          label="Start date"
          name="start_date"
          type="date"
          value={start}
          onChange={(e) => setStart(e.target.value)}
          hint="First month's rent is due on this date"
          required
        />
      </div>
      <div className="grid gap-3 sm:grid-cols-3">
        <Field
          label="Grace period (days)"
          name="grace_days"
          inputMode="numeric"
          value={graceText}
          onChange={(e) => setGraceText(e.target.value)}
          hint={graceOk ? "Days after the due date before rent is late" : "0–28 days"}
          required
        />
        <Field
          label="Late fee (%)"
          name="late_fee_pct"
          inputMode="decimal"
          value={feeText}
          onChange={(e) => setFeeText(e.target.value)}
          hint={
            feeOk
              ? "Of the rent unpaid at the grace deadline, once a month"
              : "0.00–25.00, at most 2 decimals"
          }
          required
        />
        <Field
          label="Default after (late months)"
          name="default_after_months"
          inputMode="numeric"
          value={defaultText}
          onChange={(e) => setDefaultText(e.target.value)}
          hint={defaultOk ? "Then an admin may convert or forfeit" : "1–12 months"}
          required
        />
      </div>
      <p className="text-xs text-stone-500">
        Terms cannot be changed once the agreement is created.
      </p>
      <button
        type="submit"
        disabled={pending || !ready}
        className="rounded-md bg-emerald-800 px-4 py-2 font-medium text-white hover:bg-emerald-900 disabled:opacity-60"
      >
        {pending ? "Please wait…" : "Create agreement"}
      </button>
    </form>
  );
}

function wholeInRange(text: string, low: number, high: number): boolean {
  if (!/^\d{1,3}$/.test(text.trim())) return false;
  const n = Number(text.trim());
  return n >= low && n <= high;
}

/** Mirrors the API rule: up to 2 digits, at most 2 decimals, 0.00–25.00. */
function feePctOk(text: string): boolean {
  const t = text.trim();
  if (!/^\d{1,2}(\.\d{1,2})?$/.test(t)) return false;
  return Number(t) <= 25;
}
