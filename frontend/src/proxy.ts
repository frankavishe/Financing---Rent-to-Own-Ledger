import { NextResponse, type NextRequest } from "next/server";

// Keep in sync with SESSION_COOKIE in src/lib/session.ts (proxy must not import server-only modules).
const SESSION_COOKIE = "rto_session";

/**
 * Optimistic check: no cookie → send to /login. The page itself still verifies the token
 * with the API (expired/invalid tokens are redirected by getCurrentUser()).
 */
export function proxy(request: NextRequest) {
  if (!request.cookies.has(SESSION_COOKIE)) {
    const url = new URL("/login", request.url);
    return NextResponse.redirect(url);
  }
  return NextResponse.next();
}

export const config = {
  matcher: [
    "/dashboard/:path*",
    "/ledger/:path*",
    "/payments/:path*",
    "/admin/:path*",
    "/home/:path*",
    "/landlord/:path*",
  ],
};
