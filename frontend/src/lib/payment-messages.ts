import type { IngestResult } from "./payments-types";

/** One line describing what happened to a simulated payment, for the payments desk. */
export function describeIngest(result: IngestResult): string {
  const split = result.split_entry_no ? ` · rent-to-own split #${result.split_entry_no}` : "";
  const entry = (result.entry_no ? ` · entry #${result.entry_no}` : "") + split;
  if (result.duplicate) {
    const differed = result.mismatch ? " · content differed from the original" : "";
    return `Already processed (${result.outcome}${entry})${differed}`;
  }
  if (result.outcome === "matched" && result.chama_name) {
    return `Credited to ${result.chama_name}'s pool${entry}`;
  }
  const label = { matched: "Matched to tenant", suspense: "Sent to suspense", rejected: "Rejected" };
  return `${label[result.outcome]}${entry}`;
}
