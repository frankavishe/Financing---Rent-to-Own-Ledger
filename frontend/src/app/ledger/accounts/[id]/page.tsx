import { notFound } from "next/navigation";
import { Suspense } from "react";

import { Card, PageShell, td, tdMoney, th, thRight } from "@/components/ledger/tables";
import { getStatement } from "@/lib/ledger";
import { formatDarTime, formatTzs } from "@/lib/money";

export const metadata = { title: "Statement · RTO Ledger" };

export default function StatementPage(props: PageProps<"/ledger/accounts/[id]">) {
  return (
    <PageShell title="Account statement">
      <Suspense fallback={<p className="text-stone-500">Loading statement…</p>}>
        <StatementView params={props.params} />
      </Suspense>
    </PageShell>
  );
}

async function StatementView({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const statement = await getStatement(id, 200);
  if (!statement) notFound();
  const { account, lines, total_lines } = statement;

  return (
    <>
      <Card title={`${account.code} · ${account.name}`}>
        <dl className="grid grid-cols-[8rem_1fr] gap-y-2 text-sm">
          <dt className="text-stone-500">Type</dt>
          <dd className="capitalize">{account.type}</dd>
          <dt className="text-stone-500">Balance</dt>
          <dd className="font-mono text-lg font-semibold">{formatTzs(account.balance)}</dd>
        </dl>
      </Card>
      <Card title="Postings (newest first)">
        {lines.length === 0 ? (
          <p className="text-sm text-stone-500">No postings yet.</p>
        ) : (
          <table className="w-full">
            <thead className="border-b border-stone-200">
              <tr>
                <th className={th}>Date (Dar es Salaam)</th>
                <th className={th}>Entry</th>
                <th className={th}>Description</th>
                <th className={thRight}>Debit</th>
                <th className={thRight}>Credit</th>
                <th className={thRight}>Balance</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-stone-100">
              {lines.map((line, i) => (
                <tr key={`${line.entry_id}-${i}`}>
                  <td className={`${td} whitespace-nowrap`}>{formatDarTime(line.posted_at)}</td>
                  <td className={`${td} font-mono`}>#{line.entry_no}</td>
                  <td className={td}>{line.description}</td>
                  <td className={tdMoney}>{line.side === "D" ? formatTzs(line.amount) : ""}</td>
                  <td className={tdMoney}>{line.side === "C" ? formatTzs(line.amount) : ""}</td>
                  <td className={tdMoney}>{formatTzs(line.running_balance)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        {total_lines > lines.length ? (
          <p className="mt-3 text-xs text-stone-500">
            Showing the latest {lines.length} of {total_lines} postings.
          </p>
        ) : null}
      </Card>
    </>
  );
}
