"use client";

import { useActionState, useState } from "react";

import type { AgreementFormState } from "@/app/admin/agreements/actions";
import { formatDarTime } from "@/lib/money";
import type { CapTable, CoBuyer } from "@/lib/rto-types";

import { td, th } from "../ledger/tables";
import { FormError, FormSuccess, inputClass } from "../ui";

type Action = (
  prev: AgreementFormState,
  formData: FormData,
) => Promise<AgreementFormState>;

const REASON_MIN = 3;
const REASON_MAX = 500;

/** A live, non-lead co-buyer with no equity contributed may be removed (006 research R8). */
function removable(c: CoBuyer, capTable: CapTable): boolean {
  if (c.is_lead || c.left_at !== null) return false;
  const row = capTable.rows.find(
    (r) => r.user_id === c.user_id && r.left_reason === null,
  );
  return (row?.contributed.amount ?? 0) === 0;
}

function leftLabel(c: CoBuyer): string {
  if (c.left_reason === "removed") return "Removed";
  if (c.left_reason === "ended") return "Agreement ended";
  return "Active";
}

/** Admin desk: the agreement's co-buyers, adding one by phone and removing one with a reason. */
export function CoBuyersPanel({
  agreementId,
  active,
  coBuyers,
  capTable,
  addAction,
  removeAction,
}: {
  agreementId: string;
  active: boolean;
  coBuyers: CoBuyer[];
  capTable: CapTable;
  addAction: Action;
  removeAction: Action;
}) {
  const [addState, addFormAction, adding] = useActionState(addAction, {});
  const [removeState, removeFormAction, removing] = useActionState(
    removeAction,
    {},
  );
  const [removingId, setRemovingId] = useState<string | null>(null);
  const [reason, setReason] = useState("");
  const reasonOk =
    reason.trim().length >= REASON_MIN && reason.trim().length <= REASON_MAX;

  return (
    <div className="flex flex-col gap-4">
      <FormError message={removeState.error} />
      <FormSuccess message={removeState.success} />
      <table className="w-full" aria-label="Co-buyers">
        <thead className="border-b border-stone-200">
          <tr>
            <th className={th}>Name</th>
            <th className={th}>Joined</th>
            <th className={th}>Status</th>
            <th className={th}>
              <span className="sr-only">Actions</span>
            </th>
          </tr>
        </thead>
        <tbody className="divide-y divide-stone-100">
          {coBuyers.map((c, i) => (
            <tr
              key={`${c.user_id}-${i}`}
              className={c.left_at ? "text-stone-400" : ""}
            >
              <td className={td}>
                {c.name}
                {c.is_lead ? (
                  <span className="ml-2 rounded-full bg-emerald-50 px-2 py-0.5 text-xs font-medium text-emerald-800">
                    Lead
                  </span>
                ) : null}
              </td>
              <td className={`${td} whitespace-nowrap`}>
                {formatDarTime(c.joined_at)}
              </td>
              <td className={td}>{leftLabel(c)}</td>
              <td className={td}>
                {active && removable(c, capTable) ? (
                  removingId === c.user_id ? (
                    <form
                      action={removeFormAction}
                      className="flex flex-col gap-2"
                    >
                      <input
                        type="hidden"
                        name="agreement_id"
                        value={agreementId}
                      />
                      <input type="hidden" name="user_id" value={c.user_id} />
                      <label className="flex flex-col gap-1 text-sm">
                        <span>Reason for removing {c.name}</span>
                        <input
                          name="reason"
                          value={reason}
                          onChange={(e) => setReason(e.target.value)}
                          maxLength={REASON_MAX}
                          className={inputClass}
                        />
                      </label>
                      <div className="flex gap-2">
                        <button
                          type="submit"
                          disabled={removing || !reasonOk}
                          className="rounded-md bg-red-800 px-3 py-1 text-sm font-medium text-white hover:bg-red-900 disabled:opacity-60"
                        >
                          {removing ? "Removing…" : "Confirm removal"}
                        </button>
                        <button
                          type="button"
                          onClick={() => setRemovingId(null)}
                          className="rounded-md px-3 py-1 text-sm text-stone-600 hover:bg-stone-100"
                        >
                          Cancel
                        </button>
                      </div>
                    </form>
                  ) : (
                    <button
                      type="button"
                      onClick={() => {
                        setRemovingId(c.user_id);
                        setReason("");
                      }}
                      className="text-sm text-red-800 hover:underline"
                    >
                      Remove {c.name}
                    </button>
                  )
                ) : null}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {active ? (
        <form action={addFormAction} className="flex flex-col gap-2">
          <FormError message={addState.error} />
          <FormSuccess message={addState.success} />
          <input type="hidden" name="agreement_id" value={agreementId} />
          <label className="flex flex-col gap-1 text-sm">
            <span className="font-medium text-stone-800">
              Add a co-buyer by phone
            </span>
            <input
              name="phone"
              type="tel"
              defaultValue={addState.fields?.phone ?? ""}
              placeholder="0713 000 444"
              className={inputClass}
            />
            <span className="text-xs text-stone-500">
              They must already have a tenant account and no other active
              agreement. At most 10 co-buyers.
            </span>
          </label>
          <button
            type="submit"
            disabled={adding}
            className="self-start rounded-md bg-emerald-800 px-4 py-2 font-medium text-white hover:bg-emerald-900 disabled:opacity-60"
          >
            {adding ? "Adding…" : "Add co-buyer"}
          </button>
        </form>
      ) : null}
    </div>
  );
}
