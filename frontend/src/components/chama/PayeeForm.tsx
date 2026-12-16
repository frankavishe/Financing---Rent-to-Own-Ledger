"use client";

import { useActionState, useState } from "react";

import {
  DESTINATION_KIND_LABELS,
  PAYEE_KIND_LABELS,
  type Payee,
} from "@/lib/chama-types";

import { td, th } from "../ledger/tables";
import { Field, FormError, FormSuccess, inputClass } from "../ui";
import type { ChamaAction } from "./types";

const REASON_MIN = 3;
const REASON_MAX = 500;

/** Platform admins: add a land seller or surveyor with their payout destination. */
export function PayeeForm({ action }: { action: ChamaAction }) {
  const [state, formAction, pending] = useActionState(action, {});
  const f = state.fields ?? {};
  return (
    <form action={formAction} className="flex flex-col gap-3">
      <FormError message={state.error} />
      <FormSuccess message={state.success} />
      <Field label="Name" name="name" defaultValue={f.name ?? ""} required maxLength={120} />
      <label className="flex flex-col gap-1 text-sm">
        <span className="font-medium text-stone-800">Kind</span>
        <select name="kind" defaultValue={f.kind ?? "land_seller"} className={inputClass}>
          {Object.entries(PAYEE_KIND_LABELS).map(([value, label]) => (
            <option key={value} value={value}>
              {label}
            </option>
          ))}
        </select>
      </label>
      <label className="flex flex-col gap-1 text-sm">
        <span className="font-medium text-stone-800">Paid to</span>
        <select
          name="destination_kind"
          defaultValue={f.destination_kind ?? "mobile_money"}
          className={inputClass}
        >
          {Object.entries(DESTINATION_KIND_LABELS).map(([value, label]) => (
            <option key={value} value={value}>
              {label}
            </option>
          ))}
        </select>
      </label>
      <Field
        label="Mobile money number or bank account"
        name="destination"
        defaultValue={f.destination ?? ""}
        required
        maxLength={64}
        hint="Shown masked (last 3 characters) to everyone but platform admins."
      />
      <button
        type="submit"
        disabled={pending}
        className="self-start rounded-md bg-emerald-800 px-4 py-2 font-medium text-white hover:bg-emerald-900 disabled:opacity-60"
      >
        {pending ? "Adding…" : "Add payee"}
      </button>
    </form>
  );
}

const STATUS_STYLES: Record<Payee["status"], string> = {
  unverified: "border-amber-300 bg-amber-50 text-amber-900",
  verified: "border-emerald-200 bg-emerald-50 text-emerald-900",
  revoked: "border-stone-300 bg-stone-100 text-stone-700",
};

/** The payee registry with verify and revoke (revoking asks for a reason). */
export function PayeeList({
  payees,
  verifyAction,
  revokeAction,
}: {
  payees: Payee[];
  verifyAction: ChamaAction;
  revokeAction: ChamaAction;
}) {
  const [verifyState, verifyFormAction, verifying] = useActionState(verifyAction, {});
  const [revokeState, revokeFormAction, revoking] = useActionState(revokeAction, {});
  const [revokingId, setRevokingId] = useState<string | null>(null);
  const [reason, setReason] = useState("");
  const reasonOk = reason.trim().length >= REASON_MIN && reason.trim().length <= REASON_MAX;

  if (payees.length === 0) return <p className="text-sm text-stone-500">No payees yet.</p>;
  return (
    <div className="flex flex-col gap-3">
      <FormError message={verifyState.error ?? revokeState.error} />
      <FormSuccess message={verifyState.success ?? revokeState.success} />
      <table className="w-full" aria-label="Payees">
        <thead className="border-b border-stone-200">
          <tr>
            <th className={th}>Name</th>
            <th className={th}>Kind</th>
            <th className={th}>Destination</th>
            <th className={th}>Status</th>
            <th className={th}>
              <span className="sr-only">Actions</span>
            </th>
          </tr>
        </thead>
        <tbody className="divide-y divide-stone-100">
          {payees.map((p) => (
            <tr key={p.id} className="align-top">
              <td className={td}>{p.name}</td>
              <td className={td}>{PAYEE_KIND_LABELS[p.kind]}</td>
              <td className={`${td} font-mono`}>
                {p.destination ?? p.destination_masked}
                <div className="font-sans text-xs text-stone-500">
                  {DESTINATION_KIND_LABELS[p.destination_kind]}
                </div>
              </td>
              <td className={td}>
                <span
                  data-status={p.status}
                  className={`inline-flex rounded-full border px-2.5 py-0.5 text-xs font-medium ${STATUS_STYLES[p.status]}`}
                >
                  {p.status}
                </span>
              </td>
              <td className={td}>
                {p.status === "unverified" ? (
                  <form action={verifyFormAction}>
                    <input type="hidden" name="payee_id" value={p.id} />
                    <button
                      type="submit"
                      disabled={verifying}
                      className="text-sm text-emerald-800 hover:underline disabled:opacity-60"
                    >
                      Verify {p.name}
                    </button>
                  </form>
                ) : null}
                {p.status === "verified" ? (
                  revokingId === p.id ? (
                    <form action={revokeFormAction} className="flex flex-col gap-2">
                      <input type="hidden" name="payee_id" value={p.id} />
                      <label className="flex flex-col gap-1 text-sm">
                        <span>Reason for revoking {p.name}</span>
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
                          disabled={revoking || !reasonOk}
                          className="rounded-md bg-red-800 px-3 py-1 text-sm font-medium text-white hover:bg-red-900 disabled:opacity-60"
                        >
                          {revoking ? "Revoking…" : "Confirm revoke"}
                        </button>
                        <button
                          type="button"
                          onClick={() => setRevokingId(null)}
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
                        setRevokingId(p.id);
                        setReason("");
                      }}
                      className="text-sm text-red-800 hover:underline"
                    >
                      Revoke {p.name}
                    </button>
                  )
                ) : null}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
