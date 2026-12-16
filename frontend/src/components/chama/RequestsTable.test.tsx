import { fireEvent, render, screen } from "@testing-library/react";
import { act } from "react";
import { describe, expect, it } from "vitest";

import { request } from "./fixtures";
import { RequestsTable } from "./RequestsTable";

const noop = async () => ({});
const actions = {
  codeAction: noop,
  approveAction: noop,
  rejectAction: noop,
  cancelAction: noop,
};

describe("RequestsTable", () => {
  it("shows payee, amount, status, approvals and requester", () => {
    render(<RequestsTable chamaId="c1" requests={[request()]} actions={actions} />);
    const row = screen.getByText("Mzee Salum Land Sales").closest("tr");
    expect(row).toHaveTextContent("Deposit on 20 acres, Kibaha");
    expect(row).toHaveTextContent("TZS 8,000,000");
    expect(row).toHaveTextContent("Pending");
    expect(row).toHaveTextContent("1 of 2");
    expect(row).toHaveTextContent("Rehema Ally");
  });

  it("offers the decision form only to eligible admins of pending requests", () => {
    render(
      <RequestsTable
        chamaId="c1"
        requests={[
          request(),
          request({ id: "r2", my_role: "decided" }),
          request({ id: "r3", my_role: "requester" }),
          request({ id: "r4", status: "executed", my_role: "none", entry_no: 12 }),
        ]}
        actions={actions}
      />,
    );
    expect(screen.getAllByRole("button", { name: "Send me a code" })).toHaveLength(1);
    expect(screen.getByText("You have decided")).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: "Withdraw request" })).toHaveLength(1);
    expect(screen.getByText("entry #12")).toBeInTheDocument();
    expect(screen.getByText("Paid out")).toBeInTheDocument();
  });

  it("is read-only without actions (members)", () => {
    render(<RequestsTable chamaId="c1" requests={[request()]} />);
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });

  it("shows why a request closed, and rejection reasons", () => {
    render(
      <RequestsTable
        chamaId="c1"
        requests={[
          request({
            status: "rejected",
            close_reason: "quorum_unreachable",
            my_role: "none",
            decisions: [
              {
                admin: { user_id: "a2", name: "Juma Ali" },
                decision: "reject",
                reason: "Invoice does not match survey",
                decided_at: "2026-12-16T10:00:00Z",
              },
            ],
          }),
        ]}
        actions={actions}
      />,
    );
    expect(screen.getByText("Quorum can no longer be reached")).toBeInTheDocument();
    expect(
      screen.getByText("Rejected by Juma Ali: Invoice does not match survey"),
    ).toBeInTheDocument();
  });

  it("lets the requester withdraw a pending request", async () => {
    let submitted: FormData | undefined;
    const cancelAction = async (_prev: object, fd: FormData) => {
      submitted = fd;
      return { success: "Request withdrawn; the reserved amount is available again" };
    };
    render(
      <RequestsTable
        chamaId="c1"
        requests={[request({ my_role: "requester" })]}
        actions={{ ...actions, cancelAction }}
      />,
    );
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Withdraw request" }));
    });
    expect(await screen.findByRole("status")).toHaveTextContent("Request withdrawn");
    expect(submitted?.get("request_id")).toBe("r1");
  });

  it("says when there are no requests", () => {
    render(<RequestsTable chamaId="c1" requests={[]} />);
    expect(screen.getByText("No payout requests yet.")).toBeInTheDocument();
  });
});
