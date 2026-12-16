import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import type { CapTable as CapTableData, CapTableRow } from "@/lib/rto-types";

import { CapTable } from "./CapTable";

const tzs = (amount: number) => ({ amount, currency: "TZS" as const });

function row(over: Partial<CapTableRow> = {}): CapTableRow {
  return {
    user_id: "u1",
    name: "Amina Juma",
    is_lead: true,
    left_reason: null,
    contributed: tzs(0),
    equity_share_pct: "0.00",
    property_pct: "0.00",
    ...over,
  };
}

function table(over: Partial<CapTableData> = {}): CapTableData {
  return {
    rows: [
      row({
        contributed: tzs(300_000),
        equity_share_pct: "75.00",
        property_pct: "0.50",
      }),
      row({
        user_id: "u2",
        name: "Juma Ali",
        is_lead: false,
        contributed: tzs(100_000),
        equity_share_pct: "25.00",
        property_pct: "0.16",
      }),
    ],
    unattributed: null,
    total_contributed: tzs(400_000),
    total_property_pct: "0.66",
    shares_sum_below_100: false,
    ...over,
  };
}

const rowOf = (name: string) =>
  screen.getByText(name).closest("tr") as HTMLElement;

describe("CapTable", () => {
  it("shows the spec example exactly as the API returns it", () => {
    render(<CapTable table={table()} />);
    expect(rowOf("Amina Juma")).toHaveTextContent(
      /TZS 300,000\s*75\.00%\s*0\.50%/,
    );
    expect(rowOf("Juma Ali")).toHaveTextContent(
      /TZS 100,000\s*25\.00%\s*0\.16%/,
    );
    expect(rowOf("Total")).toHaveTextContent(/TZS 400,000\s*0\.66%/);
    expect(within(rowOf("Amina Juma")).getByText("Lead")).toBeInTheDocument();
    expect(
      within(rowOf("Juma Ali")).queryByText("Lead"),
    ).not.toBeInTheDocument();
    expect(screen.queryByText(/rounded down/)).not.toBeInTheDocument();
  });

  it("notes the rounding when shares add up to under 100%", () => {
    render(<CapTable table={table({ shares_sum_below_100: true })} />);
    expect(
      screen.getByText(/rounded down to two decimals/),
    ).toBeInTheDocument();
  });

  it("handles an all-zero table", () => {
    render(
      <CapTable
        table={table({
          rows: [
            row(),
            row({ user_id: "u2", name: "Juma Ali", is_lead: false }),
          ],
          total_contributed: tzs(0),
          total_property_pct: "0.00",
        })}
      />,
    );
    expect(rowOf("Juma Ali")).toHaveTextContent(/TZS 0\s*0\.00%\s*0\.00%/);
    expect(
      screen.getByText("No equity has been contributed yet."),
    ).toBeInTheDocument();
  });

  it("shows unattributed escrow from a manual adjustment", () => {
    render(
      <CapTable
        table={table({
          unattributed: tzs(50_000),
          total_contributed: tzs(450_000),
        })}
      />,
    );
    expect(rowOf("Unattributed (manual adjustment)")).toHaveTextContent(
      "TZS 50,000",
    );
    expect(rowOf("Total")).toHaveTextContent("TZS 450,000");
  });

  it("tags removed co-buyers", () => {
    render(
      <CapTable
        table={table({
          rows: [
            row({
              contributed: tzs(400_000),
              equity_share_pct: "100.00",
              property_pct: "0.66",
            }),
            row({
              user_id: "u2",
              name: "Juma Ali",
              is_lead: false,
              left_reason: "removed",
            }),
          ],
        })}
      />,
    );
    expect(within(rowOf("Juma Ali")).getByText("Removed")).toBeInTheDocument();
    expect(rowOf("Juma Ali")).toHaveClass("text-stone-400");
  });
});
