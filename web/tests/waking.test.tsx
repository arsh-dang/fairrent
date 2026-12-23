// @vitest-environment jsdom
// A stopped machine takes a while to answer (SPEC AC-136), and a refused visitor is shown where
// else to look (AC-137).
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { PublicMode } from "@/components/PublicMode";
import { RentCheckForm } from "@/components/RentCheckForm";
import { RunView } from "@/components/RunView";

const ID = "3b1f0c2a-8a1e-4a47-9a3e-0f6c1f2b7d10";
const down = () => Response.json({ error: { code: "API_DOWN" } }, { status: 503 });
const refused = (code: string, status: number) =>
  Response.json({ error: { code } }, { status, headers: { "retry-after": "600" } });
const made = () => Response.json({ run_id: ID }, { status: 202 });
const fetched = vi.fn<(url: string, init?: RequestInit) => Promise<Response>>();

beforeEach(() => {
  vi.useFakeTimers();
  vi.stubGlobal("fetch", fetched);
});
afterEach(() => {
  cleanup();
  fetched.mockReset();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

const later = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms));
const text = () => document.body.textContent ?? "";

async function submit(isPublic = true) {
  const started = vi.fn();
  render(
    <PublicMode value={isPublic}>
      <RentCheckForm onStarted={started} />
    </PublicMode>,
  );
  const fill = (name: RegExp, value: string) =>
    fireEvent.change(screen.getByLabelText(name), { target: { value } });
  fill(/area/i, "2300");
  fill(/bedrooms/i, "2");
  fill(/type/i, "unit");
  fill(/rent/i, "650");
  fireEvent.click(screen.getByRole("button", { name: /check/i }));
  await later(0);
  return started;
}

const keys = () =>
  fetched.mock.calls.map(([, init]) => new Headers(init?.headers).get("idempotency-key"));

