import { formatTzs } from "@/lib/money";
import { type AgreementSummary, formatCalendarDate, ownershipWidth } from "@/lib/rto-types";

/** The tenant's stake in the home: ownership %, equity paid, what is left and rent owed. */
export function OwnershipCard({ agreement }: { agreement: AgreementSummary }) {
  const a = agreement;
  return (
    <section
      aria-label="Ownership"
      className="rounded-xl border border-stone-200 bg-white p-6 shadow-sm"
    >
      <p className="text-sm text-stone-500">{a.property_label}</p>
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
        <Figure label="Unapplied credit" value={formatTzs(a.unapplied_credit)} />
        <Figure label="Rent paid so far" value={formatTzs(a.rent_applied)} />
        <Figure label="Started" value={formatCalendarDate(a.start_date)} />
      </dl>
      {a.is_active ? null : (
        <p className="mt-4 text-sm text-amber-800">This agreement is no longer active.</p>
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
      <dd className={`font-mono ${emphasis ? "font-semibold text-amber-800" : "text-stone-900"}`}>
        {value}
      </dd>
    </div>
  );
}
