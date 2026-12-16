import { formatDarTime, formatTzs } from "@/lib/money";
import { type LateFee, formatCalendarDate } from "@/lib/rto-types";

import { td, tdMoney, th, thRight } from "../ledger/tables";

const TRIGGERS: Record<LateFee["trigger"], string> = {
  payment: "Payment",
  apply: "Applied credit",
  check: "Lateness check",
  operator: "Daily check",
  ending: "Agreement ended",
};

/** One row per late month: the fee charged on the rent still unpaid at its grace deadline. */
export function LateFeesTable({ fees }: { fees: LateFee[] }) {
  if (fees.length === 0) {
    return <p className="text-sm text-stone-500">No late fees have been charged.</p>;
  }
  return (
    <div className="overflow-x-auto">
      <table className="w-full">
        <thead className="border-b border-stone-200">
          <tr>
            <th className={th}>Month</th>
            <th className={th}>Due</th>
            <th className={th}>Grace deadline</th>
            <th className={thRight}>Unpaid then</th>
            <th className={thRight}>Rate</th>
            <th className={thRight}>Fee</th>
            <th className={th}>Charged by</th>
            <th className={th}>Charged (Dar es Salaam)</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-stone-100">
          {fees.map((f) => (
            <tr key={f.id}>
              <td className={td}>{f.month_index}</td>
              <td className={`${td} whitespace-nowrap`}>{formatCalendarDate(f.due_date)}</td>
              <td className={`${td} whitespace-nowrap`}>{formatCalendarDate(f.grace_deadline)}</td>
              <td className={tdMoney}>{formatTzs(f.unpaid_at_deadline)}</td>
              <td className={tdMoney}>{f.late_fee_pct}%</td>
              <td className={tdMoney}>{formatTzs(f.amount)}</td>
              <td className={td}>{TRIGGERS[f.trigger]}</td>
              <td className={`${td} whitespace-nowrap`}>{formatDarTime(f.created_at)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
