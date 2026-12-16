import type { ChamaDetail } from "@/lib/chama-types";
import { formatTzs } from "@/lib/money";

/** The pool figures, all computed by the API from the ledger (never stored). */
export function PoolCard({ chama }: { chama: ChamaDetail }) {
  const rows: [string, string, string][] = [
    ["Pool balance", formatTzs(chama.pool_balance), "Held in escrow for the members"],
    ["Reserved", formatTzs(chama.reserved), "Held for pending payout requests"],
    ["Available", formatTzs(chama.available), "Can be requested now"],
    ["Paid out", formatTzs(chama.total_disbursed), "Approved payouts to payees"],
  ];
  return (
    <section
      aria-label="Pool"
      className="rounded-xl border border-stone-200 bg-white p-6 shadow-sm"
    >
      <h2 className="text-lg font-semibold text-stone-900">{chama.name}</h2>
      <p className="mt-1 text-sm text-stone-600">
        {chama.quorum} of {chama.admin_count} admins must approve each payout ·{" "}
        {chama.member_count} members
      </p>
      <dl className="mt-4 grid grid-cols-2 gap-4 sm:grid-cols-4">
        {rows.map(([label, value, hint]) => (
          <div key={label} className="rounded-lg bg-stone-50 p-3">
            <dt className="text-xs font-medium uppercase tracking-wide text-stone-500">
              {label}
            </dt>
            <dd className="mt-1 font-mono text-lg text-stone-900" data-figure={label}>
              {value}
            </dd>
            <dd className="text-xs text-stone-500">{hint}</dd>
          </div>
        ))}
      </dl>
    </section>
  );
}
