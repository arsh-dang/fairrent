// The web server in public mode (SPEC 15, AC-130, AC-132, AC-133).
import { NextRequest } from "next/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { POST as create } from "@/app/api/runs/route";
import { GET as read } from "@/app/api/runs/[id]/route";
import { sameOrigin } from "@/lib/guard";
import { allow, forgetAll, held, network } from "@/lib/server/visitor";
import { proxy } from "@/proxy";

const TOKEN = "t0ken-" + "abcdefgh".repeat(4);
const ID = "6f1c2f0e-8a57-4b8e-9b0c-2c2f4b1f7a11";
const HOST = "fairrent.example.dev";
const VISITOR = "ab".repeat(32);
const COOKIE = "__Host-fairrent";

const upstream = vi.fn<typeof fetch>();

beforeEach(() => {
  forgetAll();
  vi.stubEnv("FAIRRENT_MODE", "public");
  vi.stubEnv("FAIRRENT_PUBLIC_HOST", HOST);
  vi.stubEnv("FAIRRENT_API_TOKEN", TOKEN);
  vi.stubEnv("FAIRRENT_API_PORT", "8000");
  vi.stubEnv("FAIRRENT_WEB_PORT", "8080");
  vi.stubGlobal("fetch", upstream);
  upstream.mockReset();
  upstream.mockImplementation(async () => Response.json({ ok: true }, { status: 202 }));
});
afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
});

const BASE = { host: HOST, "fly-client-ip": "203.0.113.7" };

function page(path = "/", headers: Record<string, string> = {}): NextRequest {
  return new NextRequest(`http://${HOST}${path}`, { headers: { ...BASE, ...headers } });
}

const setCookie = (response: Response) => response.headers.get("set-cookie") ?? "";

describe("who is answered", () => {
  it("answers the one public host and no other, loopback included", () => {
    expect(proxy(page()).status).toBe(200);
    for (const host of ["evil.example", "127.0.0.1:8080", "localhost:8080", `${HOST}.evil.example`]) {
      expect(proxy(page("/", { host })).status).toBe(400);
    }
  });

  it("answers one health path to any host, with no cookie and no limit", () => {
    for (let n = 0; n < 200; n += 1) {
      const health = proxy(page("/healthz", { host: "10.0.0.1", "fly-client-ip": "" }));
      expect(health.status).toBe(200);
      expect(setCookie(health)).toBe("");
    }
    expect(upstream).not.toHaveBeenCalled();
    expect(proxy(page("/healthz/x", { host: "10.0.0.1" })).status).toBe(400);
  });

  it("tells the browser to stay on https", () => {
    expect(proxy(page()).headers.get("strict-transport-security")).toBe("max-age=31536000");
  });

  it("takes a write only from its own https origin", () => {
    const from = (origin: string) =>
      new Request(`http://${HOST}/api/runs`, { method: "POST", headers: { host: HOST, origin } });
    expect(sameOrigin(from(`https://${HOST}`))).toBe(true);
    expect(sameOrigin(from(`http://${HOST}`))).toBe(false);
    expect(sameOrigin(from("https://evil.example"))).toBe(false);
  });
});

describe("the visitor cookie", () => {
  it("is random, out of the page's reach and a day long", () => {
    const first = setCookie(proxy(page()));
    expect(first).toMatch(new RegExp(`^${COOKIE}=[0-9a-f]{64};`));
    for (const part of ["Path=/", "Max-Age=86400", "Secure", "HttpOnly", "SameSite=lax"]) {
      expect(first.toLowerCase()).toContain(part.toLowerCase());
    }
    expect(first.toLowerCase()).not.toContain("domain=");
    expect(setCookie(proxy(page()))).not.toBe(first);
  });

  it("is kept when the visitor already has one, and replaced when it is not ours", () => {
    const kept = proxy(page("/", { cookie: `${COOKIE}=${VISITOR}` }));
    expect(setCookie(kept)).toContain(`${COOKIE}=${VISITOR}`);
    const bad = proxy(page("/", { cookie: `${COOKIE}=nonsense` }));
    expect(setCookie(bad)).not.toContain("nonsense");
  });
});

