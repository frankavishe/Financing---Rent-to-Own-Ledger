import { Suspense } from "react";

import { Card, PageShell } from "@/components/ledger/tables";
import { AgreementsTable } from "@/components/rto/AgreementsTable";
import { CapTable } from "@/components/rto/CapTable";
import { getCurrentUser } from "@/lib/auth";
import { getLandlordAgreements } from "@/lib/rto";

export const metadata = { title: "My properties · RTO Ledger" };

export default function LandlordPage() {
  return (
    <PageShell title="My rent-to-own properties">
      <Suspense
        fallback={<p className="text-stone-500">Loading your agreements…</p>}
      >
        <Agreements />
      </Suspense>
    </PageShell>
  );
}

async function Agreements() {
  const user = await getCurrentUser();
  if (!user.roles.includes("landlord")) {
    return (
      <p
        role="alert"
        className="rounded-md border border-red-200 bg-red-50 p-4 text-red-800"
      >
        Forbidden: this page is for landlords only.
      </p>
    );
  }
  const { items } = await getLandlordAgreements();
  return (
    <>
      <Card title={`Agreements (${items.length})`}>
        <AgreementsTable agreements={items} />
        <p className="mt-4 text-xs text-stone-500">
          Read-only. Rent and late fees received are credited to your rent
          payable account; equity is held in each agreement&apos;s escrow. A
          month is late once its grace period passes.
        </p>
      </Card>
      {items.map((a) => (
        <Card key={a.id} title={`Co-buyers · ${a.property_label}`}>
          <CapTable table={a.cap_table} />
        </Card>
      ))}
    </>
  );
}
