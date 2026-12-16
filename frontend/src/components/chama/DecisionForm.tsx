"use client";

import { useActionState, useState } from "react";

import { FormError, FormSuccess, inputClass } from "../ui";
import type { ChamaAction } from "./types";

const REASON_MIN = 3;
const REASON_MAX = 500;

/** An eligible admin asks for a one-time code, then approves or rejects with it. */
export function DecisionForm({
  chamaId,
  requestId,
  codeAction,
  approveAction,
  rejectAction,
}: {
  chamaId: string;
  requestId: string;
  codeAction: ChamaAction;
  approveAction: ChamaAction;
  rejectAction: ChamaAction;
}) {
  const [codeState, codeFormAction, sending] = useActionState(codeAction, {});
  const [approveState, approveFormAction, approving] = useActionState(approveAction, {});
  const [rejectState, rejectFormAction, rejecting] = useActionState(rejectAction, {});
  const [code, setCode] = useState("");
  const [rejectingOpen, setRejectingOpen] = useState(false);
  const [reason, setReason] = useState("");
  const codeOk = /^\d{6}$/.test(code);
  const reasonOk = reason.trim().length >= REASON_MIN && reason.trim().length <= REASON_MAX;
  const hidden = (
    <>
      <input type="hidden" name="chama_id" value={chamaId} />
      <input type="hidden" name="request_id" value={requestId} />
      <input type="hidden" name="code" value={code} />
    </>
  );

  return (
    <div className="flex flex-col gap-2">
      <form action={codeFormAction}>
        <input type="hidden" name="chama_id" value={chamaId} />
        <input type="hidden" name="request_id" value={requestId} />
        <button
          type="submit"
          disabled={sending}
          className="rounded-md border border-stone-300 px-3 py-1 text-sm hover:bg-stone-100 disabled:opacity-60"
        >
          {sending ? "Sending…" : "Send me a code"}
        </button>
      </form>
      <FormError message={codeState.error} />
      <FormSuccess message={codeState.success} />
      <label className="flex flex-col gap-1 text-sm">
        <span>One-time code</span>
        <input
          value={code}
          onChange={(e) => setCode(e.target.value.replace(/\D/g, "").slice(0, 6))}
          inputMode="numeric"
          autoComplete="one-time-code"
          placeholder="6 digits"
          className={`${inputClass} w-32 font-mono`}
        />
      </label>
      <div className="flex flex-wrap gap-2">
        <form action={approveFormAction}>
          {hidden}
          <button
            type="submit"
            disabled={!codeOk || approving}
            className="rounded-md bg-emerald-800 px-3 py-1 text-sm font-medium text-white hover:bg-emerald-900 disabled:opacity-60"
          >
            {approving ? "Approving…" : "Approve"}
          </button>
        </form>
        {rejectingOpen ? null : (
          <button
            type="button"
            onClick={() => setRejectingOpen(true)}
            className="rounded-md px-3 py-1 text-sm text-red-800 hover:bg-red-50"
          >
            Reject…
          </button>
        )}
      </div>
      {rejectingOpen ? (
        <form action={rejectFormAction} className="flex flex-col gap-2">
          {hidden}
          <label className="flex flex-col gap-1 text-sm">
            <span>Reason for rejecting</span>
            <input
              name="reason"
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              maxLength={REASON_MAX}
              className={inputClass}
            />
          </label>
          <button
            type="submit"
            disabled={!codeOk || !reasonOk || rejecting}
            className="self-start rounded-md bg-red-800 px-3 py-1 text-sm font-medium text-white hover:bg-red-900 disabled:opacity-60"
          >
            {rejecting ? "Rejecting…" : "Reject"}
          </button>
        </form>
      ) : null}
      <FormError message={approveState.error ?? rejectState.error} />
      <FormSuccess message={approveState.success ?? rejectState.success} />
    </div>
  );
}
