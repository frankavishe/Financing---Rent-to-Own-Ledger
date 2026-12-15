"use client";

import { useActionState } from "react";

import type { PaymentsFormState } from "@/app/admin/payments/actions";

import { Field, FormError, FormSuccess, SubmitButton } from "../ui";

type Action = (prev: PaymentsFormState, formData: FormData) => Promise<PaymentsFormState>;

export function IssueForm({ action }: { action: Action }) {
  const [state, formAction, pending] = useActionState(action, {});
  return (
    <form action={formAction} className="flex flex-col gap-3">
      <FormError message={state.error} />
      <FormSuccess message={state.success} />
      <Field
        label="Tenant phone"
        name="phone"
        type="tel"
        inputMode="tel"
        placeholder="0712 345 678"
        hint="Issuing again returns the tenant's existing number."
        defaultValue={state.fields?.phone}
        required
      />
      <SubmitButton pending={pending}>Issue control number</SubmitButton>
    </form>
  );
}
