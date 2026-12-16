import { fireEvent, render, screen } from "@testing-library/react";
import { act } from "react";
import { describe, expect, it } from "vitest";

import { AllocateForm } from "./AllocateForm";

const chamas = [
  {
    id: "c1",
    name: "Kibaha Land Group",
    members: [
      { user_id: "m1", name: "Mwajuma Said" },
      { user_id: "m2", name: "Juma Ali" },
    ],
  },
  { id: "c2", name: "Bagamoyo Plots", members: [{ user_id: "m3", name: "Neema Said" }] },
];

describe("AllocateForm", () => {
  it("allocates to a tenant by phone when there are no Chamas", async () => {
    let submitted: FormData | undefined;
    const action = async (_prev: object, fd: FormData) => {
      submitted = fd;
      return { success: "Allocated with entry #7" };
    };
    render(<AllocateForm action={action} eventId="e1" />);
    fireEvent.click(screen.getByRole("button", { name: "Allocate" }));
    expect(screen.queryByLabelText("Allocate to")).not.toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Tenant phone"), { target: { value: "0712345123" } });
    fireEvent.change(screen.getByLabelText("Allocation note"), { target: { value: "Typo" } });
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Allocate" }));
    });
    expect(await screen.findByRole("status")).toHaveTextContent("Allocated with entry #7");
    expect(submitted?.get("target")).toBe("tenant");
    expect(submitted?.get("tenant_phone")).toBe("0712345123");
  });

  it("allocates to a Chama member: pick the Chama, then the member", async () => {
    let submitted: FormData | undefined;
    const action = async (_prev: object, fd: FormData) => {
      submitted = fd;
      return { success: "Allocated to the Chama pool with entry #9" };
    };
    render(<AllocateForm action={action} eventId="e1" chamas={chamas} />);
    fireEvent.click(screen.getByRole("button", { name: "Allocate" }));
    fireEvent.change(screen.getByLabelText("Allocate to"), { target: { value: "chama" } });
    expect(screen.queryByLabelText("Tenant phone")).not.toBeInTheDocument();
    expect(screen.getByLabelText("Member")).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Chama"), { target: { value: "c1" } });
    const member = screen.getByLabelText("Member");
    expect(member).toBeEnabled();
    expect(
      Array.from(member.querySelectorAll("option"))
        .map((o) => o.textContent)
        .slice(1),
    ).toEqual(["Mwajuma Said", "Juma Ali"]);
    fireEvent.change(member, { target: { value: "m2" } });
    fireEvent.change(screen.getByLabelText("Allocation note"), {
      target: { value: "Paid with the wrong number" },
    });
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Allocate" }));
    });
    expect(await screen.findByRole("status")).toHaveTextContent("Chama pool");
    expect(submitted?.get("target")).toBe("chama");
    expect(submitted?.get("chama_id")).toBe("c1");
    expect(submitted?.get("user_id")).toBe("m2");
  });
});
