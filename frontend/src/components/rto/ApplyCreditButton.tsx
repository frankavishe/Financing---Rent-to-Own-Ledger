"use client";

import { useActionState } from "react";

import type { AgreementFormState } from "@/app/admin/agreements/actions";

import { FormError, FormSuccess } from "../ui";

type Action = (
  prev: AgreementFormState,
  formData: FormData,
) => Promise<AgreementFormState>;

/** Apply a co-buyer's whole unapplied credit (the lead's when no user is given), rent first. */
export function ApplyCreditButton({
  action,
  agreementId,
  userId,
  label = "Apply unapplied credit",
}: {
  action: Action;
  agreementId: string;
  userId?: string;
  label?: string;
}) {
  const [state, formAction, pending] = useActionState(action, {});
  return (
    <form action={formAction} className="flex flex-col gap-2">
      <FormError message={state.error} />
      <FormSuccess message={state.success} />
      <input type="hidden" name="agreement_id" value={agreementId} />
      {userId ? <input type="hidden" name="user_id" value={userId} /> : null}
      <button
        type="submit"
        disabled={pending}
        className="self-start rounded-md bg-emerald-800 px-4 py-2 font-medium text-white hover:bg-emerald-900 disabled:opacity-60"
      >
        {pending ? "Applying…" : label}
      </button>
    </form>
  );
}
