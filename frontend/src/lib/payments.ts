import "server-only";

import { redirect } from "next/navigation";

import { ApiError, apiFetch } from "./api";
import type { ControlNumber, PaymentEventPage, PaymentStatus } from "./payments-types";
import { getSessionToken } from "./session";

/** Authenticated GET against the payments API; an expired session goes to /login. */
async function paymentsGet<T>(path: string): Promise<T> {
  const token = await getSessionToken();
  if (!token) redirect("/login");
  try {
    return await apiFetch<T>(path, { token });
  } catch (err) {
    if (err instanceof ApiError && err.status === 401) redirect("/login");
    throw err;
  }
}

/** null when no control number has been issued to the current user. */
export async function getMyControlNumber(): Promise<ControlNumber | null> {
  try {
    return await paymentsGet<ControlNumber>("/payments/control-numbers/me");
  } catch (err) {
    if (err instanceof ApiError && err.status === 404) return null;
    throw err;
  }
}

export const getMyReceipts = (limit = 50) =>
  paymentsGet<PaymentEventPage>(`/payments/receipts/me?limit=${limit}`);

export function listPaymentEvents(status: PaymentStatus | null, limit = 50) {
  const q = new URLSearchParams({ limit: String(limit) });
  if (status) q.set("status", status);
  return paymentsGet<PaymentEventPage>(`/payments/events?${q}`);
}
