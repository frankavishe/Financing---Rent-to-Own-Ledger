"use client";

import { useActionState } from "react";

import type { MemberRow } from "@/lib/chama-types";
import { formatDarTime, formatTzs } from "@/lib/money";

import { td, tdMoney, th, thRight } from "../ledger/tables";
import { FormError, FormSuccess, inputClass } from "../ui";
import type { ChamaAction } from "./types";

/** Chama admins: members with their contribution totals; add by phone, remove. */
export function MembersPanel({
  chamaId,
  members,
  addAction,
  removeAction,
}: {
  chamaId: string;
  members: MemberRow[];
  addAction: ChamaAction;
  removeAction: ChamaAction;
}) {
  const [addState, addFormAction, adding] = useActionState(addAction, {});
  const [removeState, removeFormAction, removing] = useActionState(removeAction, {});

  return (
    <div className="flex flex-col gap-4">
      <FormError message={removeState.error} />
      <FormSuccess message={removeState.success} />
      {members.length === 0 ? (
        <p className="text-sm text-stone-500">No members yet.</p>
      ) : (
        <table className="w-full" aria-label="Members">
          <thead className="border-b border-stone-200">
            <tr>
              <th className={th}>Name</th>
              <th className={th}>Joined</th>
              <th className={thRight}>Contributed</th>
              <th className={th}>
                <span className="sr-only">Actions</span>
              </th>
            </tr>
          </thead>
          <tbody className="divide-y divide-stone-100">
            {members.map((m, i) => (
              <tr key={`${m.user_id}-${i}`} className={m.removed_at ? "text-stone-400" : ""}>
                <td className={td}>
                  {m.name}
                  {m.removed_at ? <span className="ml-2 text-xs">(removed)</span> : null}
                </td>
                <td className={`${td} whitespace-nowrap`}>{formatDarTime(m.joined_at)}</td>
                <td className={tdMoney}>{formatTzs(m.contribution)}</td>
                <td className={td}>
                  {m.removed_at ? null : (
                    <form action={removeFormAction}>
                      <input type="hidden" name="chama_id" value={chamaId} />
                      <input type="hidden" name="user_id" value={m.user_id} />
                      <button
                        type="submit"
                        disabled={removing}
                        className="text-sm text-red-800 hover:underline disabled:opacity-60"
                      >
                        Remove {m.name}
                      </button>
                    </form>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <form action={addFormAction} className="flex flex-col gap-2">
        <FormError message={addState.error} />
        <FormSuccess message={addState.success} />
        <input type="hidden" name="chama_id" value={chamaId} />
        <label className="flex flex-col gap-1 text-sm">
          <span className="font-medium text-stone-800">Add a member by phone</span>
          <input
            name="phone"
            type="tel"
            defaultValue={addState.fields?.phone ?? ""}
            placeholder="0713 000 201"
            className={inputClass}
          />
          <span className="text-xs text-stone-500">
            They need a Chama member account. They get their own control number to pay in with;
            a removed member&apos;s number stops working but their deposits stay theirs.
          </span>
        </label>
        <button
          type="submit"
          disabled={adding}
          className="self-start rounded-md bg-emerald-800 px-4 py-2 font-medium text-white hover:bg-emerald-900 disabled:opacity-60"
        >
          {adding ? "Adding…" : "Add member"}
        </button>
      </form>
    </div>
  );
}
