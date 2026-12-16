import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import type { AgreementSummary } from "@/lib/rto-types";

import { OwnershipCard } from "./OwnershipCard";

const tzs = (amount: number) => ({ amount, currency: "TZS" as const });

function agreement(over: Partial<AgreementSummary> = {}): AgreementSummary {
  return {
    id: "a1",
    property_label: "Kigamboni plot 12, house B",
    tenant: { user_id: "t1", name: "Amina Juma" },
    landlord: { user_id: "l1", name: "Baraka Mushi" },
    purchase_price: tzs(60_000_000),
    monthly_rent: tzs(200_000),
    start_date: "2027-01-05",
    is_active: true,
    created_at: "2027-01-05T06:00:00Z",
    escrow_account_code: "2200-1a2b3c4d5e6f",
    rent_payable_account_code: "2300-9f8e7d6c5b4a",
    equity: tzs(300_000),
    remaining: tzs(59_700_000),
    ownership_pct: "0.50",
    rent_applied: tzs(200_000),
    months_due: 1,
    rent_owed_now: tzs(0),
    unapplied_credit: tzs(0),
    grace_days: 7,
    late_fee_pct: "5.00",
    default_after_months: 3,
    status: "current",
    late_months: 0,
    days_late: 0,
    fees_owed: tzs(0),
    next_due_date: "2027-02-05",
    next_grace_deadline: "2027-02-12",
    paid_to_landlord: tzs(200_000),
    overdue_amount: tzs(0),
    ending: null,
    co_buyer_count: 1,
    ...over,
  };
}

describe("OwnershipCard", () => {
  it("shows ownership and figures exactly as the API returns them", () => {
    render(<OwnershipCard agreement={agreement()} />);
    expect(screen.getByTestId("ownership-pct")).toHaveTextContent("0.50%");
    const bar = screen.getByRole("progressbar", { name: "Ownership" });
    expect(bar).toHaveAttribute("aria-valuenow", "0.5");
    expect(bar.firstElementChild).toHaveStyle({ width: "0.5%" });
    expect(screen.getByText("TZS 300,000")).toBeInTheDocument();
    expect(screen.getByText("TZS 59,700,000")).toBeInTheDocument();
    expect(screen.getByText("05 Jan 2027")).toBeInTheDocument();
  });

  it("renders a fully owned home at 100%", () => {
    render(
      <OwnershipCard
        agreement={agreement({
          ownership_pct: "100.00",
          equity: tzs(60_000_000),
          remaining: tzs(0),
        })}
      />,
    );
    expect(screen.getByTestId("ownership-pct")).toHaveTextContent("100.00%");
    expect(
      screen.getByRole("progressbar", { name: "Ownership" }).firstElementChild,
    ).toHaveStyle({ width: "100%" });
    expect(
      screen.getByText("Remaining to own").nextElementSibling,
    ).toHaveTextContent("TZS 0");
  });

  it("highlights rent that is still owed", () => {
    render(
      <OwnershipCard agreement={agreement({ rent_owed_now: tzs(50_000) })} />,
    );
    expect(screen.getByText("TZS 50,000")).toHaveClass("text-amber-800");
  });

  it("shows a current agreement's next deadline", () => {
    render(<OwnershipCard agreement={agreement()} />);
    expect(screen.getByLabelText("Status: Current")).toBeInTheDocument();
    const lateness = screen.getByTestId("lateness");
    expect(lateness).toHaveTextContent(
      "All rent is paid within its grace period.",
    );
    expect(lateness).toHaveTextContent(
      "Next rent due 05 Feb 2027; pay by 12 Feb 2027",
    );
    expect(lateness).toHaveTextContent("5.00% late fee");
  });

  it("shows lateness, arrears and fees for a late tenant", () => {
    render(
      <OwnershipCard
        agreement={agreement({
          status: "late",
          late_months: 1,
          days_late: 4,
          rent_owed_now: tzs(200_000),
          fees_owed: tzs(7_500),
          overdue_amount: tzs(207_500),
          next_due_date: "2027-02-05",
          next_grace_deadline: "2027-02-12",
        })}
      />,
    );
    expect(screen.getByLabelText("Status: Late")).toBeInTheDocument();
    const lateness = screen.getByTestId("lateness");
    expect(lateness).toHaveTextContent(
      "Late: 1 month unpaid past the grace period, 4 days late.",
    );
    expect(lateness).toHaveTextContent("Overdue now: TZS 207,500");
    expect(lateness).toHaveTextContent(
      "Next rent due 05 Feb 2027; pay by 12 Feb 2027",
    );
    expect(lateness).not.toHaveTextContent("12 Jan 2027");
    expect(
      screen.getByText("Late fees owed").nextElementSibling,
    ).toHaveTextContent("TZS 7,500");
    expect(screen.getByText("Late fees owed").nextElementSibling).toHaveClass(
      "text-amber-800",
    );
  });

  it("shows the outcome and the credit returned for a forfeited agreement", () => {
    render(
      <OwnershipCard
        agreement={agreement({
          status: "forfeited",
          is_active: false,
          equity: tzs(0),
          rent_applied: tzs(0),
          paid_to_landlord: tzs(630_000),
          ending: {
            outcome: "forfeited",
            reason: "Tenant moved out",
            ended_at: "2027-05-20T09:00:00Z",
            ended_by: { user_id: "u1", name: "Ops Admin" },
            escrow_balance: tzs(2_000_000),
            rent_owed: tzs(600_000),
            fees_owed: tzs(30_000),
            to_landlord: tzs(630_000),
            to_tenant: tzs(1_370_000),
            shortfall: tzs(0),
            entry_no: 42,
            returns: [],
          },
        })}
      />,
    );
    expect(screen.getByLabelText("Status: Forfeited")).toBeInTheDocument();
    expect(screen.queryByTestId("lateness")).not.toBeInTheDocument();
    expect(
      screen.getByText(/This agreement was forfeited/),
    ).toBeInTheDocument();
    expect(screen.getByText("Reason: Tenant moved out")).toBeInTheDocument();
    expect(
      screen.getByText("Returned to tenant as credit").nextElementSibling,
    ).toHaveTextContent("TZS 1,370,000");
    expect(
      screen.queryByText("Shortfall (not collected)"),
    ).not.toBeInTheDocument();
    // The settlement counts as money paid to the landlord, not as zero.
    expect(
      screen.getByText("Paid to landlord (rent + fees)").nextElementSibling,
    ).toHaveTextContent("TZS 630,000");
  });

  it("shows a co-buyer their own share of the return", () => {
    const ending = {
      outcome: "forfeited" as const,
      reason: "Co-buyers moved out",
      ended_at: "2027-05-20T09:00:00Z",
      ended_by: null,
      escrow_balance: tzs(2_000_000),
      rent_owed: tzs(600_000),
      fees_owed: tzs(30_000),
      to_landlord: tzs(630_000),
      to_tenant: tzs(1_370_000),
      shortfall: tzs(0),
      entry_no: 42,
      returns: [{ user_id: "u2", name: "Juma Ali", amount: tzs(342_500) }],
    };
    render(
      <OwnershipCard
        ownReturn
        agreement={agreement({
          status: "forfeited",
          is_active: false,
          co_buyer_count: 2,
          ending,
        })}
      />,
    );
    expect(
      screen.getByText("Returned to co-buyers as credit").nextElementSibling,
    ).toHaveTextContent("TZS 1,370,000");
    expect(
      screen.getByText("Your share, returned as credit").nextElementSibling,
    ).toHaveTextContent("TZS 342,500");
  });
});
