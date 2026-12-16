import { formatDarTime, formatTzs } from "@/lib/money";
import type { Split } from "@/lib/rto-types";

import { td, tdMoney, th, thRight } from "../ledger/tables";

/** How each payment was divided: rent first, then equity; anything left stays unapplied. */
export function SplitHistory({ splits }: { splits: Split[] }) {
  if (splits.length === 0) {
    return <p className="text-sm text-stone-500">No payments have been split yet.</p>;
  }
  return (
    <div className="overflow-x-auto">
      <table className="w-full">
        <thead className="border-b border-stone-200">
          <tr>
            <th className={th}>Date (Dar es Salaam)</th>
            <th className={th}>Source</th>
            <th className={thRight}>Amount</th>
            <th className={thRight}>Rent</th>
            <th className={thRight}>Equity</th>
            <th className={thRight}>Unapplied</th>
            <th className={th}>Entry</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-stone-100">
          {splits.map((s) => (
            <tr key={s.id} className={s.reversed ? "text-stone-400 line-through" : ""}>
              <td className={`${td} whitespace-nowrap`}>{formatDarTime(s.created_at)}</td>
              <td className={`${td} font-mono text-xs`}>
                {s.kind === "apply" ? "Applied credit" : s.provider_txn_id}
              </td>
              <td className={tdMoney}>{formatTzs(s.source_amount)}</td>
              <td className={tdMoney}>{formatTzs(s.rent)}</td>
              <td className={tdMoney}>{formatTzs(s.equity)}</td>
              <td className={tdMoney}>{formatTzs(s.unapplied)}</td>
              <td className={`${td} font-mono text-xs`}>
                #{s.entry_no}
                {s.reversed ? <span className="ml-1 no-underline">(reversed)</span> : null}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
