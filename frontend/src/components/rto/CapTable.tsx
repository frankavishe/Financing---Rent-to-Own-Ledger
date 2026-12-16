import { formatTzs } from "@/lib/money";
import type { CapTable as CapTableData, CapTableRow } from "@/lib/rto-types";

import { td, tdMoney, th, thRight } from "../ledger/tables";

const tag = "ml-2 rounded-full px-2 py-0.5 text-xs font-medium";

function Tags({ row }: { row: CapTableRow }) {
  return (
    <>
      {row.is_lead ? (
        <span className={`${tag} bg-emerald-50 text-emerald-800`}>Lead</span>
      ) : null}
      {row.left_reason === "removed" ? (
        <span className={`${tag} bg-stone-100 text-stone-600`}>Removed</span>
      ) : null}
    </>
  );
}

/**
 * Who has put how much equity into the home, computed from the ledger. Percentages come from
 * the API exactly as given (two decimals, rounded down), so shares may add up to under 100%.
 */
export function CapTable({ table }: { table: CapTableData }) {
  const nothingYet = table.total_contributed.amount === 0;
  return (
    <div className="overflow-x-auto">
      <table className="w-full" aria-label="Cap table">
        <thead className="border-b border-stone-200">
          <tr>
            <th className={th}>Co-buyer</th>
            <th className={thRight}>Contributed</th>
            <th className={thRight}>Share of equity</th>
            <th className={thRight}>Share of property</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-stone-100">
          {table.rows.map((row, i) => (
            <tr
              key={`${row.user_id}-${i}`}
              className={row.left_reason === "removed" ? "text-stone-400" : ""}
            >
              <td className={td}>
                {row.name}
                <Tags row={row} />
              </td>
              <td className={tdMoney}>{formatTzs(row.contributed)}</td>
              <td className={tdMoney}>{row.equity_share_pct}%</td>
              <td className={tdMoney}>{row.property_pct}%</td>
            </tr>
          ))}
          {table.unattributed ? (
            <tr>
              <td className={`${td} italic text-stone-600`}>
                Unattributed (manual adjustment)
              </td>
              <td className={tdMoney}>{formatTzs(table.unattributed)}</td>
              <td className={tdMoney}>–</td>
              <td className={tdMoney}>–</td>
            </tr>
          ) : null}
        </tbody>
        <tfoot className="border-t border-stone-200 font-medium">
          <tr>
            <td className={td}>Total</td>
            <td className={tdMoney}>{formatTzs(table.total_contributed)}</td>
            <td className={tdMoney} />
            <td className={tdMoney}>{table.total_property_pct}%</td>
          </tr>
        </tfoot>
      </table>
      {nothingYet ? (
        <p className="mt-3 text-sm text-stone-500">
          No equity has been contributed yet.
        </p>
      ) : null}
      {table.shares_sum_below_100 ? (
        <p className="mt-3 text-xs text-stone-500">
          Shares are rounded down to two decimals, so they can add up to
          slightly less than 100%.
        </p>
      ) : null}
    </div>
  );
}
