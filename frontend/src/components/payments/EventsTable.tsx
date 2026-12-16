import type { ReactNode } from "react";

import { formatDarTime, formatTzs } from "@/lib/money";
import type { PaymentEvent, PaymentStatus } from "@/lib/payments-types";

import { td, tdMoney, th, thRight } from "../ledger/tables";

const STATUS_STYLE: Record<PaymentStatus, string> = {
  matched: "bg-emerald-50 text-emerald-900 ring-emerald-200",
  suspense: "bg-amber-50 text-amber-900 ring-amber-200",
  allocated: "bg-sky-50 text-sky-900 ring-sky-200",
  rejected: "bg-red-50 text-red-800 ring-red-200",
};

const STATUS_LABEL: Record<PaymentStatus, string> = {
  matched: "matched",
  suspense: "in suspense",
  allocated: "allocated",
  rejected: "rejected",
};

export function StatusBadge({ status }: { status: PaymentStatus }) {
  return (
    <span className={`rounded-full px-2 py-0.5 text-xs ring-1 ${STATUS_STYLE[status]}`}>
      {STATUS_LABEL[status]}
    </span>
  );
}

/** Payment events table. `action` renders an extra cell per row (e.g. allocate). */
export function EventsTable({
  events,
  showPayer = false,
  action,
}: {
  events: PaymentEvent[];
  showPayer?: boolean;
  action?: (event: PaymentEvent) => ReactNode;
}) {
  if (events.length === 0) return <p className="text-sm text-stone-500">No payments yet.</p>;
  return (
    <div className="overflow-x-auto">
      <table className="w-full">
        <thead className="border-b border-stone-200">
          <tr>
            <th className={th}>Received</th>
            <th className={th}>Transaction</th>
            <th className={th}>Reference</th>
            {showPayer ? <th className={th}>Payer</th> : null}
            <th className={thRight}>Amount</th>
            <th className={th}>Status</th>
            <th className={th}>Entry</th>
            {action ? <th className={th} /> : null}
          </tr>
        </thead>
        <tbody className="divide-y divide-stone-100">
          {events.map((e) => (
            <tr key={e.id} className="align-top">
              <td className={`${td} whitespace-nowrap`}>{formatDarTime(e.received_at)}</td>
              <td className={`${td} font-mono text-xs`}>{e.provider_txn_id}</td>
              <td className={`${td} font-mono text-xs`}>{e.control_number_raw ?? "—"}</td>
              {showPayer ? <td className={`${td} text-xs`}>{e.payer_masked}</td> : null}
              <td className={tdMoney}>{e.amount ? formatTzs(e.amount) : "—"}</td>
              <td className={td}>
                <StatusBadge status={e.status} />
                {e.reject_reason ? (
                  <p className="mt-1 text-xs text-red-700">{e.reject_reason}</p>
                ) : null}
              </td>
              <td className={`${td} font-mono text-xs`}>
                {e.entry_no ? `#${e.entry_no}` : "—"}
                {e.allocation_entry_no ? ` → #${e.allocation_entry_no}` : ""}
                {e.split_entry_no ? (
                  <span className="block text-emerald-800">split #{e.split_entry_no}</span>
                ) : null}
              </td>
              {action ? <td className={td}>{action(e)}</td> : null}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
