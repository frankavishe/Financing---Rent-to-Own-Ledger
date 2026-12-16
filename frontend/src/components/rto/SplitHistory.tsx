import { formatDarTime, formatTzs } from "@/lib/money";
import type { Split } from "@/lib/rto-types";

import { td, tdMoney, th, thRight } from "../ledger/tables";

/** A split posted more than a minute after its payment was received (a back-dated payment). */
function postedLater(s: Split): boolean {
  return Date.parse(s.created_at) - Date.parse(s.effective_at) > 60_000;
}

/**
 * How each payment was divided: late fees, then rent, then equity; the rest stays unapplied.
 * A Payer column appears when the splits carry their payer (co-buying, phase 006).
 */
export function SplitHistory({ splits }: { splits: Split[] }) {
  if (splits.length === 0) {
    return (
      <p className="text-sm text-stone-500">No payments have been split yet.</p>
    );
  }
  const showPayer = splits.some((s) => s.payer);
  return (
    <div className="overflow-x-auto">
      <table className="w-full">
        <thead className="border-b border-stone-200">
          <tr>
            <th className={th}>Received (Dar es Salaam)</th>
            {showPayer ? <th className={th}>Payer</th> : null}
            <th className={th}>Source</th>
            <th className={thRight}>Amount</th>
            <th className={thRight}>Late fee</th>
            <th className={thRight}>Rent</th>
            <th className={thRight}>Equity</th>
            <th className={thRight}>Unapplied</th>
            <th className={th}>Entry</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-stone-100">
          {splits.map((s) => (
            <tr
              key={s.id}
              className={s.reversed ? "text-stone-400 line-through" : ""}
            >
              <td className={`${td} whitespace-nowrap`}>
                {formatDarTime(s.effective_at)}
                {postedLater(s) ? (
                  <span className="block text-xs text-stone-500">
                    posted {formatDarTime(s.created_at)}
                  </span>
                ) : null}
              </td>
              {showPayer ? (
                <td className={td}>{s.payer?.name ?? "–"}</td>
              ) : null}
              <td className={`${td} font-mono text-xs`}>
                {s.kind === "apply" ? "Applied credit" : s.provider_txn_id}
              </td>
              <td className={tdMoney}>{formatTzs(s.source_amount)}</td>
              <td className={tdMoney}>{formatTzs(s.fee)}</td>
              <td className={tdMoney}>{formatTzs(s.rent)}</td>
              <td className={tdMoney}>{formatTzs(s.equity)}</td>
              <td className={tdMoney}>{formatTzs(s.unapplied)}</td>
              <td className={`${td} font-mono text-xs`}>
                #{s.entry_no}
                {s.reversed ? (
                  <span className="ml-1 no-underline">(reversed)</span>
                ) : null}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
