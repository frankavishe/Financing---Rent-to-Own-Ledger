"use client";

import { useActionState, useState } from "react";

import type { PaymentsFormState } from "@/app/admin/payments/actions";

import { FormError, FormSuccess, inputClass } from "../ui";

type Action = (prev: PaymentsFormState, formData: FormData) => Promise<PaymentsFormState>;

/** A Chama and its live members, offered as allocation targets (phase 007). */
export type ChamaTarget = {
  id: string;
  name: string;
  members: { user_id: string; name: string }[];
};

/** Inline "Allocate" control for one suspense payment: to a tenant or a Chama member. */
export function AllocateForm({
  action,
  eventId,
  chamas = [],
}: {
  action: Action;
  eventId: string;
  chamas?: ChamaTarget[];
}) {
  const [open, setOpen] = useState(false);
  const [state, formAction, pending] = useActionState(action, {});
  const [target, setTarget] = useState<"tenant" | "chama">(
    state.fields?.target === "chama" ? "chama" : "tenant",
  );
  const [chamaId, setChamaId] = useState(state.fields?.chama_id ?? "");
  const members = chamas.find((c) => c.id === chamaId)?.members ?? [];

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
      <input type="hidden" name="target" value={target} />
      <FormError message={state.error} />
      {chamas.length > 0 ? (
        <select
          aria-label="Allocate to"
          value={target}
          onChange={(e) => setTarget(e.target.value === "chama" ? "chama" : "tenant")}
          className={`${inputClass} w-full min-w-0 text-sm!`}
        >
          <option value="tenant">Tenant</option>
          <option value="chama">Chama member</option>
        </select>
      ) : null}
      {target === "tenant" ? (
        <input
          name="tenant_phone"
          aria-label="Tenant phone"
          placeholder="Tenant phone"
          type="tel"
          defaultValue={state.fields?.tenant_phone}
          className={`${inputClass} w-full min-w-0 text-sm!`}
          required
        />
      ) : (
        <>
          <select
            name="chama_id"
            aria-label="Chama"
            value={chamaId}
            onChange={(e) => setChamaId(e.target.value)}
            className={`${inputClass} w-full min-w-0 text-sm!`}
            required
          >
            <option value="" disabled>
              Choose a Chama
            </option>
            {chamas.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}
              </option>
            ))}
          </select>
          <select
            name="user_id"
            aria-label="Member"
            defaultValue={state.fields?.user_id ?? ""}
            className={`${inputClass} w-full min-w-0 text-sm!`}
            required
            disabled={!chamaId}
          >
            <option value="" disabled>
              Choose a member
            </option>
            {members.map((m) => (
              <option key={m.user_id} value={m.user_id}>
                {m.name}
              </option>
            ))}
          </select>
        </>
      )}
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
