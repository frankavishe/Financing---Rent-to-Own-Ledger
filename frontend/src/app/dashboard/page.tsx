import Link from "next/link";
import { Suspense } from "react";

import { logoutAction } from "@/app/(auth)/actions";
import { getCurrentUser } from "@/lib/auth";

export const metadata = { title: "Dashboard · RTO Ledger" };

const ROLE_LABELS: Record<string, string> = {
  tenant: "Tenant",
  landlord: "Landlord / developer",
  lender: "Lender",
  chama_admin: "Chama admin",
  chama_member: "Chama member",
  platform_admin: "Platform admin",
};

export default function DashboardPage() {
  return (
    <main className="mx-auto w-full max-w-3xl flex-1 px-4 py-10">
      <div className="mb-8 flex items-center justify-between">
        <h1 className="text-2xl font-semibold text-stone-900">Dashboard</h1>
        <form action={logoutAction}>
          <button
            type="submit"
            className="rounded-md border border-stone-300 px-3 py-1.5 text-sm hover:bg-stone-100"
          >
            Sign out
          </button>
        </form>
      </div>
      {/* Reading the session is request-time work, so it streams in behind a boundary. */}
      <Suspense fallback={<p className="text-stone-500">Loading your account…</p>}>
        <Account />
      </Suspense>
    </main>
  );
}

async function Account() {
  const user = await getCurrentUser();
  return (
    <section className="rounded-xl border border-stone-200 bg-white p-6 shadow-sm">
      <p className="text-lg text-stone-900">
        Karibu, <span className="font-semibold">{user.full_name}</span>
      </p>
      <dl className="mt-4 grid grid-cols-[8rem_1fr] gap-y-2 text-sm">
        <dt className="text-stone-500">Phone</dt>
        <dd className="font-mono text-stone-900">{user.phone}</dd>
        <dt className="text-stone-500">User ID</dt>
        <dd className="font-mono text-xs text-stone-700">{user.id}</dd>
        <dt className="text-stone-500">Roles</dt>
        <dd className="flex flex-wrap gap-2">
          {user.roles.map((role) => (
            <span
              key={role}
              data-role={role}
              className="rounded-full bg-emerald-50 px-2.5 py-0.5 text-xs font-medium text-emerald-900 ring-1 ring-emerald-200"
            >
              {ROLE_LABELS[role] ?? role}
            </span>
          ))}
        </dd>
      </dl>
      <nav className="mt-6 flex flex-wrap gap-3 border-t border-stone-100 pt-4 text-sm">
        <Link
          href="/ledger"
          className="rounded-md bg-emerald-800 px-3 py-1.5 font-medium text-white hover:bg-emerald-900"
        >
          My accounts
        </Link>
        <Link
          href="/payments"
          className="rounded-md bg-emerald-800 px-3 py-1.5 font-medium text-white hover:bg-emerald-900"
        >
          Payments
        </Link>
        {user.roles.includes("tenant") ? (
          <Link
            href="/home"
            className="rounded-md bg-emerald-800 px-3 py-1.5 font-medium text-white hover:bg-emerald-900"
          >
            My home
          </Link>
        ) : null}
        {user.roles.includes("landlord") ? (
          <Link
            href="/landlord"
            className="rounded-md bg-emerald-800 px-3 py-1.5 font-medium text-white hover:bg-emerald-900"
          >
            My properties
          </Link>
        ) : null}
        {user.roles.includes("chama_admin") || user.roles.includes("chama_member") ? (
          <Link
            href="/chama"
            className="rounded-md bg-emerald-800 px-3 py-1.5 font-medium text-white hover:bg-emerald-900"
          >
            My Chamas
          </Link>
        ) : null}
        {user.roles.includes("platform_admin") ? (
          <>
            <Link
              href="/admin/ledger"
              className="rounded-md border border-stone-300 px-3 py-1.5 hover:bg-stone-100"
            >
              Ledger admin
            </Link>
            <Link
              href="/admin/payments"
              className="rounded-md border border-stone-300 px-3 py-1.5 hover:bg-stone-100"
            >
              Payments desk
            </Link>
            <Link
              href="/admin/agreements"
              className="rounded-md border border-stone-300 px-3 py-1.5 hover:bg-stone-100"
            >
              Agreements desk
            </Link>
            <Link
              href="/admin/chamas"
              className="rounded-md border border-stone-300 px-3 py-1.5 hover:bg-stone-100"
            >
              Chamas
            </Link>
            <Link
              href="/admin/payees"
              className="rounded-md border border-stone-300 px-3 py-1.5 hover:bg-stone-100"
            >
              Payees
            </Link>
          </>
        ) : null}
      </nav>
    </section>
  );
}
