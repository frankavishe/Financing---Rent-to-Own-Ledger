/**
 * Money is whole Tanzanian shillings as integers end to end (constitution II).
 * Never parse amounts with parseFloat or do arithmetic on fractional numbers.
 */

export type Money = { amount: number; currency: "TZS" };

const grouping = new Intl.NumberFormat("en-US", { maximumFractionDigits: 0 });

/** `150000` → `"TZS 150,000"`; negatives keep their sign: `"-TZS 5,000"`. */
export function formatTzs(value: number | Money): string {
  const amount = typeof value === "number" ? value : value.amount;
  const sign = amount < 0 ? "-" : "";
  return `${sign}TZS ${grouping.format(Math.abs(amount))}`;
}

/**
 * Parse a user-typed amount. Accepts digits with optional spaces or thousands commas.
 * Returns null for anything that is not a positive whole number of shillings.
 */
export function parseTzsInput(raw: string): number | null {
  const cleaned = raw.trim().replace(/^TZS\s*/i, "").replace(/[\s,]/g, "");
  if (!/^\d+$/.test(cleaned)) return null;
  const value = Number(cleaned);
  if (!Number.isSafeInteger(value) || value <= 0) return null;
  return value;
}

const darFormatter = new Intl.DateTimeFormat("en-GB", {
  timeZone: "Africa/Dar_es_Salaam",
  year: "numeric",
  month: "short",
  day: "2-digit",
  hour: "2-digit",
  minute: "2-digit",
  hour12: false,
});

/** UTC ISO timestamp → Dar es Salaam local time, e.g. `"15 Dec 2026, 20:05"`. */
export function formatDarTime(iso: string): string {
  return darFormatter.format(new Date(iso));
}
