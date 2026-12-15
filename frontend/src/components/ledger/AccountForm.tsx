"use client";

import { useActionState } from "react";

import type { LedgerFormState } from "@/app/admin/ledger/actions";
import { ACCOUNT_TYPES } from "@/lib/ledger-types";

import { Field, FormError, FormSuccess, inputClass, SubmitButton } from "../ui";

type Action = (prev: LedgerFormState, formData: FormData) => Promise<LedgerFormState>;

export function AccountForm({ action }: { action: Action }) {
  const [state, formAction, pending] = useActionState(action, {});
  return (
    <form action={formAction} className="flex flex-col gap-3">
      <FormError message={state.error} />
      <FormSuccess message={state.success} />
      <div className="grid gap-3 sm:grid-cols-2">
        <Field
          label="Code"
          name="code"
          placeholder="2100-T1"
          maxLength={32}
          defaultValue={state.fields?.code}
          required
        />
        <label className="flex flex-col gap-1 text-sm">
          <span className="font-medium text-stone-800">Type</span>
          <select name="type" defaultValue={state.fields?.type ?? "liability"} className={inputClass}>
            {ACCOUNT_TYPES.map((t) => (
              <option key={t.value} value={t.value}>
                {t.label}
              </option>
            ))}
          </select>
        </label>
      </div>
      <Field
        label="Name"
        name="name"
        placeholder="Tenant escrow – Amina"
        maxLength={120}
        defaultValue={state.fields?.name}
        required
      />
      <Field
        label="Owner user ID (optional)"
        name="owner_user_id"
        placeholder="UUID of the tenant, landlord or member"
        hint="The owner can see this account and its statement."
        defaultValue={state.fields?.owner_user_id}
      />
      <SubmitButton pending={pending}>Create account</SubmitButton>
    </form>
  );
}
