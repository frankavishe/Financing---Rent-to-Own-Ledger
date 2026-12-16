import { describe, expect, it } from "vitest";

import { describeIngest } from "./payment-messages";
import type { IngestResult } from "./payments-types";

const base: IngestResult = {
  event_id: "e1",
  outcome: "matched",
  duplicate: false,
  mismatch: false,
  entry_no: 7,
  split_entry_no: null,
};

describe("describeIngest", () => {
  it("labels a tenant match, with and without a split", () => {
    expect(describeIngest(base)).toBe("Matched to tenant · entry #7");
    expect(describeIngest({ ...base, split_entry_no: 8 })).toBe(
      "Matched to tenant · entry #7 · rent-to-own split #8",
    );
  });

  it("labels a Chama deposit by its Chama", () => {
    expect(describeIngest({ ...base, chama_name: "Kibaha Land Group" })).toBe(
      "Credited to Kibaha Land Group's pool · entry #7",
    );
  });

  it("labels suspense and duplicates", () => {
    expect(describeIngest({ ...base, outcome: "suspense", entry_no: 3 })).toBe(
      "Sent to suspense · entry #3",
    );
    expect(
      describeIngest({ ...base, duplicate: true, chama_name: "Kibaha Land Group", mismatch: true }),
    ).toBe("Already processed (matched · entry #7) · content differed from the original");
  });
});
