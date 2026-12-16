import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import type { Split } from "@/lib/rto-types";

import { SplitHistory } from "./SplitHistory";

const tzs = (amount: number) => ({ amount, currency: "TZS" as const });

function split(over: Partial<Split> = {}): Split {
  return {
    id: "s1",
    kind: "payment",
    created_at: "2026-12-16T09:00:00Z",
    effective_at: "2026-08-10T09:00:00Z",
    entry_no: 7,
    payment_event_id: "e1",
    provider_txn_id: "MM-1",
    source_amount: tzs(500_000),
    fee: tzs(0),
    rent: tzs(200_000),
    equity: tzs(300_000),
    unapplied: tzs(0),
    reversed: false,
    ...over,
  };
}

describe("SplitHistory", () => {
  it("dates a back-dated payment by when it was received, noting when it was posted", () => {
    render(<SplitHistory splits={[split()]} />);
    const row = screen.getByText("MM-1").closest("tr");
    expect(row).toHaveTextContent(/10 Aug 2026/);
    expect(row).toHaveTextContent(/posted 16 Dec 2026/);
  });

  it("shows no posted note when the split was posted as the payment arrived", () => {
    render(
      <SplitHistory
        splits={[split({ effective_at: "2026-12-16T09:00:00Z" })]}
      />,
    );
    const row = screen.getByText("MM-1").closest("tr");
    expect(row).toHaveTextContent(/16 Dec 2026/);
    expect(row).not.toHaveTextContent(/posted/);
  });

  it("adds a Payer column when splits carry their payer", () => {
    render(
      <SplitHistory
        splits={[
          split({ payer: { user_id: "u2", name: "Juma Ali" } }),
          split({
            id: "s2",
            provider_txn_id: "MM-2",
            payer: { user_id: "u1", name: "Amina Juma" },
          }),
        ]}
      />,
    );
    expect(
      screen.getByRole("columnheader", { name: "Payer" }),
    ).toBeInTheDocument();
    expect(screen.getByText("MM-1").closest("tr")).toHaveTextContent(
      "Juma Ali",
    );
    expect(screen.getByText("MM-2").closest("tr")).toHaveTextContent(
      "Amina Juma",
    );
  });

  it("has no Payer column without payers", () => {
    render(<SplitHistory splits={[split()]} />);
    expect(
      screen.queryByRole("columnheader", { name: "Payer" }),
    ).not.toBeInTheDocument();
  });
});
