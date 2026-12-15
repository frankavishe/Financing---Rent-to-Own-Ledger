import { fireEvent, render, screen } from "@testing-library/react";
import { act } from "react";
import { describe, expect, it } from "vitest";

import type { AccountOption } from "@/lib/ledger-types";

import { EntryForm, summarize } from "./EntryForm";

const accounts: AccountOption[] = [
  { id: "a1", code: "1100", name: "Mobile money clearing", type: "asset", is_active: true },
  { id: "a2", code: "2100-T1", name: "Tenant escrow", type: "liability", is_active: true },
  { id: "a3", code: "9999", name: "Closed", type: "asset", is_active: false },
];
const noop = async () => ({});

describe("summarize", () => {
  it("is balanced only when every line is valid and debits equal credits", () => {
    const base = [
      { accountId: "a1", side: "D" as const, amount: "150,000" },
      { accountId: "a2", side: "C" as const, amount: "150000" },
    ];
    expect(summarize(base)).toEqual({
      debits: 150000,
      credits: 150000,
      balanced: true,
      complete: true,
    });
    expect(summarize([base[0], { ...base[1], amount: "140000" }]).balanced).toBe(false);
    expect(summarize([base[0], { ...base[1], amount: "1500.5" }]).balanced).toBe(false);
    expect(summarize([base[0], { ...base[1], accountId: "" }]).balanced).toBe(false);
    expect(summarize([base[0]]).balanced).toBe(false);
  });
});

describe("EntryForm", () => {
  it("keeps Post disabled until the lines balance", () => {
    render(<EntryForm action={noop} accounts={accounts} />);
    const submit = screen.getByRole("button", { name: "Post entry" });
    expect(submit).toBeDisabled();

    fireEvent.change(screen.getByLabelText("Line 1 account"), { target: { value: "a1" } });
    fireEvent.change(screen.getByLabelText("Line 2 account"), { target: { value: "a2" } });
    fireEvent.change(screen.getByLabelText("Line 1 amount (TZS)"), { target: { value: "150,000" } });
    fireEvent.change(screen.getByLabelText("Line 2 amount (TZS)"), { target: { value: "140,000" } });
    expect(screen.getByRole("button", { name: "Post entry" })).toBeDisabled();
    expect(screen.getByText("Off by TZS 10,000")).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Line 2 amount (TZS)"), { target: { value: "150000" } });
    expect(screen.getByTestId("total-debits")).toHaveTextContent("TZS 150,000");
    expect(screen.getByTestId("total-credits")).toHaveTextContent("TZS 150,000");
    expect(screen.getByText("Balanced")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Post entry" })).toBeEnabled();
  });

  it("offers only active accounts and can add lines", () => {
    render(<EntryForm action={noop} accounts={accounts} />);
    const options = Array.from(
      (screen.getByLabelText("Line 1 account") as HTMLSelectElement).options,
    ).map((o) => o.value);
    expect(options).toEqual(["", "a1", "a2"]);

    fireEvent.click(screen.getByRole("button", { name: "Add line" }));
    expect(screen.getByLabelText("Line 3 amount (TZS)")).toBeInTheDocument();
  });
});

describe("EntryForm submission", () => {
  function fillBalanced() {
    fireEvent.change(screen.getByLabelText(/Reason/), { target: { value: "Opening deposit" } });
    fireEvent.change(screen.getByLabelText(/Reference/), { target: { value: "ADJ-9" } });
    fireEvent.change(screen.getByLabelText("Line 1 account"), { target: { value: "a1" } });
    fireEvent.change(screen.getByLabelText("Line 2 account"), { target: { value: "a2" } });
    fireEvent.change(screen.getByLabelText("Line 1 amount (TZS)"), { target: { value: "5000" } });
    fireEvent.change(screen.getByLabelText("Line 2 amount (TZS)"), { target: { value: "5000" } });
  }

  it("keeps the lines intact after a rejected post", async () => {
    let submitted: FormData | undefined;
    const failing = async (_prev: object, fd: FormData) => {
      submitted = fd;
      return { error: "Reference already used for a different entry" };
    };
    render(<EntryForm action={failing} accounts={accounts} />);
    fillBalanced();
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Post entry" }));
    });

    expect(await screen.findByRole("alert")).toHaveTextContent("Reference already used");
    expect(submitted?.getAll("side")).toEqual(["D", "C"]);
    expect(screen.getByLabelText("Line 1 account")).toHaveValue("a1");
    expect(screen.getByLabelText("Line 2 account")).toHaveValue("a2");
    expect(screen.getByLabelText("Line 2 side")).toHaveValue("C");
    expect(screen.getByLabelText("Line 2 amount (TZS)")).toHaveValue("5000");
  });

  it("clears the form after a successful post", async () => {
    const ok = async () => ({ success: "Posted entry #9 (ADJ-9)" });
    render(<EntryForm action={ok} accounts={accounts} />);
    fillBalanced();
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Post entry" }));
    });

    expect(await screen.findByRole("status")).toHaveTextContent("Posted entry #9");
    expect(screen.getByLabelText("Line 1 account")).toHaveValue("");
    expect(screen.getByLabelText("Line 2 side")).toHaveValue("C");
    expect(screen.getByLabelText("Line 2 amount (TZS)")).toHaveValue("");
    expect(screen.getByText("Incomplete")).toBeInTheDocument();
  });
});
