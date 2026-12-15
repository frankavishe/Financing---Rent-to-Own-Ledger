import { type ControlNumber, groupControlNumber } from "@/lib/payments-types";

/** The tenant's control number with mobile-money payment steps, or a "not issued" notice. */
export function ControlNumberCard({ control }: { control: ControlNumber | null }) {
  if (!control) {
    return (
      <div className="rounded-md border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900">
        <p className="font-medium">No control number issued yet.</p>
        <p className="mt-1">
          Contact the platform team to get your control number before making a payment.
        </p>
      </div>
    );
  }
  return (
    <div className="grid gap-6 md:grid-cols-2">
      <div>
        <p className="text-xs font-medium uppercase tracking-wide text-stone-500">
          Your control number
        </p>
        <p
          data-testid="control-number"
          className="mt-1 font-mono text-3xl font-semibold tracking-wider text-stone-900"
        >
          {groupControlNumber(control.number)}
        </p>
        <p className="mt-2 text-xs text-stone-500">
          Use this same number every time you pay. Payments are credited to your receipts account{" "}
          <span className="font-mono">{control.receipts_account_code}</span>.
        </p>
      </div>
      <ol className="list-decimal space-y-1 pl-5 text-sm text-stone-800">
        <li>Open your mobile-money menu (M-Pesa, Tigo Pesa, Airtel Money or HaloPesa).</li>
        <li>Choose “Pay by control number” / “Lipa kwa namba ya malipo”.</li>
        <li>
          Enter the control number{" "}
          <span className="font-mono font-medium">{control.number}</span> exactly.
        </li>
        <li>Enter the amount in shillings and confirm with your PIN.</li>
        <li>Your receipt appears below once the provider confirms the payment.</li>
      </ol>
    </div>
  );
}
