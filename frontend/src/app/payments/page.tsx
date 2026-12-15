import { Suspense } from "react";

import { Card, PageShell } from "@/components/ledger/tables";
import { ControlNumberCard } from "@/components/payments/ControlNumberCard";
import { EventsTable } from "@/components/payments/EventsTable";
import { getMyControlNumber, getMyReceipts } from "@/lib/payments";

export const metadata = { title: "Payments · RTO Ledger" };

export default function PaymentsPage() {
  return (
    <PageShell title="Payments">
      <Suspense fallback={<p className="text-stone-500">Loading your payments…</p>}>
        <MyPayments />
      </Suspense>
    </PageShell>
  );
}

async function MyPayments() {
  const [control, receipts] = await Promise.all([getMyControlNumber(), getMyReceipts(50)]);
  return (
    <>
      <Card title="How to pay">
        <ControlNumberCard control={control} />
      </Card>
      <Card title={`My receipts (${receipts.total})`}>
        <EventsTable events={receipts.items} />
        <p className="mt-4 text-xs text-stone-500">
          Times are shown in Dar es Salaam time. Every receipt is recorded in the ledger and
          cannot be edited.
        </p>
      </Card>
    </>
  );
}
