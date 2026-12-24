// @vitest-environment jsdom
// A second tab while a check runs (AC-142), and the public wait with no model (AC-143).
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ProgressView, progressWords } from "@/components/ProgressView";
import { PublicMode } from "@/components/PublicMode";
import { RentCheckForm } from "@/components/RentCheckForm";
import type { Progress } from "@/lib/run";

const ID = "3b1f0c2a-8a1e-4a47-9a3e-0f6c1f2b7d10";
const fetched = vi.fn<(url: string, init?: RequestInit) => Promise<Response>>();

beforeEach(() => void vi.stubGlobal("fetch", fetched));
afterEach(() => {
  cleanup();
  fetched.mockReset();
  vi.unstubAllGlobals();
});

const busy = (extra: object) =>
  Response.json(
    { error: { code: "RUN_ACTIVE", ...extra } },
    { status: 429, headers: { "retry-after": "10" } },
  );

async function submit() {
  const started = vi.fn();
  render(
    <PublicMode value>
      <RentCheckForm onStarted={started} />
    </PublicMode>,
  );
  const fill = (name: RegExp, value: string) =>
    fireEvent.change(screen.getByLabelText(name), { target: { value } });
  fill(/area/i, "2300");
  fill(/bedrooms/i, "2");
  fill(/type/i, "unit");
  fill(/rent/i, "650");
  fireEvent.click(screen.getByRole("button", { name: /check rent/i }));
  await waitFor(() => expect(screen.queryAllByText(/running/i).length).toBeGreaterThan(0));
  return started;
}

describe("a check already running", () => {
  it("is offered to the visitor who started it, with no code", async () => {
    fetched.mockResolvedValueOnce(busy({ run_id: ID }));
    const started = await submit();
    expect(document.body.textContent).toContain("You already have a check running");
    expect(document.body.textContent).not.toMatch(/RUN_ACTIVE|Code:/);
    expect(started).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "View" }));
    expect(started).toHaveBeenCalledWith(ID);
  });

  it.each([{}, { run_id: "../elsewhere" }])("is not offered without a run of one's own (%o)", async (extra) => {
    fetched.mockResolvedValueOnce(busy(extra));
    await submit();
    expect(screen.queryByRole("button", { name: "View" })).toBeNull();
    expect(document.body.textContent).toContain("A check from your network is still running");
    expect(document.body.textContent).not.toMatch(/RUN_ACTIVE|Code:/);
  });
});

const at = (step: string, more: Partial<Progress> = {}) =>
  ({
    status: "running",
    step,
    subject: null,
    asking: null,
    records: null,
    widening: null,
    range: null,
    rewriting: null,
    checks: null,
    ...more,
  }) as Progress;
const CHECKS = { figures: true, verdict: true, points: true };
const show = (progress: Progress, isPublic: boolean) =>
  render(
    <PublicMode value={isPublic}>
      <ProgressView progress={progress} />
    </PublicMode>,
  );

describe("the wait with no model", () => {
  it("prepares a report rather than writing and checking a draft", () => {
    show(at("draft_report"), true);
    expect(document.body.textContent).toContain("Preparing your report");
    expect(document.body.textContent).not.toMatch(/Writing the draft|Then checking it/);
    expect(progressWords(at("draft_report"), true)).toBe("Now: Preparing your report.");
  });

  it("shows no draft-check ticks", () => {
    show(at("human_approval", { checks: CHECKS }), true);
    expect(screen.queryByRole("list", { name: "Checks on the draft" })).toBeNull();
    expect(document.body.textContent).not.toContain("negotiation points");
  });

  it("says nothing about writing it again", () => {
    show(at("draft_report", { rewriting: true }), true);
    expect(document.body.textContent).not.toMatch(/writing it again/i);
  });

  it("is unchanged in local mode", () => {
    show(at("human_approval", { checks: CHECKS }), false);
    expect(screen.getByRole("list", { name: "Checks on the draft" })).toBeTruthy();
    expect(document.body.textContent).toContain("Writing the draft");
  });
});
