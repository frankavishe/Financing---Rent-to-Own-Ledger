import Link from "next/link";

export default function AccountNotFound() {
  return (
    <main className="mx-auto w-full max-w-3xl flex-1 px-4 py-10">
      <h1 className="text-2xl font-semibold text-stone-900">Account not found</h1>
      <p className="mt-2 text-stone-600">
        This account does not exist or you do not have access to it.
      </p>
      <Link href="/ledger" className="mt-4 inline-block text-emerald-800 hover:underline">
        ← My accounts
      </Link>
    </main>
  );
}
