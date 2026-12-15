"use client";

import { useActionState } from "react";

import type { FormState } from "@/app/(auth)/actions";

import { Field, FormError, SubmitButton } from "./ui";

type Action = (prev: FormState, formData: FormData) => Promise<FormState>;

export function LoginForm({ action }: { action: Action }) {
  const [state, formAction, pending] = useActionState(action, {});
  return (
    <form action={formAction} className="flex flex-col gap-4">
      <FormError message={state.error} />
      <Field
        label="Phone number"
        name="phone"
        type="tel"
        autoComplete="tel"
        placeholder="0712 345 678"
        defaultValue={state.fields?.phone}
        required
      />
      <Field label="Password" name="password" type="password" autoComplete="current-password" required />
      <SubmitButton pending={pending}>Sign in</SubmitButton>
    </form>
  );
}
