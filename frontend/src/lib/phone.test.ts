import { describe, expect, it } from "vitest";

import { looksLikeTzMobile, normalizeTzMobile } from "./phone";

describe("normalizeTzMobile", () => {
  it.each([
    ["0712345678", "+255712345678"],
    ["0612345678", "+255612345678"],
    ["255712345678", "+255712345678"],
    ["+255 712-345-678", "+255712345678"],
  ])("normalizes %s", (raw, expected) => {
    expect(normalizeTzMobile(raw)).toBe(expected);
  });

  it.each(["", "0222123456", "+254712345678", "07123456", "abc"])("rejects %s", (raw) => {
    expect(looksLikeTzMobile(raw)).toBe(false);
  });
});
