import Link from "next/link";
import { Suspense } from "react";

import { Card, PageShell } from "@/components/ledger/tables";
import { CapTable } from "@/components/rto/CapTable";
import { LateFeesTable } from "@/components/rto/LateFeesTable";
import { OwnershipCard } from "@/components/rto/OwnershipCard";
import { SplitHistory } from "@/components/rto/SplitHistory";
import { getMyAgreement, getMyLastAgreement } from "@/lib/rto";

export const metadata = { title: "My home · RTO Ledger" };

export default function HomePage() {
  return (
    <PageShell title="My home">
      <Suspense fallback={<p className="text-stone-500">Loading your home…</p>}>
        <MyHome />
      </Suspense>
    </PageShell>
  );
}

async function MyHome() {
  // An ended agreement is no longer "mine", but its outcome and refund still matter.
  const agreement = (await getMyAgreement()) ?? (await getMyLastAgreement());
  if (!agreement) {
    return (
      <Card title="No rent-to-own agreement yet">
        <p className="text-sm text-stone-600">
          You have no rent-to-own agreement yet. Once one is set up, every
          payment you make is split automatically: rent first, and the rest
          builds your ownership of the home.
        </p>
        <p className="mt-3 text-sm">
          <Link href="/payments" className="text-emerald-800 hover:underline">
            See your payments
          </Link>
        </p>
      </Card>
    );
  }
  return (
    <>
      <OwnershipCard agreement={agreement} ownReturn />
      {agreement.co_buyers.length > 1 ? (
        <Card title="Co-buyers and their shares">
          <CapTable table={agreement.cap_table} />
          <p className="mt-4 text-xs text-stone-500">
            Each co-buyer&apos;s share is the equity their own payments built.
            Rent is shared: the first payment each month covers it, whoever
            makes it.
          </p>
        </Card>
      ) : null}
      {agreement.late_fees.length > 0 ? (
        <Card title="Late fees">
          <LateFeesTable fees={agreement.late_fees} />
        </Card>
      ) : null}
      <Card title="How your payments were split">
        <SplitHistory splits={agreement.splits} />
        <p className="mt-4 text-xs text-stone-500">
          Each payment pays any late fees first, then the rent that is due; the
          rest goes to your equity escrow. Money beyond what is owed stays as
          unapplied credit. Every split is a permanent ledger entry.
        </p>
      </Card>
    </>
  );
}
