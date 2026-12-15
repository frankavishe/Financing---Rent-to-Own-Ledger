"use client";

import { useActionState, useState } from "react";

import type { PaymentsFormState } from "@/app/admin/payments/actions";
import { formatTzs, parseTzsInput } from "@/lib/money";
import { looksLikeControlNumber } from "@/lib/payments-types";

import { Field, FormError, FormSuccess } from "../ui";

type Action = (prev: PaymentsFormState, formData: FormData) => Promise<PaymentsFormState>;

/** Development-only: sends a signed mock notification through the real intake path. */
export function SimulateForm({ action }: { action: Action }) {
  const [state, formAction, pending] = useActionState(action, {});
  const [number, setNumber] = useState(state.fields?.control_number ?? "");
  const [amountText, setAmountText] = useState(state.fields?.amount ?? "");
  // All three inputs are controlled so they keep their values after every submission
  // (React resets uncontrolled form inputs after an action); resubmitting the same
  // transaction ID is how the idempotency check is exercised.
  const [txnId, setTxnId] = useState(state.fields?.transaction_id ?? "");
  const amount = parseTzsInput(amountText);
  const ready = number.trim() !== "" && amount !== null;

  return (
    <form action={formAction} className="flex flex-col gap-3">
      <FormError message={state.error} />
      <FormSuccess message={state.success} />
      <Field
        label="Control number (reference)"
        name="control_number"
        value={number}
        onChange={(e) => setNumber(e.target.value)}
        placeholder="9123 4567 8903"
        hint={
          number.trim() && !looksLikeControlNumber(number)
            ? "Not a 12-digit number: this payment will go to suspense."
            : "An unknown or mistyped number goes to suspense."
        }
        required
      />
      <Field
        label="Amount (TZS)"
        name="amount"
        inputMode="numeric"
        value={amountText}
        onChange={(e) => setAmountText(e.target.value)}
        placeholder="250,000"
        hint={amount !== null ? formatTzs(amount) : "Whole shillings only"}
        required
      />
      <Field
        label="Transaction ID (optional)"
        name="transaction_id"
        placeholder="SIM-… (re-use one to test idempotency)"
        hint="Leave empty for a new random ID each time."
        maxLength={50}
        value={txnId}
        onChange={(e) => setTxnId(e.target.value)}
      />
      <button
        type="submit"
        disabled={pending || !ready}
        className="rounded-md bg-emerald-800 px-4 py-2 font-medium text-white hover:bg-emerald-900 disabled:opacity-60"
      >
        {pending ? "Please wait…" : "Simulate payment"}
      </button>
    </form>
  );
}
