import Link from "next/link";
import { Suspense } from "react";

import { Card, PageShell } from "@/components/ledger/tables";
import { AgreementForm } from "@/components/rto/AgreementForm";
import { AgreementsTable } from "@/components/rto/AgreementsTable";
import { LateCheckButton } from "@/components/rto/LateCheckButton";
import { getCurrentUser } from "@/lib/auth";
import { listAgreements } from "@/lib/rto";
import { type AgreementStatus, STATUS_LABELS } from "@/lib/rto-types";

import { createAgreementAction, runLateCheckAction } from "./actions";

export const metadata = { title: "Agreements desk · RTO Ledger" };

const STATUSES = Object.keys(STATUS_LABELS) as AgreementStatus[];

export default function AdminAgreementsPage(props: PageProps<"/admin/agreements">) {
  return (
    <PageShell title="Agreements desk">
      <Suspense fallback={<p className="text-stone-500">Loading agreements…</p>}>
        <Desk searchParams={props.searchParams} />
      </Suspense>
    </PageShell>
  );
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
        Forbidden: the agreements desk is for platform admins only.
      </p>
    );
  }
  const raw = (await searchParams).status;
  const status = STATUSES.find((s) => s === raw);
  const page = await listAgreements(100, status);
  return (
    <>
      <Card title="New rent-to-own agreement">
        <AgreementForm action={createAgreementAction} />
      </Card>
      <Card title="Missed payments">
        <p className="mb-3 text-sm text-stone-600">
          Late fees are charged automatically when a payment arrives and by the daily{" "}
          <code className="font-mono text-xs">assess-late</code> command. Run the check now to
          charge any fee that has fallen due.
        </p>
        <LateCheckButton action={runLateCheckAction} />
      </Card>
      <Card title={`Agreements (${page.total})`}>
        <nav aria-label="Filter by status" className="mb-4 flex flex-wrap gap-2 text-sm">
          <FilterLink href="/admin/agreements" active={!status} label="All" />
          {STATUSES.map((s) => (
            <FilterLink
              key={s}
              href={`/admin/agreements?status=${s}`}
              active={status === s}
              label={STATUS_LABELS[s]}
            />
          ))}
        </nav>
        <AgreementsTable agreements={page.items} linkBase="/admin/agreements" showLandlord />
      </Card>
    </>
  );
}

function FilterLink({ href, active, label }: { href: string; active: boolean; label: string }) {
  return (
    <Link
      href={href}
      aria-current={active ? "page" : undefined}
      className={`rounded-full border px-3 py-1 ${
        active
          ? "border-emerald-800 bg-emerald-800 text-white"
          : "border-stone-300 text-stone-700 hover:bg-stone-100"
      }`}
    >
      {label}
    </Link>
  );
}
