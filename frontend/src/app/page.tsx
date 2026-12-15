import Link from "next/link";

export default function Home() {
  return (
    <main className="mx-auto flex w-full max-w-3xl flex-1 flex-col justify-center gap-6 px-4 py-16">
      <p className="text-sm font-medium uppercase tracking-wide text-emerald-800">
        Dar es Salaam · Rent-to-own · Chama land pooling
      </p>
      <h1 className="text-4xl font-semibold leading-tight text-stone-900">
        Turn your mobile-money payments into bank-grade proof.
      </h1>
      <p className="max-w-xl text-lg text-stone-600">
        An auditable ledger for rent-to-own homes, co-buying and group land purchases, built
        for people whose income doesn&apos;t come with a payslip.
      </p>
      <div className="flex gap-3">
        <Link
          href="/register"
          className="rounded-md bg-emerald-800 px-4 py-2 font-medium text-white hover:bg-emerald-900"
        >
          Create an account
        </Link>
        <Link
          href="/login"
          className="rounded-md border border-stone-300 px-4 py-2 font-medium text-stone-800 hover:bg-stone-100"
        >
          Sign in
        </Link>
      </div>
    </main>
  );
}
