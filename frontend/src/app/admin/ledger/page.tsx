import { Suspense } from "react";

import { AccountForm } from "@/components/ledger/AccountForm";
import { EntryForm } from "@/components/ledger/EntryForm";
import { ReverseButton } from "@/components/ledger/ReverseButton";
import { Card, PageShell, td, tdMoney, th, thRight } from "@/components/ledger/tables";
import { getCurrentUser } from "@/lib/auth";
import { getTrialBalance, listAccounts, listEntries } from "@/lib/ledger";
import type { Entry } from "@/lib/ledger-types";
import { formatDarTime, formatTzs } from "@/lib/money";

import { createAccountAction, postEntryAction, reverseEntryAction } from "./actions";

export const metadata = { title: "Ledger admin · RTO Ledger" };

export default function AdminLedgerPage() {
  return (
    <PageShell title="Ledger admin">
      <Suspense fallback={<p className="text-stone-500">Loading ledger…</p>}>
        <AdminLedger />
      </Suspense>
    </PageShell>
  );
}

async function AdminLedger() {
  const user = await getCurrentUser();
  if (!user.roles.includes("platform_admin")) {
    return (
      <p role="alert" className="rounded-md border border-red-200 bg-red-50 p-4 text-red-800">
        Forbidden: the ledger admin is for platform admins only.
      </p>
    );
  }

  const [accounts, trial, entries] = await Promise.all([
    listAccounts(),
    getTrialBalance(),
    listEntries(20),
  ]);
  const options = accounts.map(({ id, code, name, type, is_active }) => ({
    id,
    code,
    name,
    type,
    is_active,
  }));

  return (
    <>
      <Card title="Trial balance">
        <table className="w-full">
          <thead className="border-b border-stone-200">
            <tr>
              <th className={th}>Code</th>
              <th className={th}>Account</th>
              <th className={th}>Type</th>
              <th className={thRight}>Debits</th>
              <th className={thRight}>Credits</th>
              <th className={thRight}>Balance</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-stone-100">
            {trial.rows.map((row) => (
              <tr key={row.account_id}>
                <td className={`${td} font-mono`}>{row.code}</td>
                <td className={td}>{row.name}</td>
                <td className={`${td} capitalize`}>{row.type}</td>
                <td className={tdMoney}>{formatTzs(row.debits)}</td>
                <td className={tdMoney}>{formatTzs(row.credits)}</td>
                <td className={tdMoney}>{formatTzs(row.balance)}</td>
              </tr>
            ))}
          </tbody>
          <tfoot className="border-t-2 border-stone-300 font-semibold">
            <tr>
              <td className={td} colSpan={3}>
                Totals{" "}
                <span
                  data-testid="trial-balance-status"
                  className={trial.balanced ? "text-emerald-800" : "text-red-700"}
                >
                  {trial.balanced ? "· balanced" : "· NOT balanced"}
                </span>
              </td>
              <td className={tdMoney}>{formatTzs(trial.total_debits)}</td>
              <td className={tdMoney}>{formatTzs(trial.total_credits)}</td>
              <td />
            </tr>
          </tfoot>
        </table>
      </Card>

      <div className="grid gap-8 lg:grid-cols-[2fr_1fr]">
        <Card title="Post adjusting entry">
          <EntryForm action={postEntryAction} accounts={options} />
        </Card>
        <Card title="Create account">
          <AccountForm action={createAccountAction} />
        </Card>
      </div>

      <Card title={`Recent entries (${entries.total} total)`}>
        {entries.items.length === 0 ? (
          <p className="text-sm text-stone-500">No entries yet.</p>
        ) : (
          <ul className="divide-y divide-stone-100">
            {entries.items.map((entry) => (
              <EntryRow key={entry.id} entry={entry} />
            ))}
          </ul>
        )}
      </Card>
    </>
  );
}

function EntryRow({ entry }: { entry: Entry }) {
  const isReversal = entry.source_type === "reversal";
  const canReverse = !isReversal && !entry.reversed_by_entry_id;
  return (
    <li className="flex flex-col gap-2 py-3 sm:flex-row sm:items-start sm:justify-between">
      <div className="flex-1">
        <p className="text-sm">
          <span className="font-mono font-semibold">#{entry.entry_no}</span>{" "}
          <span className="text-stone-900">{entry.description}</span>{" "}
          <span className="text-xs text-stone-500">
            · {entry.source_ref} · {formatDarTime(entry.posted_at)}
          </span>
          {isReversal ? (
            <span className="ml-2 rounded-full bg-amber-50 px-2 py-0.5 text-xs text-amber-900 ring-1 ring-amber-200">
              reversal
            </span>
          ) : null}
          {entry.reversed_by_entry_id ? (
            <span className="ml-2 rounded-full bg-stone-100 px-2 py-0.5 text-xs text-stone-700 ring-1 ring-stone-200">
              reversed
            </span>
          ) : null}
        </p>
        <table className="mt-1 text-xs text-stone-600">
          <tbody>
            {entry.postings.map((p, i) => (
              <tr key={i}>
                <td className="pr-3 font-mono">{p.account_code}</td>
                <td className="pr-3">{p.account_name}</td>
                <td className="pr-3">{p.side === "D" ? "Dr" : "Cr"}</td>
                <td className="text-right font-mono">{formatTzs(p.amount)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="flex items-start gap-3 sm:w-64 sm:justify-end">
        <span className="font-mono text-sm whitespace-nowrap">{formatTzs(entry.total)}</span>
        {canReverse ? (
          <ReverseButton action={reverseEntryAction} entryId={entry.id} entryNo={entry.entry_no} />
        ) : null}
      </div>
    </li>
  );
}
