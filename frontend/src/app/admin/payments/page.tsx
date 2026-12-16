import Link from "next/link";
import { Suspense } from "react";

import { Card, PageShell } from "@/components/ledger/tables";
import { AllocateForm, type ChamaTarget } from "@/components/payments/AllocateForm";
import { EventsTable } from "@/components/payments/EventsTable";
import { IssueForm } from "@/components/payments/IssueForm";
import { SimulateForm } from "@/components/payments/SimulateForm";
import { getCurrentUser } from "@/lib/auth";
import { getChama, listChamas } from "@/lib/chama";
import { listPaymentEvents } from "@/lib/payments";
import { PAYMENT_STATUSES, type PaymentStatus } from "@/lib/payments-types";

import { allocatePaymentAction, issueControlNumberAction, simulatePaymentAction } from "./actions";

export const metadata = { title: "Payments desk · RTO Ledger" };

export default function AdminPaymentsPage(props: PageProps<"/admin/payments">) {
  return (
    <PageShell title="Payments desk">
      <Suspense fallback={<p className="text-stone-500">Loading payments…</p>}>
        <Desk searchParams={props.searchParams} />
      </Suspense>
    </PageShell>
  );
}

function parseStatus(raw: string | string[] | undefined): PaymentStatus | null {
  const value = Array.isArray(raw) ? raw[0] : raw;
  return PAYMENT_STATUSES.some((s) => s.value && s.value === value)
    ? (value as PaymentStatus)
    : null;
}

async function Desk({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const user = await getCurrentUser();
  if (!user.roles.includes("platform_admin")) {
    return (
      <p role="alert" className="rounded-md border border-red-200 bg-red-50 p-4 text-red-800">
        Forbidden: the payments desk is for platform admins only.
      </p>
    );
  }
  const status = parseStatus((await searchParams).status);
  const page = await listPaymentEvents(status, 100);
  const chamas = page.items.some((e) => e.status === "suspense") ? await chamaTargets() : [];

  return (
    <>
      <div className="grid gap-8 lg:grid-cols-2">
        <Card title="Issue control number">
          <IssueForm action={issueControlNumberAction} />
        </Card>
        {page.simulator_enabled ? (
          <Card title="Simulate payment (development)">
            <SimulateForm action={simulatePaymentAction} />
          </Card>
        ) : null}
      </div>

      <Card title={`Incoming payments (${page.total})`}>
        <nav aria-label="Filter by status" className="mb-4 flex flex-wrap gap-2 text-sm">
          {PAYMENT_STATUSES.map((s) => {
            const active = (status ?? "") === s.value;
            return (
              <Link
                key={s.value || "all"}
                href={s.value ? `/admin/payments?status=${s.value}` : "/admin/payments"}
                aria-current={active ? "page" : undefined}
                className={
                  active
                    ? "rounded-full bg-emerald-800 px-3 py-1 text-white"
                    : "rounded-full border border-stone-300 px-3 py-1 hover:bg-stone-100"
                }
              >
                {s.label}
              </Link>
            );
          })}
        </nav>
        <EventsTable
          events={page.items}
          showPayer
          action={(event) =>
            event.status === "suspense" ? (
              <AllocateForm action={allocatePaymentAction} eventId={event.id} chamas={chamas} />
            ) : null
          }
        />
      </Card>
    </>
  );
}

/** Chamas and their live members, for allocating a suspense payment to a member (phase 007). */
async function chamaTargets(): Promise<ChamaTarget[]> {
  const summaries = await listChamas();
  const details = await Promise.all(summaries.map((c) => getChama(c.id)));
  return details.flatMap((d) =>
    d
      ? [
          {
            id: d.id,
            name: d.name,
            members: (d.members ?? [])
              .filter((m) => m.removed_at === null)
              .map((m) => ({ user_id: m.user_id, name: m.name })),
          },
        ]
      : [],
  );
}
