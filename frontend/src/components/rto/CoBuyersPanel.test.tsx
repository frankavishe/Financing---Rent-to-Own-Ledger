import { fireEvent, render, screen } from "@testing-library/react";
import { act } from "react";
import { describe, expect, it } from "vitest";

import type { CapTable, CoBuyer } from "@/lib/rto-types";

import { CoBuyersPanel } from "./CoBuyersPanel";

const tzs = (amount: number) => ({ amount, currency: "TZS" as const });
const noop = async () => ({});

function coBuyer(over: Partial<CoBuyer> = {}): CoBuyer {
  return {
    user_id: "u1",
    name: "Amina Juma",
    is_lead: true,
    joined_at: "2026-12-16T09:00:00Z",
    left_at: null,
    left_reason: null,
    unapplied_credit: tzs(0),
    ...over,
  };
}

const members = [
  coBuyer(),
  coBuyer({ user_id: "u2", name: "Juma Ali", is_lead: false }),
  coBuyer({ user_id: "u3", name: "Neema Said", is_lead: false }),
  coBuyer({
    user_id: "u4",
    name: "Baraka Old",
    is_lead: false,
    left_at: "2026-12-16T10:00:00Z",
    left_reason: "removed",
  }),
];

const capTable: CapTable = {
  rows: [
    {
      user_id: "u1",
      name: "Amina Juma",
      is_lead: true,
      left_reason: null,
      contributed: tzs(300_000),
      equity_share_pct: "75.00",
      property_pct: "0.50",
    },
    {
      user_id: "u2",
      name: "Juma Ali",
      is_lead: false,
      left_reason: null,
      contributed: tzs(100_000),
      equity_share_pct: "25.00",
      property_pct: "0.16",
    },
    {
      user_id: "u3",
      name: "Neema Said",
      is_lead: false,
      left_reason: null,
      contributed: tzs(0),
      equity_share_pct: "0.00",
      property_pct: "0.00",
    },
    {
      user_id: "u4",
      name: "Baraka Old",
      is_lead: false,
      left_reason: "removed",
      contributed: tzs(0),
      equity_share_pct: "0.00",
      property_pct: "0.00",
    },
  ],
  unattributed: null,
  total_contributed: tzs(400_000),
  total_property_pct: "0.66",
  shares_sum_below_100: false,
};

function panel(over: Partial<Parameters<typeof CoBuyersPanel>[0]> = {}) {
  return (
    <CoBuyersPanel
      agreementId="a1"
      active
      coBuyers={members}
      capTable={capTable}
      addAction={noop}
      removeAction={noop}
      {...over}
    />
  );
}

describe("CoBuyersPanel", () => {
  it("lists co-buyers with the lead tagged and offers removal only where allowed", () => {
    render(panel());
    expect(screen.getByText("Lead").closest("tr")).toHaveTextContent(
      "Amina Juma",
    );
    // Only Neema: not the lead, still live, and nothing contributed.
    expect(
      screen
        .getAllByRole("button", { name: /^Remove / })
        .map((b) => b.textContent),
    ).toEqual(["Remove Neema Said"]);
    expect(screen.getByText("Baraka Old").closest("tr")).toHaveTextContent(
      "Removed",
    );
  });

  it("adds a co-buyer by phone and shows the result", async () => {
    let submitted: FormData | undefined;
    const addAction = async (_prev: object, fd: FormData) => {
      submitted = fd;
      return { success: "Added Juma Ali; 2 co-buyers now" };
    };
    render(panel({ addAction }));
    fireEvent.change(screen.getByLabelText(/Add a co-buyer by phone/), {
      target: { value: "0713000444" },
    });
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Add co-buyer" }));
    });
    expect(await screen.findByRole("status")).toHaveTextContent(
      "Added Juma Ali; 2 co-buyers now",
    );
    expect(submitted?.get("phone")).toBe("0713000444");
    expect(submitted?.get("agreement_id")).toBe("a1");
  });

  it("shows the API's message when adding is refused", async () => {
    const addAction = async () => ({
      error: "Already a co-buyer on an active agreement",
    });
    render(panel({ addAction }));
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Add co-buyer" }));
    });
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Already a co-buyer on an active agreement",
    );
  });

  it("needs a 3-500 character reason before removing", async () => {
    let submitted: FormData | undefined;
    const removeAction = async (_prev: object, fd: FormData) => {
      submitted = fd;
      return { error: "Co-buyer has contributed equity" };
    };
    render(panel({ removeAction }));
    fireEvent.click(screen.getByRole("button", { name: "Remove Neema Said" }));
    const confirm = screen.getByRole("button", { name: "Confirm removal" });
    fireEvent.change(screen.getByLabelText(/Reason for removing/), {
      target: { value: "ab" },
    });
    expect(confirm).toBeDisabled();
    fireEvent.change(screen.getByLabelText(/Reason for removing/), {
      target: { value: "Added by mistake" },
    });
    expect(confirm).toBeEnabled();
    await act(async () => {
      fireEvent.click(confirm);
    });
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Co-buyer has contributed equity",
    );
    expect(submitted?.get("user_id")).toBe("u3");
    expect(submitted?.get("reason")).toBe("Added by mistake");
  });

  it("is read-only for an ended agreement", () => {
    render(panel({ active: false }));
    expect(
      screen.queryByRole("button", { name: "Add co-buyer" }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: /^Remove / }),
    ).not.toBeInTheDocument();
  });
});
