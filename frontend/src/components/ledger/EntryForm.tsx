"use client";

import { startTransition, useActionState, useState } from "react";

import type { LedgerFormState } from "@/app/admin/ledger/actions";
import type { AccountOption, Side } from "@/lib/ledger-types";
import { formatTzs, parseTzsInput } from "@/lib/money";

import { Field, FormError, FormSuccess, inputClass, SubmitButton } from "../ui";

type Action = (prev: LedgerFormState, formData: FormData) => Promise<LedgerFormState>;
type LineDraft = { key: number; accountId: string; side: Side; amount: string };

const MAX_LINES = 50;
const freshLines = (): LineDraft[] => [
  { key: 0, accountId: "", side: "D", amount: "" },
  { key: 1, accountId: "", side: "C", amount: "" },
];

/** Sum of whole-shilling amounts per side; invalid amounts make the entry unpostable. */
export function summarize(lines: Pick<LineDraft, "accountId" | "side" | "amount">[]) {
  let debits = 0;
  let credits = 0;
  let valid = lines.length >= 2;
  for (const line of lines) {
    const amount = parseTzsInput(line.amount);
    if (amount === null || !line.accountId) {
      valid = false;
      continue;
    }
    if (line.side === "D") debits += amount;
    else credits += amount;
  }
  const balanced = valid && debits > 0 && debits === credits;
  return { debits, credits, balanced, complete: valid };
}

export function EntryForm({ action, accounts }: { action: Action; accounts: AccountOption[] }) {
  const [lines, setLines] = useState<LineDraft[]>(freshLines);
  const [nextKey, setNextKey] = useState(2);
  // Bumped after a successful post to remount the form, which clears the text inputs.
  const [formKey, setFormKey] = useState(0);
  const [state, formAction, pending] = useActionState<LedgerFormState, FormData>(
    async (prev, formData) => {
      const result = await action(prev, formData);
      if (result.success) {
        setLines(freshLines());
        setFormKey((k) => k + 1);
      }
      return result;
    },
    {},
  );

  // Submit via onSubmit rather than <form action>: React resets a form after an action
  // runs, which would wipe the controlled line inputs on the DOM while state still holds
  // them (the form would show empty accounts yet claim to be balanced). Reset is done
  // explicitly above, only on success.
  const onSubmit = (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const formData = new FormData(event.currentTarget);
    startTransition(() => formAction(formData));
  };

  const { debits, credits, balanced, complete } = summarize(lines);
  const active = accounts.filter((a) => a.is_active);

  const update = (key: number, patch: Partial<LineDraft>) =>
    setLines((ls) => ls.map((l) => (l.key === key ? { ...l, ...patch } : l)));
  const addLine = () => {
    setLines((ls) => [...ls, { key: nextKey, accountId: "", side: "C", amount: "" }]);
    setNextKey((k) => k + 1);
  };
  const removeLine = (key: number) => setLines((ls) => ls.filter((l) => l.key !== key));

  return (
    <form key={formKey} onSubmit={onSubmit} className="flex flex-col gap-3">
      <FormError message={state.error} />
      <FormSuccess message={state.success} />
      <div className="grid gap-3 sm:grid-cols-[2fr_1fr]">
        <Field
          label="Reason / description"
          name="description"
          minLength={3}
          maxLength={200}
          placeholder="Opening deposit for Amina"
          defaultValue={state.fields?.description}
          required
        />
        <Field
          label="Reference"
          name="reference"
          maxLength={64}
          placeholder="ADJ-0001"
          hint="Unique; resubmitting the same reference never double-posts."
          defaultValue={state.fields?.reference}
          required
        />
      </div>

      <fieldset className="flex flex-col gap-2">
        <legend className="mb-1 text-sm font-medium text-stone-800">Lines</legend>
        {lines.map((line, i) => (
          <div key={line.key} className="grid grid-cols-[1fr_6rem_9rem_auto] items-center gap-2">
            <select
              name="account_id"
              aria-label={`Line ${i + 1} account`}
              value={line.accountId}
              onChange={(e) => update(line.key, { accountId: e.target.value })}
              className={inputClass}
              required
            >
              <option value="">Choose account…</option>
              {active.map((a) => (
                <option key={a.id} value={a.id}>
                  {a.code} · {a.name}
                </option>
              ))}
            </select>
            <select
              name="side"
              aria-label={`Line ${i + 1} side`}
              value={line.side}
              onChange={(e) => update(line.key, { side: e.target.value as Side })}
              className={inputClass}
            >
              <option value="D">Debit</option>
              <option value="C">Credit</option>
            </select>
            <input
              name="amount"
              aria-label={`Line ${i + 1} amount (TZS)`}
              inputMode="numeric"
              placeholder="150,000"
              value={line.amount}
              onChange={(e) => update(line.key, { amount: e.target.value })}
              className={`${inputClass} text-right font-mono`}
              required
            />
            <button
              type="button"
              onClick={() => removeLine(line.key)}
              disabled={lines.length <= 2}
              aria-label={`Remove line ${i + 1}`}
              className="rounded-md px-2 py-1 text-stone-500 hover:bg-stone-100 disabled:invisible"
            >
              ✕
            </button>
          </div>
        ))}
        <button
          type="button"
          onClick={addLine}
          disabled={lines.length >= MAX_LINES}
          className="self-start rounded-md border border-stone-300 px-3 py-1 text-sm hover:bg-stone-100"
        >
          Add line
        </button>
      </fieldset>

      <dl className="grid grid-cols-3 gap-2 rounded-md bg-stone-50 p-3 text-sm" aria-live="polite">
        <div>
          <dt className="text-stone-500">Debits</dt>
          <dd className="font-mono" data-testid="total-debits">
            {formatTzs(debits)}
          </dd>
        </div>
        <div>
          <dt className="text-stone-500">Credits</dt>
          <dd className="font-mono" data-testid="total-credits">
            {formatTzs(credits)}
          </dd>
        </div>
        <div>
          <dt className="text-stone-500">Status</dt>
          <dd className={balanced ? "text-emerald-800" : "text-amber-800"}>
            {balanced
              ? "Balanced"
              : debits !== credits
                ? `Off by ${formatTzs(Math.abs(debits - credits))}`
                : complete
                  ? "Enter amounts"
                  : "Incomplete"}
          </dd>
        </div>
      </dl>

      <BalancedSubmit pending={pending} balanced={balanced} />
    </form>
  );
}

function BalancedSubmit({ pending, balanced }: { pending: boolean; balanced: boolean }) {
  if (balanced) return <SubmitButton pending={pending}>Post entry</SubmitButton>;
  return (
    <button
      type="submit"
      disabled
      className="rounded-md bg-emerald-800 px-4 py-2 font-medium text-white opacity-60"
    >
      Post entry
    </button>
  );
}
