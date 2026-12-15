import "server-only";

import { redirect } from "next/navigation";

import { ApiError, apiFetch, type User } from "./api";
import { getSessionToken } from "./session";

/**
 * Data Access Layer: the current signed-in user, or redirect to /login.
 * Reads the session cookie, so callers must render inside a <Suspense> boundary.
 * Not cached: roles and deactivation must take effect immediately.
 */
export async function getCurrentUser(): Promise<User> {
  const token = await getSessionToken();
  if (!token) redirect("/login");
  try {
    return await apiFetch<User>("/auth/me", { token });
  } catch (err) {
    if (err instanceof ApiError && err.status === 401) redirect("/login");
    throw err;
  }
}