describe("requests a minute", () => {
  it("allows 120 from an address and then says when to come back", () => {
    for (let n = 0; n < 120; n += 1) expect(proxy(page()).status).toBe(200);
    const over = proxy(page("/api/runs"));
    expect(over.status).toBe(429);
    expect(Number(over.headers.get("retry-after"))).toBeGreaterThan(0);
    expect(Number(over.headers.get("retry-after"))).toBeLessThanOrEqual(60);
    expect(proxy(page("/", { "fly-client-ip": "198.51.100.9" })).status).toBe(200);
    // the built files are not counted
    expect(proxy(page("/_next/static/chunks/a.js")).status).toBe(200);
  });

  it("starts again after the minute", () => {
    for (let n = 0; n < 120; n += 1) allow("a", 1000);
    expect(allow("a", 1000)).toBe(60);
    expect(allow("a", 61_001)).toBeNull();
  });

  it("counts an IPv6 network as one address", () => {
    expect(network("2001:db8:1:2::1")).toBe(network("2001:db8:1:2:ffff:ffff:ffff:ffff"));
    expect(network("2001:db8:1:3::1")).not.toBe(network("2001:db8:1:2::1"));
    expect(network("::ffff:203.0.113.7")).toBe("203.0.113.7");
  });

  it("refuses a request with no address from the platform", () => {
    expect(proxy(page("/", { "fly-client-ip": "" })).status).toBe(400);
    expect(proxy(page("/", { "fly-client-ip": "1.2.3.4, 5.6.7.8" })).status).toBe(400);
  });
});

describe("what reaches the API", () => {
  const headers = {
    ...BASE,
    origin: `https://${HOST}`,
    "content-type": "application/json",
    "idempotency-key": ID,
  };
  const forged = {
    "x-fairrent-visitor": "cd".repeat(32),
    "x-fairrent-address": "10.9.9.9",
    "x-forwarded-for": "10.9.9.9",
    authorization: "Bearer from-the-browser",
  };

  it("builds the identity and address itself and forwards no cookie", async () => {
    const request = new Request(`http://${HOST}/api/runs`, {
      method: "POST",
      body: "{}",
      headers: { ...headers, ...forged, cookie: `other=1; ${COOKIE}=${VISITOR}` },
    });
    expect((await create(request)).status).toBe(202);
    const sent = Object.fromEntries(new Headers(upstream.mock.calls[0]![1]!.headers));
    expect(sent).toEqual({
      authorization: `Bearer ${TOKEN}`,
      "content-type": "application/json",
      "idempotency-key": ID,
      "x-fairrent-visitor": VISITOR,
      "x-fairrent-address": "203.0.113.7",
    });
  });

  it("sends no identity of the browser's choosing when there is no cookie", async () => {
    const request = new Request(`http://${HOST}/api/runs/${ID}`, {
      headers: { ...BASE, ...forged },
    });
    await read(request, { params: Promise.resolve({ id: ID }) });
    const sent = new Headers(upstream.mock.calls[0]![1]!.headers);
    expect(sent.get("x-fairrent-visitor")).toBeNull();
    expect(sent.get("x-fairrent-address")).toBe("203.0.113.7");
  });

  it("adds neither in local mode", async () => {
    vi.stubEnv("FAIRRENT_MODE", "local");
    const request = new Request(`http://127.0.0.1:8080/api/runs/${ID}`, {
      headers: { host: "127.0.0.1:8080", cookie: `${COOKIE}=${VISITOR}`, "fly-client-ip": "1.2.3.4" },
    });
    await read(request, { params: Promise.resolve({ id: ID }) });
    const sent = new Headers(upstream.mock.calls[0]![1]!.headers);
    expect([...sent.keys()]).toEqual(["authorization"]);
  });
});

describe("what a stranger's page can do", () => {
  const from = (site: string, method: string) =>
    proxy(
      new NextRequest(`http://${HOST}/api/runs`, {
        method,
        headers: { ...BASE, "sec-fetch-site": site },
      }),
    );

  it("cannot replace the visitor's cookie with a cross-site write", () => {
    expect(setCookie(from("cross-site", "POST"))).toBe("");
    expect(setCookie(from("same-site", "POST"))).toBe("");
    expect(setCookie(from("same-origin", "POST"))).toContain(COOKIE);
    expect(setCookie(from("cross-site", "GET"))).toContain(COOKIE); // a followed link
  });
});

describe("what is kept about an address", () => {
  it("is gone once its minute is over", () => {
    allow("a", 1000);
    allow("b", 30_000);
    expect(held()).toBe(2);
    allow("c", 62_000);
    expect(held()).toBe(2); // "a" has gone
    allow("d", 200_000);
    expect(held()).toBe(1);
  });
});

it("holds no more of a request body than the API would take", async () => {
  const { default: configFor } = await import("../next.config");
  expect(configFor("phase-production-server").experimental?.proxyClientMaxBodySize).toBe(8192);
});
