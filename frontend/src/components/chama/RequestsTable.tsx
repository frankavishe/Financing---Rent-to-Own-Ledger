"use client";

import { useActionState } from "react";

import {
  CLOSE_REASON_LABELS,
  type DisbursementRequest,
  REQUEST_STATUS_LABELS,
  type RequestStatus,
} from "@/lib/chama-types";
import { formatDarTime, formatTzs } from "@/lib/money";

import { td, tdMoney, th, thRight } from "../ledger/tables";
import { FormError, FormSuccess } from "../ui";
import { DecisionForm } from "./DecisionForm";
import type { ChamaAction } from "./types";

const STYLES: Record<RequestStatus, string> = {
  pending: "border-amber-300 bg-amber-50 text-amber-900",
  executed: "border-emerald-200 bg-emerald-50 text-emerald-900",
  rejected: "border-red-300 bg-red-50 text-red-900",
  expired: "border-stone-300 bg-stone-100 text-stone-700",
  cancelled: "border-stone-300 bg-stone-100 text-stone-700",
};

export function RequestStatusBadge({ status }: { status: RequestStatus }) {
  return (
    <span
      data-status={status}
      className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs font-medium ${STYLES[status]}`}
    >
      {REQUEST_STATUS_LABELS[status]}
    </span>
  );
}

export type DecisionActions = {
  codeAction: ChamaAction;
  approveAction: ChamaAction;
  rejectAction: ChamaAction;
  cancelAction: ChamaAction;
};

/** Every disbursement request, newest first. Eligible admins decide here with a code. */
export function RequestsTable({
  chamaId,
  requests,
  actions,
}: {
  chamaId: string;
  requests: DisbursementRequest[];
  /** Omitted for members who are not admins: the table is read-only. */
  actions?: DecisionActions;
}) {
  const noop: ChamaAction = async () => ({});
  const [cancelState, cancelFormAction, cancelling] = useActionState(
    actions?.cancelAction ?? noop,
    {},
  );
  if (requests.length === 0) {
    return <p className="text-sm text-stone-500">No payout requests yet.</p>;
  }
  return (
    <div className="flex flex-col gap-3">
      <FormError message={cancelState.error} />
      <FormSuccess message={cancelState.success} />
      <table className="w-full" aria-label="Payout requests">
        <thead className="border-b border-stone-200">
          <tr>
            <th className={th}>Payee and purpose</th>
            <th className={thRight}>Amount</th>
            <th className={th}>Status</th>
            <th className={th}>Approvals</th>
            <th className={th}>Requested</th>
            <th className={th}>
              <span className="sr-only">Actions</span>
            </th>
          </tr>
        </thead>
        <tbody className="divide-y divide-stone-100">
          {requests.map((r) => (
            <tr key={r.id} data-request={r.id} className="align-top">
              <td className={td}>
                <div className="font-medium">{r.payee.name}</div>
                <div className="text-stone-600">{r.purpose}</div>
                {r.decisions
                  .filter((d) => d.decision === "reject")
                  .map((d) => (
                    <div key={d.admin.user_id} className="text-xs text-red-800">
                      Rejected by {d.admin.name}: {d.reason}
                    </div>
                  ))}
              </td>
              <td className={tdMoney}>{formatTzs(r.amount)}</td>
              <td className={td}>
                <RequestStatusBadge status={r.status} />
                {r.close_reason && r.status !== "executed" ? (
                  <div className="mt-1 text-xs text-stone-500">
                    {CLOSE_REASON_LABELS[r.close_reason] ?? r.close_reason}
                  </div>
                ) : null}
                {r.entry_no ? (
                  <div className="mt-1 text-xs text-stone-500">entry #{r.entry_no}</div>
                ) : null}
              </td>
              <td className={`${td} whitespace-nowrap`}>
                {r.approvals} of {r.quorum}
              </td>
              <td className={`${td} whitespace-nowrap`}>
                <div>{r.requested_by.name}</div>
                <div className="text-xs text-stone-500">{formatDarTime(r.created_at)}</div>
                {r.status === "pending" ? (
                  <div className="text-xs text-stone-500">
                    expires {formatDarTime(r.expires_at)}
                  </div>
                ) : null}
              </td>
              <td className={td}>
                {actions && r.status === "pending" && r.my_role === "can_decide" ? (
                  <DecisionForm
                    chamaId={chamaId}
                    requestId={r.id}
                    codeAction={actions.codeAction}
                    approveAction={actions.approveAction}
                    rejectAction={actions.rejectAction}
                  />
                ) : null}
                {actions && r.status === "pending" && r.my_role === "requester" ? (
                  <form action={cancelFormAction}>
                    <input type="hidden" name="chama_id" value={chamaId} />
                    <input type="hidden" name="request_id" value={r.id} />
                    <button
                      type="submit"
                      disabled={cancelling}
                      className="text-sm text-red-800 hover:underline disabled:opacity-60"
                    >
                      Withdraw request
                    </button>
                  </form>
                ) : null}
                {r.my_role === "decided" ? (
                  <span className="text-xs text-stone-500">You have decided</span>
                ) : null}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
