import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { StatusBadge } from "./StatusBadge";

describe("StatusBadge", () => {
  it.each([
    ["current", "Current"],
    ["late", "Late"],
    ["in_default", "In default"],
    ["converted", "Converted"],
    ["forfeited", "Forfeited"],
  ] as const)("labels %s as %s", (status, label) => {
    render(<StatusBadge status={status} />);
    const badge = screen.getByLabelText(`Status: ${label}`);
    expect(badge).toHaveTextContent(label);
    expect(badge).toHaveAttribute("data-status", status);
  });

  it("marks default in red", () => {
    render(<StatusBadge status="in_default" />);
    expect(screen.getByLabelText("Status: In default")).toHaveClass("text-red-900");
  });
});
