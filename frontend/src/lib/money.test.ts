import { describe, expect, it } from "vitest";

import { formatDarTime, formatTzs, parseTzsInput } from "./money";

describe("formatTzs", () => {
  it("formats whole shillings with grouping and currency", () => {
    expect(formatTzs(150000)).toBe("TZS 150,000");
    expect(formatTzs(0)).toBe("TZS 0");
    expect(formatTzs({ amount: 1234567, currency: "TZS" })).toBe("TZS 1,234,567");
    expect(formatTzs(-5000)).toBe("-TZS 5,000");
  });
});

describe("parseTzsInput", () => {
  it.each([
    ["150000", 150000],
    ["150,000", 150000],
    [" 1 500 ", 1500],
    ["TZS 2,000", 2000],
  ])("accepts %j", (raw, expected) => {
    expect(parseTzsInput(raw)).toBe(expected);
  });

  it.each(["", "0", "-500", "1500.50", "1.5", "abc", "1e5", "12,34.5", "99999999999999999"])(
    "rejects %j",
    (raw) => {
      expect(parseTzsInput(raw)).toBeNull();
    },
  );
});

describe("formatDarTime", () => {
  it("shows Africa/Dar_es_Salaam time (UTC+3)", () => {
    expect(formatDarTime("2026-12-15T17:05:00Z")).toBe("15 Dec 2026, 20:05");
  });
});
