import { notFound } from "next/navigation";
import { Suspense } from "react";

import { Card, PageShell } from "@/components/ledger/tables";
import { ApplyCreditButton } from "@/components/rto/ApplyCreditButton";
import { CapTable } from "@/components/rto/CapTable";
import { CoBuyersPanel } from "@/components/rto/CoBuyersPanel";
import { EndAgreementForm } from "@/components/rto/EndAgreementForm";
import { LateFeesTable } from "@/components/rto/LateFeesTable";
import { OwnershipCard } from "@/components/rto/OwnershipCard";
import { SplitHistory } from "@/components/rto/SplitHistory";
import { getCurrentUser } from "@/lib/auth";
import { formatTzs } from "@/lib/money";
import { getAgreement } from "@/lib/rto";

import {
  addCoBuyerAction,
  applyCreditAction,
  endAgreementAction,
  removeCoBuyerAction,
} from "../actions";

export const metadata = { title: "Agreement · RTO Ledger" };

export default function AgreementPage(
  props: PageProps<"/admin/agreements/[id]">,
) {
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
      <p
        role="alert"
        className="rounded-md border border-red-200 bg-red-50 p-4 text-red-800"
      >
        Forbidden: the agreements desk is for platform admins only.
      </p>
    );
  }
  const { id } = await params;
  const agreement = await getAgreement(id);
  if (!agreement) notFound();
  const withCredit = agreement.co_buyers.filter(
    (c) => c.left_at === null && (c.unapplied_credit?.amount ?? 0) > 0,
  );

  return (
    <>
      <OwnershipCard agreement={agreement} />
      <Card title="Parties and accounts">
        <dl className="grid grid-cols-[10rem_1fr] gap-y-2 text-sm">
          <dt className="text-stone-500">Lead co-buyer</dt>
          <dd>{agreement.tenant.name}</dd>
          <dt className="text-stone-500">Landlord</dt>
          <dd>{agreement.landlord.name}</dd>
          <dt className="text-stone-500">Equity escrow</dt>
          <dd className="font-mono">{agreement.escrow_account_code}</dd>
          <dt className="text-stone-500">Rent payable</dt>
          <dd className="font-mono">{agreement.rent_payable_account_code}</dd>
        </dl>
      </Card>
      <Card title={`Co-buyers (${agreement.co_buyer_count})`}>
        <CoBuyersPanel
          agreementId={agreement.id}
          active={agreement.is_active}
          coBuyers={agreement.co_buyers}
          capTable={agreement.cap_table}
          addAction={addCoBuyerAction}
          removeAction={removeCoBuyerAction}
        />
      </Card>
      <Card title="Cap table">
        <CapTable table={agreement.cap_table} />
      </Card>
      {agreement.is_active ? (
        <Card title="Unapplied credit">
          <p className="mb-3 text-sm text-stone-600">
            Applying a co-buyer&apos;s credit pays late fees first, then rent
            owed, then equity credited to that co-buyer.
          </p>
          {withCredit.length === 0 ? (
            <p className="text-sm text-stone-500">
              No co-buyer has unapplied credit.
            </p>
          ) : (
            <ul className="flex flex-col gap-3">
              {withCredit.map((c) => (
                <li key={c.user_id} className="flex flex-col gap-1">
                  <span className="text-sm">
                    {c.name}:{" "}
                    {c.unapplied_credit ? formatTzs(c.unapplied_credit) : null}
                  </span>
                  <ApplyCreditButton
                    action={applyCreditAction}
                    agreementId={agreement.id}
                    userId={c.user_id}
                    label={`Apply ${c.name}'s credit`}
                  />
                </li>
              ))}
            </ul>
          )}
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
