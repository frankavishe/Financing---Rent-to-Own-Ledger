import { type AgreementStatus, STATUS_LABELS } from "@/lib/rto-types";

const STYLES: Record<AgreementStatus, string> = {
  current: "border-emerald-200 bg-emerald-50 text-emerald-900",
  late: "border-amber-300 bg-amber-50 text-amber-900",
  in_default: "border-red-300 bg-red-50 text-red-900",
  converted: "border-stone-300 bg-stone-100 text-stone-700",
  forfeited: "border-stone-300 bg-stone-100 text-stone-700",
};

/** The agreement's payment status, worked out by the API from the ledger and the date. */
export function StatusBadge({ status }: { status: AgreementStatus }) {
  return (
    <span
      data-status={status}
      aria-label={`Status: ${STATUS_LABELS[status]}`}
      className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs font-medium ${STYLES[status]}`}
    >
      {STATUS_LABELS[status]}
    </span>
  );
}
