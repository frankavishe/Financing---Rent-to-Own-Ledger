import { fireEvent, render, screen } from "@testing-library/react";
import { act } from "react";
import { describe, expect, it } from "vitest";

import { AgreementForm } from "./AgreementForm";

function fill(values: Partial<Record<string, string>> = {}) {
  const v = {
    tenant: "0712345123",
    landlord: "0754222333",
    property: "Kigamboni plot 12",
    price: "60,000,000",
    rent: "200,000",
    start: "2027-01-05",
    ...values,
  };
  fireEvent.change(screen.getByLabelText("Tenant phone"), { target: { value: v.tenant } });
  fireEvent.change(screen.getByLabelText("Landlord phone"), { target: { value: v.landlord } });
  fireEvent.change(screen.getByLabelText("Property"), { target: { value: v.property } });
  fireEvent.change(screen.getByLabelText(/^Purchase price/), { target: { value: v.price } });
  fireEvent.change(screen.getByLabelText(/^Monthly rent/), { target: { value: v.rent } });
  fireEvent.change(screen.getByLabelText(/^Start date/), { target: { value: v.start } });
}

describe("AgreementForm", () => {
  it("enables submit only when every term is valid", () => {
    render(<AgreementForm action={async () => ({})} />);
    const submit = screen.getByRole("button", { name: "Create agreement" });
    expect(submit).toBeDisabled();

    fill({ price: "60000000.5" });
    expect(submit).toBeDisabled();
    expect(screen.getAllByText("Whole shillings only").length).toBeGreaterThan(0);

    fill();
    expect(screen.getByText("TZS 60,000,000")).toBeInTheDocument();
    expect(screen.getByText("TZS 200,000")).toBeInTheDocument();
    expect(submit).toBeEnabled();
  });

  it("refuses rent that is not below the price", () => {
    render(<AgreementForm action={async () => ({})} />);
    fill({ price: "200,000", rent: "200,000" });
    expect(screen.getByText("Rent must be less than the purchase price")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Create agreement" })).toBeDisabled();
  });

  it("submits the raw fields and shows the result", async () => {
    let submitted: FormData | undefined;
    const action = async (_prev: object, fd: FormData) => {
      submitted = fd;
      return { success: "Agreement created for Amina Juma" };
    };
    render(<AgreementForm action={action} />);
    fill();
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Create agreement" }));
    });
    expect(await screen.findByRole("status")).toHaveTextContent("Agreement created for Amina Juma");
    expect(submitted?.get("purchase_price")).toBe("60,000,000");
    expect(submitted?.get("start_date")).toBe("2027-01-05");
  });
});

describe("AgreementForm late terms", () => {
  it("defaults to 7 days, 5.00% and 3 months, and validates them", () => {
    render(<AgreementForm action={async () => ({})} />);
    expect(screen.getByLabelText(/^Grace period/)).toHaveValue("7");
    expect(screen.getByLabelText(/^Late fee/)).toHaveValue("5.00");
    expect(screen.getByLabelText(/^Default after/)).toHaveValue("3");
    fill();
    const submit = screen.getByRole("button", { name: "Create agreement" });
    expect(submit).toBeEnabled();

    fireEvent.change(screen.getByLabelText(/^Late fee/), { target: { value: "30" } });
    expect(screen.getByText("0.00–25.00, at most 2 decimals")).toBeInTheDocument();
    expect(submit).toBeDisabled();
    fireEvent.change(screen.getByLabelText(/^Late fee/), { target: { value: "2.5" } });
    fireEvent.change(screen.getByLabelText(/^Grace period/), { target: { value: "29" } });
    expect(screen.getByText("0–28 days")).toBeInTheDocument();
    expect(submit).toBeDisabled();
    fireEvent.change(screen.getByLabelText(/^Grace period/), { target: { value: "0" } });
    fireEvent.change(screen.getByLabelText(/^Default after/), { target: { value: "13" } });
    expect(submit).toBeDisabled();
    fireEvent.change(screen.getByLabelText(/^Default after/), { target: { value: "1" } });
    expect(submit).toBeEnabled();
  });
});
