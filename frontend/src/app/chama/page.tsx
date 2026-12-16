import Link from "next/link";
import { Suspense } from "react";

import { PageShell } from "@/components/ledger/tables";
import { listChamas } from "@/lib/chama";
import { formatTzs } from "@/lib/money";

export const metadata = { title: "My Chamas · RTO Ledger" };

export default function MyChamasPage() {
  return (
    <PageShell title="My Chamas">
      <Suspense fallback={<p className="text-stone-500">Loading your Chamas…</p>}>
        <List />
      </Suspense>
    </PageShell>
  );
}

async function List() {
  const chamas = await listChamas();
  if (chamas.length === 0) {
    return (
      <p className="rounded-xl border border-stone-200 bg-white p-6 text-stone-600 shadow-sm">
        You are not in a Chama yet. A Chama admin can add you as a member.
      </p>
    );
  }
  return (
    <ul className="flex flex-col gap-4">
      {chamas.map((c) => (
        <li key={c.id}>
          <Link
            href={`/chama/${c.id}`}
            className="block rounded-xl border border-stone-200 bg-white p-6 shadow-sm hover:border-emerald-700"
          >
            <div className="flex items-baseline justify-between gap-4">
              <span className="text-lg font-semibold text-stone-900">{c.name}</span>
              <span className="text-xs text-stone-500">
                {c.is_admin ? "Admin" : c.is_member ? "Member" : "Platform view"}
              </span>
            </div>
            <dl className="mt-3 grid grid-cols-2 gap-2 text-sm sm:grid-cols-4">
              <dt className="text-stone-500">Pool</dt>
              <dd className="font-mono">{formatTzs(c.pool_balance)}</dd>
              <dt className="text-stone-500">Available</dt>
              <dd className="font-mono">{formatTzs(c.available)}</dd>
            </dl>
          </Link>
        </li>
      ))}
    </ul>
  );
}
