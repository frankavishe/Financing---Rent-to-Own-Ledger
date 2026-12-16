import { fireEvent, render, screen } from "@testing-library/react";
import { act } from "react";
import { describe, expect, it } from "vitest";

import { DecisionForm } from "./DecisionForm";

const noop = async () => ({});

function form(over: Partial<Parameters<typeof DecisionForm>[0]> = {}) {
  return (
    <DecisionForm
      chamaId="c1"
      requestId="r1"
      codeAction={noop}
      approveAction={noop}
      rejectAction={noop}
      {...over}
    />
  );
}

describe("DecisionForm", () => {
  it("sends a code to the admin", async () => {
    let submitted: FormData | undefined;
    const codeAction = async (_prev: object, fd: FormData) => {
      submitted = fd;
      return { success: "Code sent by SMS to •••• 111" };
    };
    render(form({ codeAction }));
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Send me a code" }));
    });
    expect(await screen.findByRole("status")).toHaveTextContent("Code sent by SMS to •••• 111");
    expect(submitted?.get("request_id")).toBe("r1");
  });

  it("approves only with a 6-digit code", async () => {
    let submitted: FormData | undefined;
    const approveAction = async (_prev: object, fd: FormData) => {
      submitted = fd;
      return { success: "Quorum reached: TZS 8,000,000 paid out" };
    };
    render(form({ approveAction }));
    const approve = screen.getByRole("button", { name: "Approve" });
    expect(approve).toBeDisabled();
    fireEvent.change(screen.getByLabelText("One-time code"), { target: { value: "48a39" } });
    expect(approve).toBeDisabled(); // non-digits are dropped: "4839"
    fireEvent.change(screen.getByLabelText("One-time code"), { target: { value: "483920" } });
    expect(approve).toBeEnabled();
    await act(async () => {
      fireEvent.click(approve);
    });
    expect(await screen.findByRole("status")).toHaveTextContent("Quorum reached");
    expect(submitted?.get("code")).toBe("483920");
    expect(submitted?.get("chama_id")).toBe("c1");
  });

  it("rejects with a code and a 3-500 character reason", async () => {
    let submitted: FormData | undefined;
    const rejectAction = async (_prev: object, fd: FormData) => {
      submitted = fd;
      return { error: "Invalid or expired code" };
    };
    render(form({ rejectAction }));
    fireEvent.click(screen.getByRole("button", { name: "Reject…" }));
    fireEvent.change(screen.getByLabelText("One-time code"), { target: { value: "111222" } });
    const reject = screen.getByRole("button", { name: "Reject" });
    fireEvent.change(screen.getByLabelText("Reason for rejecting"), { target: { value: "no" } });
    expect(reject).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Reason for rejecting"), {
      target: { value: "Invoice does not match survey" },
    });
    expect(reject).toBeEnabled();
    await act(async () => {
      fireEvent.click(reject);
    });
    expect(await screen.findByRole("alert")).toHaveTextContent("Invalid or expired code");
    expect(submitted?.get("reason")).toBe("Invoice does not match survey");
    expect(submitted?.get("code")).toBe("111222");
  });
});
