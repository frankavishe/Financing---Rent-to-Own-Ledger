import "server-only";

const API_URL = process.env.API_URL ?? "http://localhost:8000";

export type User = {
  id: string;
  full_name: string;
  phone: string;
  roles: string[];
  is_active: boolean;
  created_at: string;
};

export type TokenResponse = {
  access_token: string;
  token_type: "bearer";
  expires_in: number;
};

export class ApiError extends Error {
  constructor(
    public status: number,
    public detail: unknown,
    /** The whole JSON error body (some errors carry extra fields, e.g. attempts_left). */
    public body: unknown = null,
  ) {
    super(typeof detail === "string" ? detail : `API error ${status}`);
  }
}

/** Server-side call to the FastAPI backend. The browser never talks to the API directly. */
export async function apiFetch<T>(
  path: string,
  init: { method?: string; body?: unknown; token?: string } = {},
): Promise<T> {
  const headers: Record<string, string> = { Accept: "application/json" };
  if (init.body !== undefined) headers["Content-Type"] = "application/json";
  if (init.token) headers.Authorization = `Bearer ${init.token}`;

  const res = await fetch(`${API_URL}${path}`, {
    method: init.method ?? "GET",
    headers,
    body: init.body === undefined ? undefined : JSON.stringify(init.body),
    cache: "no-store",
  });
  const data = res.headers.get("content-type")?.includes("application/json")
    ? await res.json()
    : null;
  if (!res.ok) throw new ApiError(res.status, data?.detail ?? null, data);
  return data as T;
}

/** Turn a FastAPI error body into one human-readable message. */
export function errorMessage(err: unknown): string {
  if (err instanceof ApiError) {
    if (typeof err.detail === "string") return err.detail;
    if (Array.isArray(err.detail) && err.detail.length > 0) {
      const first = err.detail[0] as { loc?: string[]; msg?: string };
      const field = first.loc?.at(-1);
      const msg = (first.msg ?? "Invalid value").replace(/^Value error, /, "");
      return field ? `${field.replace("_", " ")}: ${msg}` : msg;
    }
  }
  return "Something went wrong. Please try again.";
}
