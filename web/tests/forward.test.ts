import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { POST as create } from "@/app/api/runs/route";
import { POST as decide } from "@/app/api/runs/[id]/decision/route";
import { GET as events } from "@/app/api/runs/[id]/events/route";
import { GET as read } from "@/app/api/runs/[id]/route";

const TOKEN = "t0ken-" + "abcdefgh".repeat(4);
const ID = "6f1c2f0e-8a57-4b8e-9b0c-2c2f4b1f7a11";
const HOST = "127.0.0.1:3000";

const upstream = vi.fn<typeof fetch>();

beforeEach(() => {
  vi.stubEnv("FAIRRENT_API_TOKEN", TOKEN);
  vi.stubEnv("FAIRRENT_API_PORT", "8000");
  vi.stubEnv("FAIRRENT_WEB_PORT", "3000");
  vi.stubGlobal("fetch", upstream);
  upstream.mockReset();
  upstream.mockImplementation(async () => Response.json({ ok: true }, { status: 202 }));
});
afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
});

const params = (id: string) => ({ params: Promise.resolve({ id }) });

function post(body: string, headers: Record<string, string> = {}): Request {
  return new Request(`http://${HOST}/api/runs`, {
    method: "POST",
    body,
    headers: {
      host: HOST,
      origin: `http://${HOST}`,
      "content-type": "application/json",
      ...headers,
    },
  });
}

function get(headers: Record<string, string> = {}): Request {
  return new Request(`http://${HOST}/api/runs/${ID}`, { headers: { host: HOST, ...headers } });
}

async function code(response: Response): Promise<[number, string]> {
  const body = (await response.json()) as { error: { code: string } };
  return [response.status, body.error.code];
}

describe("what reaches the API", () => {
  it("adds the token and only the allowed headers", async () => {
    const request = post('{"message":"x","synthetic":true}', {
      "idempotency-key": ID,
      cookie: "a=b",
      authorization: "Bearer from-the-browser",
      "x-forwarded-host": "evil.example",
    });
    const response = await create(request);
    expect(response.status).toBe(202);
    const [url, init] = upstream.mock.calls[0]!;
    expect(url).toBe("http://127.0.0.1:8000/runs");
    expect(Object.fromEntries(new Headers(init!.headers))).toEqual({
      authorization: `Bearer ${TOKEN}`,
      "content-type": "application/json",
      "idempotency-key": ID,
    });
    expect(init!.method).toBe("POST");
    expect(init!.redirect).toBe("error");
    expect(new TextDecoder().decode(init!.body as Uint8Array)).toBe(
      '{"message":"x","synthetic":true}',
    );
  });

  it("maps the four routes", async () => {
    await read(get(), params(ID));
    await decide(post("{}"), params(ID));
    await events(get(), params(ID));
    expect(upstream.mock.calls.map(([url]) => url)).toEqual([
      `http://127.0.0.1:8000/runs/${ID}`,
      `http://127.0.0.1:8000/runs/${ID}/decision`,
      `http://127.0.0.1:8000/runs/${ID}/events`,
    ]);
  });

  it("returns only the allowed response headers, never cached", async () => {
    upstream.mockResolvedValueOnce(
      Response.json(
        { error: { code: "RATE_LIMITED" } },
        { status: 429, headers: { "retry-after": "60", "set-cookie": "a=b", server: "uvicorn" } },
      ),
    );
    const response = await read(get(), params(ID));
    expect(response.status).toBe(429);
    expect(Object.fromEntries(response.headers)).toEqual({
      "content-type": "application/json",
      "retry-after": "60",
      "cache-control": "no-store",
    });
  });
});

describe("what never reaches the API", () => {
  it.each([
    ["another host name", { host: "evil.example" }],
    ["another port", { host: "127.0.0.1:9999" }],
    ["no host", { host: "" }],
  ])("%s", async (_name, headers) => {
    expect(await code(await read(get(headers), params(ID)))).toEqual([400, "BAD_HOST"]);
    expect(upstream).not.toHaveBeenCalled();
  });

  it.each([
    ["a foreign origin", { origin: "http://evil.example" }],
    ["no origin on a write", { origin: "" }],
    ["a cross-site fetch", { "sec-fetch-site": "cross-site" }],
  ])("%s", async (_name, headers) => {
    expect(await code(await create(post("{}", headers)))).toEqual([403, "BAD_ORIGIN"]);
    expect(upstream).not.toHaveBeenCalled();
  });

  it.each(["x", "../health", `${ID}/..`, `${ID}x`])("a run id of %s", async (id) => {
    expect(await code(await read(get(), params(id)))).toEqual([404, "NOT_FOUND"]);
    expect(upstream).not.toHaveBeenCalled();
  });

  it("a large body, or one that is not JSON", async () => {
    expect(await code(await create(post("x".repeat(4097))))).toEqual([413, "TOO_LARGE"]);
    const text = post("hi", { "content-type": "text/plain" });
    expect(await code(await create(text))).toEqual([415, "UNSUPPORTED_MEDIA_TYPE"]);
    expect(upstream).not.toHaveBeenCalled();
  });

  it.each(["FAIRRENT_API_TOKEN", "FAIRRENT_API_PORT", "FAIRRENT_WEB_PORT"])(
    "anything, without %s",
    async (name) => {
      vi.stubEnv(name, "");
      const response = await read(get(), params(ID));
      expect([400, 503]).toContain(response.status);
      expect(upstream).not.toHaveBeenCalled();
    },
  );
});

