import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { groupControlNumber, looksLikeControlNumber } from "@/lib/payments-types";

import { ControlNumberCard } from "./ControlNumberCard";

const control = {
  id: "c1",
  number: "912345678903",
  tenant_user_id: "u1",
  tenant_name: "Amina Juma",
  receipts_account_id: "a1",
  receipts_account_code: "2100-1a2b3c4d5e6f",
  is_active: true,
  created_at: "2026-12-15T09:30:00Z",
};

describe("control number helpers", () => {
  it("groups digits in fours", () => {
    expect(groupControlNumber("912345678903")).toBe("9123 4567 8903");
  });
  it("recognises 12-digit numbers with separators", () => {
    expect(looksLikeControlNumber("9123 4567-8903")).toBe(true);
    expect(looksLikeControlNumber("91234")).toBe(false);
    expect(looksLikeControlNumber("91234567890x")).toBe(false);
  });
});

describe("ControlNumberCard", () => {
  it("shows the number and how to pay", () => {
    render(<ControlNumberCard control={control} />);
    expect(screen.getByTestId("control-number")).toHaveTextContent("9123 4567 8903");
    expect(screen.getByText(/Pay by control number/)).toBeInTheDocument();
    expect(screen.getByText("2100-1a2b3c4d5e6f")).toBeInTheDocument();
  });

  it("explains when no number has been issued", () => {
    render(<ControlNumberCard control={null} />);
    expect(screen.getByText("No control number issued yet.")).toBeInTheDocument();
    expect(screen.queryByTestId("control-number")).not.toBeInTheDocument();
  });
});
