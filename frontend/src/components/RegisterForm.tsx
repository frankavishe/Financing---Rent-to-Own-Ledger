"use client";

import { useActionState } from "react";

import type { FormState } from "@/app/(auth)/actions";

import { Field, FormError, SubmitButton } from "./ui";

type Action = (prev: FormState, formData: FormData) => Promise<FormState>;

// Only self-service roles. Lender / chama admin / platform admin are granted by an operator.
export const SELF_SERVICE_ROLES = [
  { value: "tenant", label: "Tenant (rent-to-own)" },
  { value: "landlord", label: "Landlord / developer" },
  { value: "chama_member", label: "Chama member" },
] as const;

export function RegisterForm({ action }: { action: Action }) {
  const [state, formAction, pending] = useActionState(action, {});
  const f = state.fields ?? {};
  return (
    <form action={formAction} className="flex flex-col gap-4">
      <FormError message={state.error} />
      <Field
        label="Full name"
        name="full_name"
        autoComplete="name"
        minLength={2}
        maxLength={120}
        defaultValue={f.full_name}
        required
      />
      <Field
        label="Phone number"
        name="phone"
        type="tel"
        autoComplete="tel"
        placeholder="0712 345 678"
        hint="Tanzanian mobile number (Vodacom, Airtel, Yas, Halotel, TTCL)"
        defaultValue={f.phone}
        required
      />
      <Field
        label="Password"
        name="password"
        type="password"
        autoComplete="new-password"
        minLength={8}
        maxLength={128}
        hint="At least 8 characters"
        required
      />
      <label className="flex flex-col gap-1 text-sm">
        <span className="font-medium text-stone-800">I am a…</span>
        <select
          name="role"
          defaultValue={f.role ?? "tenant"}
          key={f.role}
          className="rounded-md border border-stone-300 bg-white px-3 py-2 text-base text-stone-900"
        >
          {SELF_SERVICE_ROLES.map((r) => (
            <option key={r.value} value={r.value}>
              {r.label}
            </option>
          ))}
        </select>
      </label>
      <SubmitButton pending={pending}>Create account</SubmitButton>
    </form>
  );
}
