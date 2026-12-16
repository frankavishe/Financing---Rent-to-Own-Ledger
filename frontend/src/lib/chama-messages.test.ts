import { describe, expect, it, vi } from "vitest";

vi.mock("server-only", () => ({}));

const { ApiError } = await import("./api");
const { decisionErrorMessage } = await import("./chama-messages");

const wrongCode = (left?: number) =>
  new ApiError(400, "Invalid or expired code", {
    detail: "Invalid or expired code",
    ...(left === undefined ? {} : { attempts_left: left }),
  });

describe("decisionErrorMessage", () => {
  it("adds the attempts left to a wrong code", () => {
    expect(decisionErrorMessage(wrongCode(4))).toBe("Invalid or expired code · 4 attempts left");
    expect(decisionErrorMessage(wrongCode(1))).toBe("Invalid or expired code · 1 attempt left");
  });

  it("falls back to the plain message", () => {
    expect(decisionErrorMessage(wrongCode())).toBe("Invalid or expired code");
    const locked = new ApiError(423, "Too many wrong codes; request a new one");
    expect(decisionErrorMessage(locked)).toBe("Too many wrong codes; request a new one");
    expect(decisionErrorMessage(new Error("boom"))).toBe("Something went wrong. Please try again.");
  });
});
