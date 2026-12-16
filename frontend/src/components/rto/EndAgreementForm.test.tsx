import { fireEvent, render, screen } from "@testing-library/react";
import { act } from "react";
import { describe, expect, it } from "vitest";

import type { AgreementSummary } from "@/lib/rto-types";

import { EndAgreementForm } from "./EndAgreementForm";

const tzs = (amount: number) => ({ amount, currency: "TZS" as const });

function agreement(over: Partial<AgreementSummary> = {}): AgreementSummary {
  return {
    id: "a1",
    property_label: "Kigamboni plot 12, house B",
    tenant: { user_id: "t1", name: "Juma" },
    landlord: { user_id: "l1", name: "Baraka Mushi" },
    purchase_price: tzs(20_000_000),
    monthly_rent: tzs(200_000),
    start_date: "2027-01-05",
    is_active: true,
    created_at: "2027-01-05T06:00:00Z",
    escrow_account_code: "2200-1a2b3c4d5e6f",
    rent_payable_account_code: "2300-9f8e7d6c5b4a",
    equity: tzs(2_000_000),
    remaining: tzs(18_000_000),
    ownership_pct: "10.00",
    rent_applied: tzs(0),
    months_due: 3,
    rent_owed_now: tzs(600_000),
    unapplied_credit: tzs(0),
    grace_days: 7,
    late_fee_pct: "5.00",
    default_after_months: 3,
    status: "in_default",
    late_months: 3,
    days_late: 68,
    fees_owed: tzs(30_000),
    next_due_date: "2027-01-05",
    next_grace_deadline: "2027-01-12",
    paid_to_landlord: tzs(0),
    overdue_amount: tzs(630_000),
    ending: null,
    co_buyer_count: 1,
    ...over,
  };
}

const noop = async () => ({});

describe("EndAgreementForm", () => {
  it("renders nothing unless the agreement is in default", () => {
    const { container } = render(
      <EndAgreementForm
        action={noop}
        agreement={agreement({ status: "late" })}
      />,
    );
    expect(container).toBeEmptyDOMElement();
  });

  it("previews the settlement: arrears and fees to the landlord, the rest back", () => {
    render(<EndAgreementForm action={noop} agreement={agreement()} />);
    expect(
      screen.getByText("To landlord (arrears + fees)").nextElementSibling,
    ).toHaveTextContent("TZS 630,000");
    expect(
      screen.getByText("Back to tenant as credit").nextElementSibling,
    ).toHaveTextContent("TZS 1,370,000");
    expect(
      screen.queryByText("Shortfall (not collected)"),
    ).not.toBeInTheDocument();
  });

  it("shows a shortfall when escrow does not cover what is owed", () => {
    render(
      <EndAgreementForm
        action={noop}
        agreement={agreement({ equity: tzs(400_000) })}
      />,
    );
    expect(
      screen.getByText("Shortfall (not collected)").nextElementSibling,
    ).toHaveTextContent("TZS 230,000");
  });

  it("needs an outcome, a reason and confirmation before it submits", async () => {
    let submitted: FormData | undefined;
    const action = async (_prev: object, fd: FormData) => {
      submitted = fd;
      return { success: "Agreement forfeited" };
    };
    render(<EndAgreementForm action={action} agreement={agreement()} />);
    const submit = screen.getByRole("button", { name: "End agreement" });
    expect(submit).toBeDisabled();

    fireEvent.click(screen.getByLabelText(/^Forfeit/));
    fireEvent.change(screen.getByLabelText(/^Reason/), {
      target: { value: "ab" },
    });
    fireEvent.click(screen.getByLabelText(/I understand/));
    expect(submit).toBeDisabled(); // reason too short

    fireEvent.change(screen.getByLabelText(/^Reason/), {
      target: { value: "Tenant moved out" },
    });
    expect(submit).toBeEnabled();
    await act(async () => {
      fireEvent.click(submit);
    });
    expect(await screen.findByRole("status")).toHaveTextContent(
      "Agreement forfeited",
    );
    expect(submitted?.get("outcome")).toBe("forfeited");
    expect(submitted?.get("reason")).toBe("Tenant moved out");
    expect(submitted?.get("agreement_id")).toBe("a1");
  });
});
