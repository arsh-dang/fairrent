import { NextRequest } from "next/server";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { proxy } from "@/proxy";

beforeEach(() => vi.stubEnv("FAIRRENT_WEB_PORT", "3000"));
afterEach(() => vi.unstubAllEnvs());

const page = (host = "127.0.0.1:3000") =>
  proxy(new NextRequest("http://127.0.0.1:3000/", { headers: { host } }));

it("sends a strict policy with a new nonce each time", () => {
  const policy = page().headers.get("content-security-policy")!;
  const nonce = /'nonce-([A-Za-z0-9+/=]+)'/.exec(policy)![1];
  expect(policy).toContain(`script-src 'self' 'nonce-${nonce}' 'strict-dynamic';`);
  for (const rule of [
    "default-src 'self'",
    "connect-src 'self'",
    "object-src 'none'",
    "base-uri 'none'",
    "form-action 'self'",
    "frame-ancestors 'none'",
  ]) {
    expect(policy).toContain(rule);
  }
  expect(policy).not.toMatch(/unsafe|https?:/);
  expect(page().headers.get("content-security-policy")).not.toBe(policy);
});

it("sends the other protective headers", () => {
  const headers = page().headers;
  expect(headers.get("x-content-type-options")).toBe("nosniff");
  expect(headers.get("referrer-policy")).toBe("no-referrer");
  expect(headers.get("x-frame-options")).toBe("DENY");
});

it("refuses any other host name, so a rebound DNS name gets nothing", () => {
  expect(page("evil.example").status).toBe(400);
  expect(page("localhost:3000").status).toBe(200);
});
