// Runs before every request: refuses foreign host names and sets the security headers, with a new
// script nonce each time (ADR-0019).
import { NextRequest, NextResponse } from "next/server";

import { allowedHost } from "@/lib/guard";

export function proxy(request: NextRequest): NextResponse {
  if (!allowedHost(request.headers.get("host"))) {
    return NextResponse.json({ error: { code: "BAD_HOST" } }, { status: 400 });
  }
  const nonce = Buffer.from(crypto.randomUUID()).toString("base64");
  // the development server needs eval and injected styles; a built app gets neither
  const dev = process.env.NODE_ENV === "development";
  const policy = [
    "default-src 'self'",
    `script-src 'self' 'nonce-${nonce}' 'strict-dynamic'${dev ? " 'unsafe-eval'" : ""}`,
    `style-src 'self' ${dev ? "'unsafe-inline'" : `'nonce-${nonce}'`}`,
    "img-src 'self'",
    "font-src 'self'",
    "connect-src 'self'",
    "object-src 'none'",
    "base-uri 'none'",
    "form-action 'self'",
    "frame-ancestors 'none'",
  ].join("; ");

  const sent = new Headers(request.headers);
  sent.set("content-security-policy", policy); // Next reads the nonce from here
  const response = NextResponse.next({ request: { headers: sent } });
  response.headers.set("content-security-policy", policy);
  response.headers.set("x-content-type-options", "nosniff");
  response.headers.set("x-frame-options", "DENY");
  response.headers.set("referrer-policy", "no-referrer");
  response.headers.set("permissions-policy", "camera=(), microphone=(), geolocation=()");
  response.headers.set("cross-origin-opener-policy", "same-origin");
  return response;
}
