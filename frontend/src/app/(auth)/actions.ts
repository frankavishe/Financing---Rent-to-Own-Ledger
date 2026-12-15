"use server";

import { redirect } from "next/navigation";

import { apiFetch, errorMessage, type TokenResponse } from "@/lib/api";
import { clearSession, setSession } from "@/lib/session";

export type FormState = {
  error?: string;
  // Echo back non-secret fields so the form keeps them after an error (never the password).
  fields?: Record<string, string>;
};

const str = (fd: FormData, key: string) => String(fd.get(key) ?? "");

async function signIn(phone: string, password: string) {
  const token = await apiFetch<TokenResponse>("/auth/login", {
    method: "POST",
    body: { phone, password },
  });
  await setSession(token.access_token, token.expires_in);
}

export async function loginAction(_prev: FormState, formData: FormData): Promise<FormState> {
  const phone = str(formData, "phone");
  try {
    await signIn(phone, str(formData, "password"));
  } catch (err) {
    return { error: errorMessage(err), fields: { phone } };
  }
  redirect("/dashboard");
}

export async function registerAction(_prev: FormState, formData: FormData): Promise<FormState> {
  const fields = {
    full_name: str(formData, "full_name"),
    phone: str(formData, "phone"),
    role: str(formData, "role"),
  };
  const password = str(formData, "password");
  try {
    await apiFetch("/auth/register", { method: "POST", body: { ...fields, password } });
    await signIn(fields.phone, password);
  } catch (err) {
    return { error: errorMessage(err), fields };
  }
  redirect("/dashboard");
}

export async function logoutAction() {
  await clearSession();
  redirect("/login");
}
