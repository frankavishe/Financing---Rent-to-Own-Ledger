import { formatDarTime, formatTzs } from "@/lib/money";
import {
  type AgreementSummary,
  STATUS_LABELS,
  formatCalendarDate,
  ownershipWidth,
} from "@/lib/rto-types";

import { StatusBadge } from "./StatusBadge";

/**
 * The agreement's stake in the home: ownership %, equity, rent and fees owed, and status.
 * `ownReturn` (a co-buyer's own page) labels the ending's return as "your share".
 */
export function OwnershipCard({
  agreement,
  ownReturn = false,
}: {
  agreement: AgreementSummary;
  ownReturn?: boolean;
}) {
  const a = agreement;
  return (
    <section
      aria-label="Ownership"
      className="rounded-xl border border-stone-200 bg-white p-6 shadow-sm"
    >
      <div className="flex items-center justify-between gap-3">
        <p className="text-sm text-stone-500">{a.property_label}</p>
        <StatusBadge status={a.status} />
      </div>
      {a.ending ? null : <Lateness agreement={a} />}
      <p className="mt-1 text-5xl font-semibold tracking-tight text-emerald-900">
        <span data-testid="ownership-pct">{a.ownership_pct}%</span>
        <span className="ml-2 text-base font-normal text-stone-500">owned</span>
      </p>
      <div
        role="progressbar"
        aria-label="Ownership"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={Number(a.ownership_pct)}
        aria-valuetext={`${a.ownership_pct}%`}
        className="mt-4 h-3 w-full overflow-hidden rounded-full bg-stone-100"
      >
        <div
          className="h-full rounded-full bg-emerald-700"
          style={{ width: ownershipWidth(a.ownership_pct) }}
        />
      </div>
      <dl className="mt-6 grid grid-cols-1 gap-x-8 gap-y-3 text-sm sm:grid-cols-2">
        <Figure label="Equity paid" value={formatTzs(a.equity)} />
        <Figure label="Remaining to own" value={formatTzs(a.remaining)} />
        <Figure label="Purchase price" value={formatTzs(a.purchase_price)} />
        <Figure label="Monthly rent" value={formatTzs(a.monthly_rent)} />
        <Figure
          label="Rent owed now"
          value={formatTzs(a.rent_owed_now)}
          emphasis={a.rent_owed_now.amount > 0}
        />
        <Figure
          label="Late fees owed"
          value={formatTzs(a.fees_owed)}
          emphasis={a.fees_owed.amount > 0}
        />
        <Figure
          label="Unapplied credit"
          value={formatTzs(a.unapplied_credit)}
        />
        <Figure
          label="Paid to landlord (rent + fees)"
          value={formatTzs(a.paid_to_landlord)}
        />
        <Figure label="Started" value={formatCalendarDate(a.start_date)} />
        <Figure
          label="Late terms"
          value={`${a.grace_days} days grace · ${a.late_fee_pct}% fee · default after ${a.default_after_months}`}
        />
      </dl>
      {a.ending ? (
        <EndingPanel agreement={a} ownReturn={ownReturn} />
      ) : a.is_active ? null : (
        <p className="mt-4 text-sm text-amber-800">
          This agreement is no longer active.
        </p>
      )}
    </section>
  );
}

function Figure({
  label,
  value,
  emphasis = false,
}: {
  label: string;
  value: string;
  emphasis?: boolean;
}) {
  return (
    <div className="flex items-baseline justify-between gap-4 border-b border-stone-100 pb-2">
      <dt className="text-stone-500">{label}</dt>
      <dd
        className={`font-mono ${emphasis ? "font-semibold text-amber-800" : "text-stone-900"}`}
      >
        {value}
      </dd>
    </div>
  );
}

function Lateness({ agreement: a }: { agreement: AgreementSummary }) {
  return (
    <div className="mt-3 text-sm" data-testid="lateness">
      {a.late_months > 0 ? (
        <p
          className={
            a.status === "in_default" ? "text-red-800" : "text-amber-800"
          }
        >
          {STATUS_LABELS[a.status]}: {a.late_months}{" "}
          {a.late_months === 1 ? "month" : "months"} unpaid past the grace
          period, {a.days_late} {a.days_late === 1 ? "day" : "days"} late.
        </p>
      ) : (
        <p className="text-stone-600">
          All rent is paid within its grace period.
        </p>
      )}
      {a.overdue_amount.amount > 0 ? (
        <p
          className={
            a.status === "in_default" ? "text-red-800" : "text-amber-800"
          }
        >
          <strong>Overdue now: {formatTzs(a.overdue_amount)}</strong> (unpaid
          rent past its grace period, plus late fees). Pay this now.
        </p>
      ) : null}
      {a.next_due_date && a.next_grace_deadline ? (
        <p className="text-stone-600">
          Next rent due {formatCalendarDate(a.next_due_date)}; pay by{" "}
          <strong>{formatCalendarDate(a.next_grace_deadline)}</strong> to avoid
          a {a.late_fee_pct}% late fee on that month.
        </p>
      ) : null}
    </div>
  );
}

function EndingPanel({
  agreement: a,
  ownReturn,
}: {
  agreement: AgreementSummary;
  ownReturn: boolean;
}) {
  const e = a.ending;
  if (!e) return null;
  const coBuying = a.co_buyer_count > 1;
  return (
    <div className="mt-4 rounded-md border border-stone-200 bg-stone-50 p-4 text-sm">
      <p className="font-medium text-stone-900">
        This agreement was{" "}
        {e.outcome === "converted"
          ? "converted to a standard lease"
          : "forfeited"}{" "}
        on {formatDarTime(e.ended_at)}.
      </p>
      {e.reason ? (
        <p className="mt-1 text-stone-600">Reason: {e.reason}</p>
      ) : null}
      <dl className="mt-3 grid grid-cols-1 gap-x-8 gap-y-2 sm:grid-cols-2">
        <Figure
          label="Equity escrow at the end"
          value={formatTzs(e.escrow_balance)}
        />
        <Figure
          label="Paid to landlord (arrears + fees)"
          value={formatTzs(e.to_landlord)}
        />
        <Figure
          label={
            coBuying
              ? "Returned to co-buyers as credit"
              : "Returned to tenant as credit"
          }
          value={formatTzs(e.to_tenant)}
        />
        {coBuying
          ? e.returns.map((r) => (
              <Figure
                key={r.user_id}
                label={
                  ownReturn
                    ? "Your share, returned as credit"
                    : `Returned to ${r.name}`
                }
                value={formatTzs(r.amount)}
                emphasis={ownReturn}
              />
            ))
          : null}
        {e.shortfall.amount > 0 ? (
          <Figure
            label="Shortfall (not collected)"
            value={formatTzs(e.shortfall)}
            emphasis
          />
        ) : null}
      </dl>
    </div>
  );
}
