import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { chamaDetail, tzs } from "./fixtures";
import { PoolCard } from "./PoolCard";

describe("PoolCard", () => {
  it("shows the pool, reserved, available and paid-out figures in TZS", () => {
    render(<PoolCard chama={chamaDetail({ total_disbursed: tzs(1_500_000) })} />);
    expect(screen.getByText("Kibaha Land Group")).toBeInTheDocument();
    expect(screen.getByText(/2 of 3 admins must approve/)).toBeInTheDocument();
    const figure = (label: string) =>
      document.querySelector(`[data-figure="${label}"]`)?.textContent;
    expect(figure("Pool balance")).toBe("TZS 10,000,000");
    expect(figure("Reserved")).toBe("TZS 8,000,000");
    expect(figure("Available")).toBe("TZS 2,000,000");
    expect(figure("Paid out")).toBe("TZS 1,500,000");
  });
});
