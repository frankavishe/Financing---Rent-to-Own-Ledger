import Link from "next/link";

import { LoginForm } from "@/components/LoginForm";
import { AuthCard } from "@/components/ui";

import { loginAction } from "../actions";

export const metadata = { title: "Sign in · RTO Ledger" };

export default function LoginPage() {
  return (
    <AuthCard title="Sign in">
      <LoginForm action={loginAction} />
      <p className="mt-6 text-sm text-stone-600">
        New here?{" "}
        <Link href="/register" className="font-medium text-emerald-800 underline">
          Create an account
        </Link>
      </p>
    </AuthCard>
  );
}
