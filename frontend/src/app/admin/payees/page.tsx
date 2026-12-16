import { Suspense } from "react";

import { PayeeForm, PayeeList } from "@/components/chama/PayeeForm";
import { Card, PageShell } from "@/components/ledger/tables";
import { getCurrentUser } from "@/lib/auth";
import { listPayees } from "@/lib/chama";

import { addPayeeAction, revokePayeeAction, verifyPayeeAction } from "./actions";

export const metadata = { title: "Payees · RTO Ledger" };

export default function AdminPayeesPage() {
  return (
    <PageShell title="Verified payees">
      <Suspense fallback={<p className="text-stone-500">Loading payees…</p>}>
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
        Forbidden: the payee registry is for platform admins only.
      </p>
    );
  }
  const payees = (await listPayees()) ?? [];
  return (
    <>
      <Card title="Add a payee">
        <p className="mb-3 text-sm text-stone-600">
          Chama money can only be paid to a verified land seller or surveyor. Revoking a payee
          cancels every pending request to them.
        </p>
        <PayeeForm action={addPayeeAction} />
      </Card>
      <Card title={`Payees (${payees.length})`}>
        <PayeeList
          payees={payees}
          verifyAction={verifyPayeeAction}
          revokeAction={revokePayeeAction}
        />
      </Card>
    </>
  );
}
