import Link from "next/link";

import { RegisterForm } from "@/components/RegisterForm";
import { AuthCard } from "@/components/ui";

import { registerAction } from "../actions";

export const metadata = { title: "Create account · RTO Ledger" };

export default function RegisterPage() {
  return (
    <AuthCard title="Create your account">
      <RegisterForm action={registerAction} />
      <p className="mt-6 text-sm text-stone-600">
        Already registered?{" "}
        <Link href="/login" className="font-medium text-emerald-800 underline">
          Sign in
        </Link>
      </p>
    </AuthCard>
  );
}
