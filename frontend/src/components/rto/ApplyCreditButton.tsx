"use client";

import { useActionState } from "react";

import type { AgreementFormState } from "@/app/admin/agreements/actions";

import { FormError, FormSuccess } from "../ui";

type Action = (prev: AgreementFormState, formData: FormData) => Promise<AgreementFormState>;

/** Apply the tenant's whole unapplied credit to this agreement, rent first. */
export function ApplyCreditButton({ action, agreementId }: { action: Action; agreementId: string }) {
  const [state, formAction, pending] = useActionState(action, {});
  return (
    <form action={formAction} className="flex flex-col gap-2">
      <FormError message={state.error} />
      <FormSuccess message={state.success} />
      <input type="hidden" name="agreement_id" value={agreementId} />
      <button
        type="submit"
        disabled={pending}
        className="self-start rounded-md bg-emerald-800 px-4 py-2 font-medium text-white hover:bg-emerald-900 disabled:opacity-60"
      >
        {pending ? "Applying…" : "Apply unapplied credit"}
      </button>
    </form>
  );
}
