import { Suspense } from "react";

import { AccountsTable, Card, PageShell } from "@/components/ledger/tables";
import { getCurrentUser } from "@/lib/auth";
import { listAccounts } from "@/lib/ledger";

export const metadata = { title: "My accounts · RTO Ledger" };

export default function MyAccountsPage() {
  return (
    <PageShell title="My accounts">
      <Suspense fallback={<p className="text-stone-500">Loading your accounts…</p>}>
        <MyAccounts />
      </Suspense>
    </PageShell>
  );
}

async function MyAccounts() {
  const user = await getCurrentUser();
  const all = await listAccounts();
  // Admins receive every account from the API; this page shows only the user's own.
  const mine = all.filter((a) => a.owner_user_id === user.id);
  return (
    <Card title="Balances">
      <AccountsTable accounts={mine} linkTo />
      <p className="mt-4 text-xs text-stone-500">
        Balances are computed from the ledger and cannot be edited. Corrections appear as
        reversing entries.
      </p>
    </Card>
  );
}
