"use client";

import { useActionState, useState } from "react";

import type { PaymentsFormState } from "@/app/admin/payments/actions";

import { FormError, FormSuccess, inputClass } from "../ui";

type Action = (prev: PaymentsFormState, formData: FormData) => Promise<PaymentsFormState>;

/** Inline "Allocate" control for one suspense payment. */
export function AllocateForm({ action, eventId }: { action: Action; eventId: string }) {
  const [open, setOpen] = useState(false);
  const [state, formAction, pending] = useActionState(action, {});

  if (state.success) return <FormSuccess message={state.success} />;
  if (!open) {
    return (
      <button
        type="button"
        onClick={() => setOpen(true)}
        className="rounded-md border border-stone-300 px-2.5 py-1 text-xs hover:bg-stone-100"
      >
        Allocate
      </button>
    );
  }
  return (
    <form action={formAction} className="flex w-44 max-w-full flex-col gap-2">
      <input type="hidden" name="event_id" value={eventId} />
      <FormError message={state.error} />
      <input
        name="tenant_phone"
        aria-label="Tenant phone"
        placeholder="Tenant phone"
        type="tel"
        defaultValue={state.fields?.tenant_phone}
        className={`${inputClass} w-full min-w-0 text-sm!`}
        required
      />
      <input
        name="note"
        aria-label="Allocation note"
        placeholder="Note (why?)"
        minLength={3}
        maxLength={200}
        defaultValue={state.fields?.note}
        className={`${inputClass} w-full min-w-0 text-sm!`}
        required
      />
      <div className="flex gap-2">
        <button
          type="submit"
          disabled={pending}
          className="rounded-md bg-emerald-800 px-3 py-1 text-xs font-medium text-white hover:bg-emerald-900 disabled:opacity-60"
        >
          {pending ? "Allocating…" : "Allocate"}
        </button>
        <button
          type="button"
          onClick={() => setOpen(false)}
          className="rounded-md border border-stone-300 px-3 py-1 text-xs hover:bg-stone-100"
        >
          Cancel
        </button>
      </div>
    </form>
  );
}
