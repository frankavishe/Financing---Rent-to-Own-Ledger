import Link from "next/link";
import { Suspense } from "react";

import { CreateChamaForm } from "@/components/chama/CreateChamaForm";
import { Card, PageShell, td, tdMoney, th, thRight } from "@/components/ledger/tables";
import { getCurrentUser } from "@/lib/auth";
import { listChamas } from "@/lib/chama";
import { formatTzs } from "@/lib/money";

import { createChamaAction } from "./actions";

export const metadata = { title: "Chamas · RTO Ledger" };

export default function AdminChamasPage() {
  return (
    <PageShell title="Chamas">
      <Suspense fallback={<p className="text-stone-500">Loading Chamas…</p>}>
        <Desk />
      </Suspense>
    </PageShell>
  );
}

async function Desk() {
  const user = await getCurrentUser();
  if (!user.roles.includes("platform_admin")) {
    return (
      <p role="alert" className="rounded-md border border-red-200 bg-red-50 p-4 text-red-800">
        Forbidden: the Chama desk is for platform admins only.
      </p>
    );
  }
  const chamas = await listChamas();
  return (
    <>
      <Card title="New Chama">
        <CreateChamaForm action={createChamaAction} />
      </Card>
      <Card title={`Chamas (${chamas.length})`}>
        {chamas.length === 0 ? (
          <p className="text-sm text-stone-500">No Chamas yet.</p>
        ) : (
          <table className="w-full" aria-label="Chamas">
            <thead className="border-b border-stone-200">
              <tr>
                <th className={th}>Name</th>
                <th className={th}>Quorum</th>
                <th className={th}>Members</th>
                <th className={thRight}>Pool</th>
                <th className={thRight}>Available</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-stone-100">
              {chamas.map((c) => (
                <tr key={c.id}>
                  <td className={td}>
                    <Link href={`/chama/${c.id}`} className="text-emerald-800 hover:underline">
                      {c.name}
                    </Link>
                  </td>
                  <td className={td}>
                    {c.quorum} of {c.admin_count}
                  </td>
                  <td className={td}>{c.member_count}</td>
                  <td className={tdMoney}>{formatTzs(c.pool_balance)}</td>
                  <td className={tdMoney}>{formatTzs(c.available)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        <p className="mt-3 text-xs text-stone-500">
          Open a Chama to manage its admins and quorum. Payout destinations are kept in the{" "}
          <Link href="/admin/payees" className="text-emerald-800 hover:underline">
            payee registry
          </Link>
          .
        </p>
      </Card>
    </>
  );
}