describe("starting a check while the demo wakes", () => {
  it("says so, tries again with the same key, and goes on", async () => {
    fetched.mockResolvedValueOnce(down()).mockRejectedValueOnce(new TypeError("offline"));
    fetched.mockResolvedValueOnce(made());
    const started = await submit();
    expect(text()).toMatch(/waking up/i);
    await later(4000);
    expect(started).toHaveBeenCalledWith(ID);
    expect(new Set(keys()).size).toBe(1);
    expect(fetched).toHaveBeenCalledTimes(3);
  });

  it("says so when the answer is only slow", async () => {
    fetched.mockImplementation(() => new Promise(() => {}));
    await submit();
    expect(text()).not.toMatch(/waking up/i);
    await later(3000);
    expect(text()).toMatch(/waking up/i);
    expect(fetched).toHaveBeenCalledTimes(1);
  });

  it("gives up after a minute and offers to try again", async () => {
    fetched.mockImplementation(async () => down());
    const started = await submit();
    await later(61_000);
    expect(text()).not.toMatch(/waking up/i);
    expect(text()).toMatch(/can't be reached\. Try again in a minute/);
    expect(started).not.toHaveBeenCalled();
    const tries = fetched.mock.calls.length;
    await later(10_000);
    expect(fetched).toHaveBeenCalledTimes(tries);
  });

  it("gives up on a request that never answers", async () => {
    fetched.mockImplementation(
      (_url, init) =>
        new Promise((_done, fail) => {
          init?.signal?.addEventListener("abort", () => fail(new Error("aborted")));
        }),
    );
    await submit();
    await later(61_000);
    expect(text()).not.toMatch(/waking up/i);
    expect(text()).toMatch(/can't be reached/);
    expect(screen.getByRole("button", { name: /check rent/i }).hasAttribute("disabled")).toBe(false);
  });

  it("does none of this in local mode", async () => {
    fetched.mockImplementation(async () => down());
    await submit(false);
    await later(10_000);
    expect(fetched).toHaveBeenCalledTimes(1);
    expect(text()).not.toMatch(/waking up/i);
    expect(text()).toMatch(/Check that it is running/);
  });
});

describe("reading a check while the demo wakes", () => {
  it("waits and then shows it", async () => {
    fetched.mockResolvedValueOnce(down());
    fetched.mockImplementation(async () =>
      Response.json({ status: "insufficient_data", missing: [] }),
    );
    render(
      <PublicMode value>
        <RunView runId={ID} onDone={() => {}} />
      </PublicMode>,
    );
    await later(0);
    expect(text()).toMatch(/waking up/i);
    await later(2000);
    expect(text()).toMatch(/Not enough data/);
    expect(text()).not.toMatch(/waking up/i);
  });
});

describe("reading a check that never wakes", () => {
  it("gives up after a minute and offers to try again", async () => {
    fetched.mockImplementation(async () => down());
    render(
      <PublicMode value>
        <RunView runId={ID} onDone={() => {}} />
      </PublicMode>,
    );
    await later(61_000);
    expect(text()).toMatch(/can't be reached\. Try again in a minute/);
    expect(screen.getByRole("button", { name: "Try again" })).toBeTruthy();
  });
});

describe("a refused visitor", () => {
  it.each([
    ["RATE_LIMITED", 429],
    ["SERVER_BUSY", 429],
    ["TOO_MANY_REQUESTS", 429],
  ])("is pointed to the recorded examples after %s", async (code, status) => {
    fetched.mockResolvedValueOnce(refused(code, status));
    await submit();
    const link = screen.getByRole("link", { name: /recorded example/i });
    expect(link.getAttribute("href")).toBe("/examples");
  });

  it("is not shown them for another kind of refusal", async () => {
    fetched.mockResolvedValueOnce(refused("DB_UNAVAILABLE", 503));
    await submit();
    expect(screen.queryByRole("link", { name: /recorded example/i })).toBeNull();
  });

  it("is not shown them in local mode", async () => {
    fetched.mockResolvedValueOnce(refused("RATE_LIMITED", 429));
    await submit(false);
    expect(screen.queryByRole("link", { name: /recorded example/i })).toBeNull();
  });
});

// Fly answers for a machine it cannot start with a page of its own, not with our JSON.
const hostError = (status: number) =>
  new Response("<html>could not start</html>", { status, headers: { "content-type": "text/html" } });
const example = () => screen.queryByRole("region", { name: /recorded example/i });

describe("a machine that cannot start", () => {
  it.each([502, 503, 504])("is waited for on the host's own %s", async (status) => {
    fetched.mockImplementation(async () => hostError(status));
    await submit();
    expect(text()).toMatch(/waking up/i);
    expect(example()).toBeNull();
    await later(61_000);
    expect(text()).not.toMatch(/waking up/i);
    expect(text()).toMatch(/can't be reached/);
    // in the page already: a link would need the machine that did not answer
    expect(example()?.textContent).toMatch(/This is a recording, not a live check/);
    expect(example()?.textContent).toMatch(/invented/);
  });

  it("shows the example when a check cannot be read either", async () => {
    fetched.mockImplementation(async () => hostError(503));
    render(
      <PublicMode value>
        <RunView runId={ID} onDone={() => {}} />
      </PublicMode>,
    );
    await later(61_000);
    expect(example()).toBeTruthy();
    expect(screen.getByRole("button", { name: "Try again" })).toBeTruthy();
  });

  it("shows the example when the machine stops in the middle of a run", async () => {
    fetched.mockResolvedValueOnce(Response.json({ status: "running", missing: [] }));
    fetched.mockImplementation(async () => hostError(503));
    render(
      <PublicMode value>
        <RunView runId={ID} onDone={() => {}} />
      </PublicMode>,
    );
    await later(70_000);
    expect(text()).toMatch(/can't be reached/);
    expect(example()).toBeTruthy();
  });

  it("does not put invented figures beside the reader's own draft", async () => {
    fetched.mockResolvedValueOnce(
      Response.json({ status: "awaiting_approval", draft: "Your draft", draft_version: 1 }),
    );
    fetched.mockImplementation(async () => hostError(503));
    render(
      <PublicMode value>
        <RunView runId={ID} onDone={() => {}} />
      </PublicMode>,
    );
    await later(0);
    fireEvent.click(screen.getByRole("button", { name: /approve/i }));
    await later(61_000);
    expect(text()).toMatch(/Your draft/);
    expect(example()).toBeNull();
  });

  it("shows nothing of it in local mode", async () => {
    fetched.mockImplementation(async () => down());
    await submit(false);
    await later(61_000);
    expect(example()).toBeNull();
  });
});
