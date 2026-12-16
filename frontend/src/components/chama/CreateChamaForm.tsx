"use client";

import { useActionState } from "react";

import { Field, FormError, FormSuccess, inputClass } from "../ui";
import type { ChamaAction } from "./types";

/** Platform admins: a new Chama with at least 3 admins and a quorum. */
export function CreateChamaForm({ action }: { action: ChamaAction }) {
  const [state, formAction, pending] = useActionState(action, {});
  const f = state.fields ?? {};
  return (
    <form action={formAction} className="flex flex-col gap-3">
      <FormError message={state.error} />
      <FormSuccess message={state.success} />
      <Field label="Name" name="name" defaultValue={f.name ?? ""} required maxLength={120} />
      <label className="flex flex-col gap-1 text-sm">
        <span className="font-medium text-stone-800">Admin phones (one per line)</span>
        <textarea
          name="admin_phones"
          rows={4}
          defaultValue={f.admin_phones ?? ""}
          placeholder={"0756 000 101\n0756 000 102\n0756 000 103"}
          className={inputClass}
        />
        <span className="text-xs text-stone-500">
          At least 3. Each must already have the Chama admin role.
        </span>
      </label>
      <Field
        label="Quorum"
        name="quorum"
        type="number"
        min={2}
        defaultValue={f.quorum ?? "2"}
        hint="Approvals needed for a payout: at least 2 and at most the number of admins minus 1."
      />
      <button
        type="submit"
        disabled={pending}
        className="self-start rounded-md bg-emerald-800 px-4 py-2 font-medium text-white hover:bg-emerald-900 disabled:opacity-60"
      >
        {pending ? "Creating…" : "Create Chama"}
      </button>
    </form>
  );
}
