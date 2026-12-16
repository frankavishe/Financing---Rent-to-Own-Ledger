import { notFound } from "next/navigation";
import { Suspense } from "react";

import { Card, PageShell } from "@/components/ledger/tables";
import { ApplyCreditButton } from "@/components/rto/ApplyCreditButton";
import { EndAgreementForm } from "@/components/rto/EndAgreementForm";
import { LateFeesTable } from "@/components/rto/LateFeesTable";
import { OwnershipCard } from "@/components/rto/OwnershipCard";
import { SplitHistory } from "@/components/rto/SplitHistory";
import { getCurrentUser } from "@/lib/auth";
import { formatTzs } from "@/lib/money";
import { getAgreement } from "@/lib/rto";

import { applyCreditAction, endAgreementAction } from "../actions";

export const metadata = { title: "Agreement · RTO Ledger" };

export default function AgreementPage(props: PageProps<"/admin/agreements/[id]">) {
  return (
    <PageShell title="Rent-to-own agreement">
      <Suspense fallback={<p className="text-stone-500">Loading agreement…</p>}>
        <Detail params={props.params} />
      </Suspense>
    </PageShell>
  );
}

async function Detail({ params }: { params: Promise<{ id: string }> }) {
  const user = await getCurrentUser();
  if (!user.roles.includes("platform_admin")) {
    return (
      <p role="alert" className="rounded-md border border-red-200 bg-red-50 p-4 text-red-800">
        Forbidden: the agreements desk is for platform admins only.
      </p>
    );
  }
  const { id } = await params;
  const agreement = await getAgreement(id);
  if (!agreement) notFound();

  return (
    <>
      <OwnershipCard agreement={agreement} />
      <Card title="Parties and accounts">
        <dl className="grid grid-cols-[10rem_1fr] gap-y-2 text-sm">
          <dt className="text-stone-500">Tenant</dt>
          <dd>{agreement.tenant.name}</dd>
          <dt className="text-stone-500">Landlord</dt>
          <dd>{agreement.landlord.name}</dd>
          <dt className="text-stone-500">Equity escrow</dt>
          <dd className="font-mono">{agreement.escrow_account_code}</dd>
          <dt className="text-stone-500">Rent payable</dt>
          <dd className="font-mono">{agreement.rent_payable_account_code}</dd>
        </dl>
      </Card>
      {agreement.is_active ? (
        <Card title="Unapplied credit">
          <p className="mb-3 text-sm text-stone-600">
            The tenant has {formatTzs(agreement.unapplied_credit)} not yet applied. Applying it pays
            late fees first, then rent owed, then equity.
          </p>
          <ApplyCreditButton action={applyCreditAction} agreementId={agreement.id} />
        </Card>
      ) : null}
      {agreement.status === "in_default" ? (
        <Card title="End agreement (in default)">
          <EndAgreementForm action={endAgreementAction} agreement={agreement} />
        </Card>
      ) : null}
      <Card title="Late fees">
        <LateFeesTable fees={agreement.late_fees} />
      </Card>
      <Card title="Split history">
        <SplitHistory splits={agreement.splits} />
      </Card>
    </>
  );
}
