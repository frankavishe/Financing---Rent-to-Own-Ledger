// Client-side hint only. The backend is the source of truth for phone validation.
const SEPARATORS = /[\s\-.()]/g;
const TZ_MOBILE = /^(?:0|255|\+255)([67]\d{8})$/;

export function normalizeTzMobile(raw: string): string | null {
  const m = raw.replace(SEPARATORS, "").match(TZ_MOBILE);
  return m ? `+255${m[1]}` : null;
}

export function looksLikeTzMobile(raw: string): boolean {
  return normalizeTzMobile(raw) !== null;
}
