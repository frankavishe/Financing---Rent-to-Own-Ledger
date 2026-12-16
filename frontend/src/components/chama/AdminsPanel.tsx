"use client";

import { useActionState } from "react";

import type { Party } from "@/lib/chama-types";

import { FormError, FormSuccess, inputClass } from "../ui";
import type { ChamaAction } from "./types";

/** Platform admins: a Chama's admins and quorum (2 ≤ quorum ≤ admins − 1). */
export function AdminsPanel({
  chamaId,
  admins,
  quorum,
  addAction,
  removeAction,
  quorumAction,
}: {
  chamaId: string;
  admins: Party[];
  quorum: number;
  addAction: ChamaAction;
  removeAction: ChamaAction;
  quorumAction: ChamaAction;
}) {
  const [addState, addFormAction, adding] = useActionState(addAction, {});
  const [removeState, removeFormAction, removing] = useActionState(removeAction, {});
  const [quorumState, quorumFormAction, saving] = useActionState(quorumAction, {});
  const canRemove = admins.length - 1 >= quorum + 1;
  return (
    <div className="flex flex-col gap-4">
      <FormError message={removeState.error} />
      <FormSuccess message={removeState.success} />
      <ul className="divide-y divide-stone-100 text-sm" aria-label="Admins">
        {admins.map((a) => (
          <li key={a.user_id} className="flex items-center justify-between py-2">
            <span>{a.name}</span>
            {canRemove ? (
              <form action={removeFormAction}>
                <input type="hidden" name="chama_id" value={chamaId} />
                <input type="hidden" name="user_id" value={a.user_id} />
                <button
                  type="submit"
                  disabled={removing}
                  className="text-sm text-red-800 hover:underline disabled:opacity-60"
                >
                  Remove {a.name}
                </button>
              </form>
            ) : null}
          </li>
        ))}
      </ul>
      {canRemove ? null : (
        <p className="text-xs text-stone-500">
          An admin can be removed only while at least quorum + 1 admins remain.
        </p>
      )}
      <form action={addFormAction} className="flex flex-col gap-2">
        <FormError message={addState.error} />
        <FormSuccess message={addState.success} />
        <input type="hidden" name="chama_id" value={chamaId} />
        <label className="flex flex-col gap-1 text-sm">
          <span className="font-medium text-stone-800">Add an admin by phone</span>
          <input name="phone" type="tel" placeholder="0756 000 104" className={inputClass} />
        </label>
        <button
          type="submit"
          disabled={adding}
          className="self-start rounded-md border border-stone-300 px-3 py-1.5 text-sm hover:bg-stone-100 disabled:opacity-60"
        >
          {adding ? "Adding…" : "Add admin"}
        </button>
      </form>
      <form action={quorumFormAction} className="flex flex-col gap-2">
        <FormError message={quorumState.error} />
        <FormSuccess message={quorumState.success} />
        <input type="hidden" name="chama_id" value={chamaId} />
        <label className="flex flex-col gap-1 text-sm">
          <span className="font-medium text-stone-800">Quorum</span>
          <input
            name="quorum"
            type="number"
            min={2}
            max={Math.max(2, admins.length - 1)}
            defaultValue={quorum}
            className={`${inputClass} w-24`}
          />
          <span className="text-xs text-stone-500">
            Approvals needed, between 2 and {admins.length - 1}. The requester never counts.
          </span>
        </label>
        <button
          type="submit"
          disabled={saving}
          className="self-start rounded-md border border-stone-300 px-3 py-1.5 text-sm hover:bg-stone-100 disabled:opacity-60"
        >
          {saving ? "Saving…" : "Set quorum"}
        </button>
      </form>
    </div>
  );
}
