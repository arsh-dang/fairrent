// Runs before every request: refuses foreign host names and sets the security headers, with a new
// script nonce each time (ADR-0019).
import { NextRequest, NextResponse } from "next/server";

import { allowedHost, publicMode } from "@/lib/guard";
import {
  allow,
  clientAddress,
  COOKIE,
  COOKIE_SECONDS,
  network,
  newVisitor,
  visitorOf,
} from "@/lib/server/visitor";

// answers the platform's health check, whatever host it names; touches nothing
const HEALTH_PATH = "/healthz";
// built files: not counted against the visitor, and no cookie on them
const ASSETS = /^\/(?:_next\/static\/|(?:icon\.svg|apple-icon\.png|favicon\.ico|robots\.txt)$)/;

const refuse = (status: number, code: string, headers?: HeadersInit) =>
  NextResponse.json({ error: { code } }, { status, headers });

export function proxy(request: NextRequest): NextResponse {
  const open = publicMode();
  if (open && request.nextUrl.pathname === HEALTH_PATH) {
    return new NextResponse("ok", { headers: { "cache-control": "no-store" } });
  }
  if (!allowedHost(request.headers.get("host"))) return refuse(400, "BAD_HOST");

  let visitor: string | undefined;
  if (open && !ASSETS.test(request.nextUrl.pathname)) {
    const address = clientAddress(request.headers);
    if (address === null) return refuse(400, "NO_ADDRESS");
    const wait = allow(network(address)!, Date.now());
    if (wait !== null) return refuse(429, "TOO_MANY_REQUESTS", { "retry-after": String(wait) });
    visitor = visitorOf(request.headers);
    // another site's write arrives without the cookie (SameSite=Lax): answering it with a new one
    // would take the visitor's own report from them
    const site = request.headers.get("sec-fetch-site");
    const own = site === null || site === "same-origin" || site === "none";
    if (visitor === undefined && (own || ["GET", "HEAD"].includes(request.method))) {
      visitor = newVisitor();
      request.cookies.set(COOKIE, visitor); // the handler of this very request sees it too
    }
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
  if (open) response.headers.set("strict-transport-security", "max-age=31536000");
  if (visitor !== undefined) {
    response.cookies.set(COOKIE, visitor, {
      httpOnly: true,
      secure: true,
      sameSite: "lax",
      path: "/",
      maxAge: COOKIE_SECONDS,
    });
  }
  return response;
}
