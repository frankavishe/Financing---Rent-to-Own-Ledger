import { fireEvent, render, screen } from "@testing-library/react";
import { act } from "react";
import { describe, expect, it } from "vitest";

import { payee } from "./fixtures";
import { PayeeForm, PayeeList } from "./PayeeForm";

const noop = async () => ({});

describe("PayeeForm", () => {
  it("submits a payee and shows the result", async () => {
    let submitted: FormData | undefined;
    const action = async (_prev: object, fd: FormData) => {
      submitted = fd;
      return { success: "Added Mzee Salum Land Sales (•••• 123); verify it before it can be paid" };
    };
    render(<PayeeForm action={action} />);
    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "Mzee Salum Land Sales" } });
    fireEvent.change(screen.getByLabelText("Kind"), { target: { value: "surveyor" } });
    fireEvent.change(screen.getByLabelText("Paid to"), { target: { value: "bank_account" } });
    fireEvent.change(screen.getByLabelText(/Mobile money number or bank account/), {
      target: { value: "0150123456789" },
    });
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Add payee" }));
    });
    expect(await screen.findByRole("status")).toHaveTextContent("•••• 123");
    expect(submitted?.get("kind")).toBe("surveyor");
    expect(submitted?.get("destination_kind")).toBe("bank_account");
    expect(submitted?.get("destination")).toBe("0150123456789");
  });
});

describe("PayeeList", () => {
  const list = [
    payee({ id: "p1", name: "Verified Seller", destination: "+255713000123" }),
    payee({ id: "p2", name: "New Surveyor", kind: "surveyor", status: "unverified" }),
    payee({ id: "p3", name: "Old Seller", status: "revoked" }),
  ];

  it("shows status and offers verify or revoke where allowed", () => {
    render(<PayeeList payees={list} verifyAction={noop} revokeAction={noop} />);
    expect(screen.getByRole("button", { name: "Verify New Surveyor" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Revoke Verified Seller" })).toBeInTheDocument();
    expect(screen.getAllByRole("button")).toHaveLength(2);
    // the full destination when the API sent it (platform admins), masked otherwise
    expect(screen.getByText("Verified Seller").closest("tr")).toHaveTextContent("+255713000123");
    expect(screen.getByText("New Surveyor").closest("tr")).toHaveTextContent("•••• 123");
  });

  it("asks for a reason before revoking", async () => {
    let submitted: FormData | undefined;
    const revokeAction = async (_prev: object, fd: FormData) => {
      submitted = fd;
      return { success: "Verified Seller is revoked; its pending requests were cancelled" };
    };
    render(<PayeeList payees={list} verifyAction={noop} revokeAction={revokeAction} />);
    fireEvent.click(screen.getByRole("button", { name: "Revoke Verified Seller" }));
    const confirm = screen.getByRole("button", { name: "Confirm revoke" });
    expect(confirm).toBeDisabled();
    fireEvent.change(screen.getByLabelText(/Reason for revoking/), {
      target: { value: "Account closed" },
    });
    await act(async () => {
      fireEvent.click(confirm);
    });
    expect(await screen.findByRole("status")).toHaveTextContent("is revoked");
    expect(submitted?.get("payee_id")).toBe("p1");
    expect(submitted?.get("reason")).toBe("Account closed");
  });
});
