import { notFound } from "next/navigation";
import { Suspense } from "react";

import { AdminsPanel } from "@/components/chama/AdminsPanel";
import { MembersPanel } from "@/components/chama/MembersPanel";
import { NewRequestForm } from "@/components/chama/NewRequestForm";
import { PoolCard } from "@/components/chama/PoolCard";
import { RequestsTable } from "@/components/chama/RequestsTable";
import { Card, PageShell, td, tdMoney, th, thRight } from "@/components/ledger/tables";
import { getCurrentUser } from "@/lib/auth";
import { getChama, getSmsOutbox, listPayees } from "@/lib/chama";
import type { ChamaDetail } from "@/lib/chama-types";
import { formatDarTime, formatTzs } from "@/lib/money";

import {
  addAdminAction,
  addMemberAction,
  approveAction,
  cancelRequestAction,
  createRequestAction,
  rejectAction,
  removeAdminAction,
  removeMemberAction,
  requestCodeAction,
  setQuorumAction,
} from "../actions";

export const metadata = { title: "Chama · RTO Ledger" };

export default function ChamaPage(props: PageProps<"/chama/[id]">) {
  return (
    <PageShell title="Chama">
      <Suspense fallback={<p className="text-stone-500">Loading the Chama…</p>}>
        <Detail params={props.params} />
      </Suspense>
    </PageShell>
  );
}

async function Detail({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const [user, chama] = await Promise.all([getCurrentUser(), getChama(id)]);
  if (!chama) notFound();
  const platformAdmin = user.roles.includes("platform_admin");
  const [payees, outbox] = await Promise.all([
    chama.is_admin ? listPayees("verified") : Promise.resolve(null),
    chama.is_admin ? getSmsOutbox() : Promise.resolve(null),
  ]);

  return (
    <>
      <PoolCard chama={chama} />
      {chama.my_membership ? <MyContributions chama={chama} /> : null}
      {chama.is_admin ? (
        <Card title="Request a payout">
          <NewRequestForm
            chamaId={chama.id}
            payees={payees ?? []}
            available={chama.available}
            action={createRequestAction}
          />
        </Card>
      ) : null}
      <Card title="Payout requests">
        <RequestsTable
          chamaId={chama.id}
          requests={chama.requests}
          actions={
            chama.is_admin
              ? {
                  codeAction: requestCodeAction,
                  approveAction,
                  rejectAction,
                  cancelAction: cancelRequestAction,
                }
              : undefined
          }
        />
      </Card>
      {outbox ? (
        <Card title="SMS inbox (dev)">
          <p className="mb-2 text-xs text-stone-500">
            Development only: the one-time codes the mock SMS adapter sent you.
          </p>
          {outbox.length === 0 ? (
            <p className="text-sm text-stone-500">No messages yet.</p>
          ) : (
            <ul className="flex flex-col gap-1 text-sm">
              {outbox.slice(0, 5).map((m) => (
                <li key={`${m.sent_at}-${m.message}`} className="font-mono text-xs">
                  {formatDarTime(m.sent_at)} · {m.message}
                </li>
              ))}
            </ul>
          )}
        </Card>
      ) : null}
      {chama.members ? (
        <Card title="Members">
          {chama.is_admin ? (
            <MembersPanel
              chamaId={chama.id}
              members={chama.members}
              addAction={addMemberAction}
              removeAction={removeMemberAction}
            />
          ) : (
            <MemberTotals chama={chama} />
          )}
        </Card>
      ) : null}
      <Card title="Admins">
        {platformAdmin ? (
          <AdminsPanel
            chamaId={chama.id}
            admins={chama.admins}
            quorum={chama.quorum}
            addAction={addAdminAction}
            removeAction={removeAdminAction}
            quorumAction={setQuorumAction}
          />
        ) : (
          <ul className="text-sm">
            {chama.admins.map((a) => (
              <li key={a.user_id}>{a.name}</li>
            ))}
          </ul>
        )}
      </Card>
    </>
  );
}

function MyContributions({ chama }: { chama: ChamaDetail }) {
  const mine = chama.my_membership;
  if (!mine) return null;
  return (
    <Card title="My contributions">
      <p className="text-sm text-stone-700">
        You have contributed <span className="font-mono">{formatTzs(mine.contribution)}</span>.
      </p>
      {mine.control_number ? (
        <p className="mt-2 text-sm text-stone-700">
          Pay in with mobile money to control number{" "}
          <span className="font-mono font-semibold">{mine.control_number}</span>. Each payment is
          credited to the pool and recorded as yours.
        </p>
      ) : null}
      {mine.deposits.length > 0 ? (
        <table className="mt-4 w-full" aria-label="My deposits">
          <thead className="border-b border-stone-200">
            <tr>
              <th className={th}>Received</th>
              <th className={th}>Reference</th>
              <th className={thRight}>Amount</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-stone-100">
            {mine.deposits.map((d) => (
              <tr key={d.id}>
                <td className={`${td} whitespace-nowrap`}>{formatDarTime(d.received_at)}</td>
                <td className={`${td} font-mono text-xs`}>
                  {d.provider_txn_id} · entry #{d.entry_no}
                  {d.via === "allocation" ? " (allocated)" : ""}
                </td>
                <td className={tdMoney}>{formatTzs(d.amount)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : null}
    </Card>
  );
}

function MemberTotals({ chama }: { chama: ChamaDetail }) {
  return (
    <ul className="text-sm">
      {(chama.members ?? []).map((m) => (
        <li key={`${m.user_id}-${m.joined_at}`} className="flex justify-between py-1">
          <span>{m.name}</span>
          <span className="font-mono">{formatTzs(m.contribution)}</span>
        </li>
      ))}
    </ul>
  );
}
