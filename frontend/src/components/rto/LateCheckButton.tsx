"use client";

import { useActionState } from "react";

import type { AgreementFormState } from "@/app/admin/agreements/actions";

import { FormError, FormSuccess } from "../ui";

type Action = (prev: AgreementFormState, formData: FormData) => Promise<AgreementFormState>;

/** Charge every late fee that is due across all active agreements (safe to repeat). */
export function LateCheckButton({ action }: { action: Action }) {
  const [state, formAction, pending] = useActionState(action, {});
  return (
    <form action={formAction} className="flex flex-col gap-2">
      <FormError message={state.error} />
      <FormSuccess message={state.success} />
      <button
        type="submit"
        disabled={pending}
        className="self-start rounded-md border border-emerald-800 px-4 py-2 font-medium text-emerald-900 hover:bg-emerald-50 disabled:opacity-60"
      >
        {pending ? "Checking…" : "Check lateness now"}
      </button>
    </form>
  );
}
