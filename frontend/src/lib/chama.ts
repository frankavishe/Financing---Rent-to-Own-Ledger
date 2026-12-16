import "server-only";

import { redirect } from "next/navigation";

import { ApiError, apiFetch } from "./api";
import type { ChamaDetail, ChamaSummary, Payee, PayeeStatus, SmsMessage } from "./chama-types";
import { getSessionToken } from "./session";

/** Authenticated GET against the Chama API; an expired session goes to /login. */
async function chamaGet<T>(path: string): Promise<T> {
  const token = await getSessionToken();
  if (!token) redirect("/login");
  try {
    return await apiFetch<T>(path, { token });
  } catch (err) {
    if (err instanceof ApiError && err.status === 401) redirect("/login");
    throw err;
  }
}

async function orNull<T>(promise: Promise<T>): Promise<T | null> {
  try {
    return await promise;
  } catch (err) {
    if (err instanceof ApiError && (err.status === 404 || err.status === 403)) return null;
    throw err;
  }
}

/** The caller's Chamas (all of them for a platform admin). */
export const listChamas = () => chamaGet<ChamaSummary[]>("/chama");

/** null when the Chama does not exist or the caller cannot see it. */
export const getChama = (id: string) =>
  orNull(chamaGet<ChamaDetail>(`/chama/${encodeURIComponent(id)}`));

/** null when the caller may not list payees with this filter. */
export const listPayees = (status?: PayeeStatus) =>
  orNull(chamaGet<Payee[]>(`/payees${status ? `?status=${status}` : ""}`));

/** Development only: codes the mock SMS adapter sent to the caller; null when disabled. */
export const getSmsOutbox = () => orNull(chamaGet<SmsMessage[]>("/chama/dev/sms-outbox"));
