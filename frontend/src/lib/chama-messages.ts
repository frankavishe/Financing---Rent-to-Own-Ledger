import { ApiError, errorMessage } from "./api";

/** The error for a failed approve/reject: a wrong code also says how many tries are left. */
export function decisionErrorMessage(err: unknown): string {
  const message = errorMessage(err);
  if (!(err instanceof ApiError)) return message;
  const left = (err.body as { attempts_left?: unknown } | null)?.attempts_left;
  if (typeof left !== "number") return message;
  return `${message} · ${left} ${left === 1 ? "attempt" : "attempts"} left`;
}
