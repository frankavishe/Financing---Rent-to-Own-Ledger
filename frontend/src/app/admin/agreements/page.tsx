import { Suspense } from "react";

import { Card, PageShell } from "@/components/ledger/tables";
import { AgreementForm } from "@/components/rto/AgreementForm";
import { AgreementsTable } from "@/components/rto/AgreementsTable";
import { getCurrentUser } from "@/lib/auth";
import { listAgreements } from "@/lib/rto";

import { createAgreementAction } from "./actions";

export const metadata = { title: "Agreements desk · RTO Ledger" };

export default function AdminAgreementsPage() {
  return (
    <PageShell title="Agreements desk">
      <Suspense fallback={<p className="text-stone-500">Loading agreements…</p>}>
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
        Forbidden: the agreements desk is for platform admins only.
      </p>
    );
  }
  const page = await listAgreements(100);
  return (
    <>
      <Card title="New rent-to-own agreement">
        <AgreementForm action={createAgreementAction} />
      </Card>
      <Card title={`Agreements (${page.total})`}>
        <AgreementsTable agreements={page.items} linkBase="/admin/agreements" showLandlord />
      </Card>
    </>
  );
}
