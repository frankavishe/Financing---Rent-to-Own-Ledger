import "server-only";

import { redirect } from "next/navigation";

import { ApiError, apiFetch } from "./api";
import type {
  AgreementDetail,
  AgreementPage,
  AgreementStatus,
  LandlordAgreements,
} from "./rto-types";
import { getSessionToken } from "./session";

/** Authenticated GET against the rent-to-own API; an expired session goes to /login. */
async function rtoGet<T>(path: string): Promise<T> {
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
    if (err instanceof ApiError && err.status === 404) return null;
    throw err;
  }
}

/** null when the current user has no active agreement as tenant. */
export const getMyAgreement = () => orNull(rtoGet<AgreementDetail>("/rto/agreements/me"));

/** The tenant's most recent agreement, active or ended (to show an outcome); null if none. */
export const getMyLastAgreement = () => orNull(rtoGet<AgreementDetail>("/rto/agreements/me/last"));

/** null when the agreement does not exist or is not visible to the current user. */
export const getAgreement = (id: string) =>
  orNull(rtoGet<AgreementDetail>(`/rto/agreements/${encodeURIComponent(id)}`));

export const listAgreements = (limit = 100, status?: AgreementStatus) =>
  rtoGet<AgreementPage>(
    `/rto/agreements?limit=${limit}${status ? `&status=${encodeURIComponent(status)}` : ""}`,
  );

export const getLandlordAgreements = () => rtoGet<LandlordAgreements>("/rto/landlord/agreements");
