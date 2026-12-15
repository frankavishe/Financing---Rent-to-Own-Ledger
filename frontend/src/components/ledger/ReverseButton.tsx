"use client";

import { useActionState, useState } from "react";

import type { LedgerFormState } from "@/app/admin/ledger/actions";

import { FormError, FormSuccess, inputClass } from "../ui";

type Action = (prev: LedgerFormState, formData: FormData) => Promise<LedgerFormState>;

/** Reverse an entry: reveals a reason input, then posts the reversal (no browser dialogs). */
export function ReverseButton({
  action,
  entryId,
  entryNo,
}: {
  action: Action;
  entryId: string;
  entryNo: number;
}) {
  const [open, setOpen] = useState(false);
  const [state, formAction, pending] = useActionState(action, {});

  if (state.success) return <FormSuccess message={state.success} />;
  if (!open) {
    return (
      <button
        type="button"
        onClick={() => setOpen(true)}
        className="rounded-md border border-stone-300 px-2 py-1 text-xs hover:bg-stone-100"
      >
        Reverse
      </button>
    );
  }
  return (
    <form action={formAction} className="flex flex-col gap-2">
      <FormError message={state.error} />
      <input type="hidden" name="entry_id" value={entryId} />
      <input
        name="reason"
        aria-label={`Reason for reversing entry #${entryNo}`}
        placeholder="Reason, e.g. posted to wrong tenant"
        minLength={3}
        maxLength={200}
        defaultValue={state.fields?.reason}
        className={`${inputClass} text-sm`}
        required
      />
      <div className="flex gap-2">
        <button
          type="submit"
          disabled={pending}
          className="rounded-md bg-red-800 px-2 py-1 text-xs font-medium text-white hover:bg-red-900 disabled:opacity-60"
        >
          {pending ? "Reversing…" : `Reverse #${entryNo}`}
        </button>
        <button
          type="button"
          onClick={() => setOpen(false)}
          className="rounded-md px-2 py-1 text-xs text-stone-600 hover:bg-stone-100"
        >
          Cancel
        </button>
      </div>
    </form>
  );
}
