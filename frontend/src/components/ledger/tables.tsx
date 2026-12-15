import Link from "next/link";
import type { ReactNode } from "react";

import type { Account } from "@/lib/ledger-types";
import { formatTzs } from "@/lib/money";

export function PageShell({ title, children }: { title: string; children: ReactNode }) {
  return (
    <main className="mx-auto w-full max-w-5xl flex-1 px-4 py-10">
      <nav className="mb-4 text-sm">
        <Link href="/dashboard" className="text-emerald-800 hover:underline">
          ← Dashboard
        </Link>
      </nav>
      <h1 className="mb-6 text-2xl font-semibold text-stone-900">{title}</h1>
      <div className="flex flex-col gap-8">{children}</div>
    </main>
  );
}

export function Card({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="rounded-xl border border-stone-200 bg-white p-6 shadow-sm">
      <h2 className="mb-4 text-lg font-semibold text-stone-900">{title}</h2>
      {children}
    </section>
  );
}

export const th = "px-3 py-2 text-left text-xs font-medium uppercase tracking-wide text-stone-500";
export const thRight = `${th} text-right`;
export const td = "px-3 py-2 text-sm text-stone-900";
export const tdMoney = "px-3 py-2 text-right font-mono text-sm text-stone-900 whitespace-nowrap";

export function AccountsTable({ accounts, linkTo }: { accounts: Account[]; linkTo: boolean }) {
  if (accounts.length === 0) {
    return <p className="text-sm text-stone-500">No ledger accounts yet.</p>;
  }
  return (
    <table className="w-full">
      <thead className="border-b border-stone-200">
        <tr>
          <th className={th}>Code</th>
          <th className={th}>Name</th>
          <th className={th}>Type</th>
          <th className={thRight}>Balance</th>
        </tr>
      </thead>
      <tbody className="divide-y divide-stone-100">
        {accounts.map((a) => (
          <tr key={a.id} className={a.is_active ? "" : "text-stone-400"}>
            <td className={`${td} font-mono`}>
              {linkTo ? (
                <Link href={`/ledger/accounts/${a.id}`} className="text-emerald-800 hover:underline">
                  {a.code}
                </Link>
              ) : (
                a.code
              )}
            </td>
            <td className={td}>
              {a.name}
              {a.is_active ? null : <span className="ml-2 text-xs">(inactive)</span>}
            </td>
            <td className={`${td} capitalize`}>{a.type}</td>
            <td className={tdMoney}>{formatTzs(a.balance)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
