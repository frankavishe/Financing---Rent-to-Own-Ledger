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
    expect(screen.getByText("Remaining to own").nextElementSibling).toHaveTextContent("TZS 0");
  });

  it("highlights rent that is still owed", () => {
    render(<OwnershipCard agreement={agreement({ rent_owed_now: tzs(50_000) })} />);
    expect(screen.getByText("TZS 50,000")).toHaveClass("text-amber-800");
  });
});
