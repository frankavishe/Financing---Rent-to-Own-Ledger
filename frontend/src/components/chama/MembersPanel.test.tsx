import { fireEvent, render, screen } from "@testing-library/react";
import { act } from "react";
import { describe, expect, it } from "vitest";

import { member, tzs } from "./fixtures";
import { MembersPanel } from "./MembersPanel";

const noop = async () => ({});

describe("MembersPanel", () => {
  it("lists members with their contribution totals and greys out removed ones", () => {
    render(
      <MembersPanel
        chamaId="c1"
        members={[
          member(),
          member({ user_id: "m2", name: "Juma Ali", contribution: tzs(0) }),
          member({ user_id: "m3", name: "Baraka Old", removed_at: "2026-12-17T09:00:00Z" }),
        ]}
        addAction={noop}
        removeAction={noop}
      />,
    );
    expect(screen.getByText("Mwajuma Said").closest("tr")).toHaveTextContent("TZS 500,000");
    expect(screen.getByText("Juma Ali").closest("tr")).toHaveTextContent("TZS 0");
    expect(screen.getByText("Baraka Old").closest("tr")).toHaveTextContent("(removed)");
    expect(
      screen.getAllByRole("button", { name: /^Remove / }).map((b) => b.textContent),
    ).toEqual(["Remove Mwajuma Said", "Remove Juma Ali"]);
  });

  it("adds a member by phone and shows the result without the phone", async () => {
    let submitted: FormData | undefined;
    const addAction = async (_prev: object, fd: FormData) => {
      submitted = fd;
      return { success: "Member added; 1 members now" };
    };
    render(<MembersPanel chamaId="c1" members={[]} addAction={addAction} removeAction={noop} />);
    expect(screen.getByText("No members yet.")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText(/Add a member by phone/), {
      target: { value: "0713000201" },
    });
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Add member" }));
    });
    expect(await screen.findByRole("status")).toHaveTextContent("Member added; 1 members now");
    expect(submitted?.get("phone")).toBe("0713000201");
    expect(submitted?.get("chama_id")).toBe("c1");
  });

  it("removes a member", async () => {
    let submitted: FormData | undefined;
    const removeAction = async (_prev: object, fd: FormData) => {
      submitted = fd;
      return { error: "Not a member of this Chama" };
    };
    render(
      <MembersPanel chamaId="c1" members={[member()]} addAction={noop} removeAction={removeAction} />,
    );
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Remove Mwajuma Said" }));
    });
    expect(await screen.findByRole("alert")).toHaveTextContent("Not a member of this Chama");
    expect(submitted?.get("user_id")).toBe("m1");
  });
});
