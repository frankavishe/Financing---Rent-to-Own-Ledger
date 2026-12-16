"use client";

import { useActionState } from "react";

import type { Payee } from "@/lib/chama-types";
import { formatTzs, type Money } from "@/lib/money";

import { Field, FormError, FormSuccess, inputClass } from "../ui";
import type { ChamaAction } from "./types";

/** Chama admins: request a payout from the pool to a verified payee. */
export function NewRequestForm({
  chamaId,
  payees,
  available,
  action,
}: {
  chamaId: string;
  payees: Payee[];
  available: Money;
  action: ChamaAction;
}) {
  const [state, formAction, pending] = useActionState(action, {});
  const f = state.fields ?? {};
  if (payees.length === 0) {
    return (
      <p className="text-sm text-stone-500">
        No verified payees yet. A platform admin must add and verify a land seller or surveyor
        first.
      </p>
    );
  }
  return (
    <form action={formAction} className="flex flex-col gap-3">
      <FormError message={state.error} />
      <FormSuccess message={state.success} />
      <input type="hidden" name="chama_id" value={chamaId} />
      <label className="flex flex-col gap-1 text-sm">
        <span className="font-medium text-stone-800">Pay to</span>
        <select name="payee_id" defaultValue={f.payee_id ?? ""} className={inputClass} required>
          <option value="" disabled>
            Choose a verified payee
          </option>
          {payees.map((p) => (
            <option key={p.id} value={p.id}>
              {p.name} ({p.destination_masked})
            </option>
          ))}
        </select>
      </label>
      <Field
        label="Amount (TZS)"
        name="amount"
        inputMode="numeric"
        defaultValue={f.amount ?? ""}
        required
        hint={`Available now: ${formatTzs(available)}`}
      />
      <Field
        label="Purpose"
        name="purpose"
        defaultValue={f.purpose ?? ""}
        required
        maxLength={500}
        hint="For example: Deposit on 20 acres, Kibaha"
      />
      <button
        type="submit"
        disabled={pending}
        className="self-start rounded-md bg-emerald-800 px-4 py-2 font-medium text-white hover:bg-emerald-900 disabled:opacity-60"
      >
        {pending ? "Requesting…" : "Request payout"}
      </button>
    </form>
  );
}
