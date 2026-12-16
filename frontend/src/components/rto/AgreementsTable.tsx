import Link from "next/link";

import { formatTzs } from "@/lib/money";
import type { AgreementSummary } from "@/lib/rto-types";

import { td, tdMoney, th, thRight } from "../ledger/tables";
import { StatusBadge } from "./StatusBadge";

/** Agreements list for the landlord view and the admin desk. Names only, never phones. */
export function AgreementsTable({
  agreements,
  linkBase,
  showLandlord = false,
}: {
  agreements: AgreementSummary[];
  linkBase?: string;
  showLandlord?: boolean;
}) {
  if (agreements.length === 0) {
    return <p className="text-sm text-stone-500">No rent-to-own agreements yet.</p>;
  }
  return (
    <div className="overflow-x-auto">
      <table className="w-full">
        <thead className="border-b border-stone-200">
          <tr>
            <th className={th}>Property</th>
            <th className={th}>Tenant</th>
            <th className={th}>Status</th>
            {showLandlord ? <th className={th}>Landlord</th> : null}
            <th className={thRight}>Price</th>
            <th className={thRight}>Paid to landlord</th>
            <th className={thRight}>Rent owed</th>
            <th className={thRight}>Fees owed</th>
            <th className={thRight}>Equity</th>
            <th className={thRight}>Owned</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-stone-100">
          {agreements.map((a) => (
            <tr key={a.id} className={a.is_active ? "" : "text-stone-400"}>
              <td className={td}>
                {linkBase ? (
                  <Link href={`${linkBase}/${a.id}`} className="text-emerald-800 hover:underline">
                    {a.property_label}
                  </Link>
                ) : (
                  a.property_label
                )}
                {a.is_active || a.ending ? null : <span className="ml-2 text-xs">(inactive)</span>}
              </td>
              <td className={td}>{a.tenant.name}</td>
              <td className={td}>
                <StatusBadge status={a.status} />
                {a.late_months > 0 ? (
                  <span className="ml-2 text-xs text-stone-500">{a.days_late}d late</span>
                ) : null}
              </td>
              {showLandlord ? <td className={td}>{a.landlord.name}</td> : null}
              <td className={tdMoney}>{formatTzs(a.purchase_price)}</td>
              <td className={tdMoney}>{formatTzs(a.paid_to_landlord)}</td>
              <td className={tdMoney}>{formatTzs(a.rent_owed_now)}</td>
              <td className={tdMoney}>{formatTzs(a.fees_owed)}</td>
              <td className={tdMoney}>{formatTzs(a.equity)}</td>
              <td className={tdMoney}>{a.ownership_pct}%</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
