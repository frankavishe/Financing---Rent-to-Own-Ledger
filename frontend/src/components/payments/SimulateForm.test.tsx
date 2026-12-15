import { fireEvent, render, screen } from "@testing-library/react";
import { act } from "react";
import { describe, expect, it } from "vitest";

import { SimulateForm } from "./SimulateForm";

describe("SimulateForm", () => {
  it("enables submit only with a reference and a whole-shilling amount", () => {
    render(<SimulateForm action={async () => ({})} />);
    const submit = screen.getByRole("button", { name: "Simulate payment" });
    expect(submit).toBeDisabled();

    fireEvent.change(screen.getByLabelText(/Control number/), { target: { value: "912345678903" } });
    fireEvent.change(screen.getByLabelText(/^Amount \(TZS\)/), { target: { value: "1500.5" } });
    expect(submit).toBeDisabled();
    expect(screen.getByText("Whole shillings only")).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText(/^Amount \(TZS\)/), { target: { value: "250,000" } });
    expect(screen.getByText("TZS 250,000")).toBeInTheDocument();
    expect(submit).toBeEnabled();
  });

  it("warns that a non-12-digit reference goes to suspense", () => {
    render(<SimulateForm action={async () => ({})} />);
    fireEvent.change(screen.getByLabelText(/Control number/), { target: { value: "12345" } });
    expect(screen.getByText(/will go to suspense/)).toBeInTheDocument();
  });

  it("shows the outcome returned by the action", async () => {
    let submitted: FormData | undefined;
    const action = async (_prev: object, fd: FormData) => {
      submitted = fd;
      return { success: "Matched to tenant · entry #12" };
    };
    render(<SimulateForm action={action} />);
    fireEvent.change(screen.getByLabelText(/Control number/), { target: { value: "912345678903" } });
    fireEvent.change(screen.getByLabelText(/^Amount \(TZS\)/), { target: { value: "250000" } });
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Simulate payment" }));
    });
    expect(await screen.findByRole("status")).toHaveTextContent("Matched to tenant");
    expect(submitted?.get("amount")).toBe("250000");
  });

  it("keeps every field after submitting, so a replay is one click", async () => {
    render(<SimulateForm action={async () => ({ success: "Matched to tenant · entry #12" })} />);
    fireEvent.change(screen.getByLabelText(/Control number/), { target: { value: "912345678903" } });
    fireEvent.change(screen.getByLabelText(/^Amount \(TZS\)/), { target: { value: "250000" } });
    fireEvent.change(screen.getByLabelText(/^Transaction ID/), { target: { value: "SIM-1" } });
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Simulate payment" }));
    });
    await screen.findByRole("status");
    expect(screen.getByLabelText(/Control number/)).toHaveValue("912345678903");
    expect(screen.getByLabelText(/^Amount \(TZS\)/)).toHaveValue("250000");
    expect(screen.getByLabelText(/^Transaction ID/)).toHaveValue("SIM-1");
  });
});
