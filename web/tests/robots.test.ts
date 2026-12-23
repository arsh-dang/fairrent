// What crawlers are asked to read (SPEC AC-139).
import { NextRequest } from "next/server";
import { afterEach, describe, expect, it, vi } from "vitest";

import robots from "@/app/robots";
import { proxy } from "@/proxy";

afterEach(() => vi.unstubAllEnvs());

describe("robots.txt", () => {
  it("allows the front page and About, and not the run and API routes", () => {
    expect(robots()).toEqual({
      rules: { userAgent: "*", allow: ["/", "/about"], disallow: ["/api/", "/runs"] },
    });
  });

  it("is served with no cookie and no count against the visitor", () => {
    vi.stubEnv("FAIRRENT_MODE", "public");
    vi.stubEnv("FAIRRENT_PUBLIC_HOST", "fairrent.example.dev");
    const headers = { host: "fairrent.example.dev" }; // no address: nothing counts it
    const answer = proxy(new NextRequest("https://fairrent.example.dev/robots.txt", { headers }));
    expect(answer.status).toBe(200);
    expect(answer.headers.get("set-cookie")).toBeNull();
  });
});