describe("failures and the event stream", () => {
  it("says the API is down, with a code and nothing else", async () => {
    upstream.mockRejectedValueOnce(new Error(`connect ECONNREFUSED ${TOKEN}`));
    const response = await read(get(), params(ID));
    expect(response.status).toBe(503);
    expect(await response.text()).toBe('{"error":{"code":"API_DOWN"}}');
  });

  it("treats an answer that is not the API's as down", async () => {
    upstream.mockResolvedValueOnce(
      new Response("<html>", { headers: { "content-type": "text/html" } }),
    );
    expect(await code(await read(get(), params(ID)))).toEqual([503, "API_DOWN"]);
  });

  it("says the server is busy, and when to retry, at the API's connection cap", async () => {
    upstream.mockResolvedValueOnce(
      new Response("Service Unavailable", {
        status: 503,
        headers: { "content-type": "text/plain; charset=utf-8" },
      }),
    );
    const response = await read(get(), params(ID));
    expect(response.headers.get("retry-after")).toBe("10");
    expect(await code(response)).toEqual([503, "SERVER_BUSY"]);
  });

  it("relays the stream as it arrives and closes upstream when the browser leaves", async () => {
    let seen: AbortSignal | undefined;
    upstream.mockImplementationOnce(async (_url, init) => {
      seen = init!.signal as AbortSignal;
      const body = new ReadableStream<Uint8Array>({
        start: (stream) => stream.enqueue(new TextEncoder().encode("data: one\n\n")),
      });
      return new Response(body, { headers: { "content-type": "text/event-stream" } });
    });
    const browser = new AbortController();
    const request = new Request(get(), { signal: browser.signal });
    const response = await events(request, params(ID));
    expect(response.headers.get("content-type")).toBe("text/event-stream");
    const first = await response.body!.getReader().read();
    expect(new TextDecoder().decode(first.value)).toBe("data: one\n\n");
    browser.abort();
    expect(seen!.aborted).toBe(true);
  });
});

describe("the log", () => {
  it("names the code and nothing else", async () => {
    const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
    upstream.mockRejectedValueOnce(new Error(`refused ${TOKEN}`));
    await read(get(), params(ID));
    await read(get({ host: "evil.example" }), params(ID));
    expect(warn.mock.calls).toEqual([["proxy: 503 API_DOWN"], ["proxy: 400 BAD_HOST"]]);
    warn.mockRestore();
  });
});

describe("the development server", () => {
  it("forwards with no authorization when there is no token", async () => {
    vi.stubEnv("NODE_ENV", "development");
    vi.stubEnv("FAIRRENT_API_TOKEN", "");
    await read(get(), params(ID));
    expect(new Headers(upstream.mock.calls[0]![1]!.headers).has("authorization")).toBe(false);
  });

  it("refuses to use a token at all", async () => {
    vi.stubEnv("NODE_ENV", "development");
    expect(await code(await read(get(), params(ID)))).toEqual([503, "API_DOWN"]);
    expect(upstream).not.toHaveBeenCalled();
  });
});

describe("a body that never finishes", () => {
  it("is given up on, and nothing reaches the API", async () => {
    vi.useFakeTimers();
    let cancelled = false;
    const slow = new ReadableStream<Uint8Array>({
      start: (stream) => stream.enqueue(new TextEncoder().encode("{")),
      cancel: () => void (cancelled = true),
    });
    const request = new Request(`http://${HOST}/api/runs`, {
      method: "POST",
      body: slow,
      headers: { host: HOST, origin: `http://${HOST}`, "content-type": "application/json" },
      duplex: "half",
    } as RequestInit);
    const answer = create(request);
    await vi.advanceTimersByTimeAsync(10_000);
    expect(await code(await answer)).toEqual([408, "TOO_SLOW"]);
    expect(cancelled).toBe(true);
    expect(upstream).not.toHaveBeenCalled();
    vi.useRealTimers();
  });
});
