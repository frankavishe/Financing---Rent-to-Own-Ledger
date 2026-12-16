"use client";

import { useActionState, useState } from "react";

import type { AgreementFormState } from "@/app/admin/agreements/actions";
import { formatTzs } from "@/lib/money";
import type { AgreementSummary, Outcome } from "@/lib/rto-types";

import { FormError, FormSuccess, inputClass } from "../ui";

type Action = (prev: AgreementFormState, formData: FormData) => Promise<AgreementFormState>;

const REASON_MIN = 3;
const REASON_MAX = 500;

/** Convert or forfeit an agreement in default. Shown only for in-default agreements. */
export function EndAgreementForm({
  action,
  agreement,
}: {
  action: Action;
  agreement: AgreementSummary;
}) {
  const [state, formAction, pending] = useActionState(action, {});
  const [outcome, setOutcome] = useState<Outcome | "">("");
  const [reason, setReason] = useState("");
  const [confirmed, setConfirmed] = useState(false);

  if (agreement.status !== "in_default") return null;

  const escrow = agreement.equity.amount;
  const owed = agreement.rent_owed_now.amount + agreement.fees_owed.amount;
  const toLandlord = Math.min(escrow, owed);
  const reasonOk = reason.trim().length >= REASON_MIN && reason.trim().length <= REASON_MAX;
  const ready = outcome !== "" && reasonOk && confirmed;

  return (
    <form action={formAction} className="flex flex-col gap-3">
      <FormError message={state.error} />
      <FormSuccess message={state.success} />
      <input type="hidden" name="agreement_id" value={agreement.id} />
      <fieldset className="flex flex-col gap-2 text-sm">
        <legend className="mb-1 font-medium text-stone-800">Outcome</legend>
        <label className="flex items-center gap-2">
          <input
            type="radio"
            name="outcome"
            value="converted"
            checked={outcome === "converted"}
            onChange={() => setOutcome("converted")}
          />
          Convert to a standard lease (the tenant stays, no more equity)
        </label>
        <label className="flex items-center gap-2">
          <input
            type="radio"
            name="outcome"
            value="forfeited"
            checked={outcome === "forfeited"}
            onChange={() => setOutcome("forfeited")}
          />
          Forfeit (the rent-to-own deal ends)
        </label>
      </fieldset>
      <label className="flex flex-col gap-1 text-sm">
        <span className="font-medium text-stone-800">Reason</span>
        <textarea
          name="reason"
          value={reason}
          onChange={(e) => setReason(e.target.value)}
          maxLength={REASON_MAX}
          rows={3}
          className={inputClass}
        />
        <span className="text-xs text-stone-500">
          {REASON_MIN}–{REASON_MAX} characters. Recorded in the audit trail.
        </span>
      </label>
      <dl className="grid grid-cols-[14rem_1fr] gap-y-1 rounded-md bg-stone-50 p-3 text-sm">
        <dt className="text-stone-500">Equity escrow</dt>
        <dd className="font-mono">{formatTzs(escrow)}</dd>
        <dt className="text-stone-500">To landlord (arrears + fees)</dt>
        <dd className="font-mono">{formatTzs(toLandlord)}</dd>
        <dt className="text-stone-500">Back to tenant as credit</dt>
        <dd className="font-mono">{formatTzs(escrow - toLandlord)}</dd>
        {owed > escrow ? (
          <>
            <dt className="text-stone-500">Shortfall (not collected)</dt>
            <dd className="font-mono text-amber-800">{formatTzs(owed - escrow)}</dd>
          </>
        ) : null}
      </dl>
      <p className="text-xs text-stone-500">
        Estimate as of now; the server recomputes it, charges any fees due, and posts one settlement
        entry. This cannot be undone here.
      </p>
      <label className="flex items-center gap-2 text-sm">
        <input
          type="checkbox"
          checked={confirmed}
          onChange={(e) => setConfirmed(e.target.checked)}
        />
        I understand this ends the rent-to-own agreement
      </label>
      <button
        type="submit"
        disabled={pending || !ready}
        className="self-start rounded-md bg-red-800 px-4 py-2 font-medium text-white hover:bg-red-900 disabled:opacity-60"
      >
        {pending ? "Ending…" : "End agreement"}
      </button>
    </form>
  );
}
