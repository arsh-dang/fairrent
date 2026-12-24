// @vitest-environment jsdom
// What a public visitor reads (SPEC 15, AC-129, AC-134).
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import About from "@/app/about/page";
import Examples from "@/app/examples/page";
import Privacy from "@/app/privacy/page";
import { UnderTheHood } from "@/components/UnderTheHood";
import { ProofStrip } from "@/components/ProofStrip";
import { PublicMode } from "@/components/PublicMode";
import { ReviewControls } from "@/components/ReviewControls";
import { SiteFooter } from "@/components/SiteFooter";
import { WhatYouGet } from "@/components/WhatYouGet";
import { startRun } from "@/lib/ask";

beforeEach(() => vi.stubEnv("FAIRRENT_MODE", "public"));
afterEach(() => {
  cleanup();
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
});

const REQUEST = { area_text: "2300", bedrooms: 2, dwelling_type: "unit", asking_weekly_rent_aud: 650 };
const text = () => document.body.textContent ?? "";
const open = (node: React.ReactNode) => render(<PublicMode value>{node}</PublicMode>);

const controls = (
  <ReviewControls
    revisionsLeft={0}
    hasPoints={false}
    sending={false}
    refusal={null}
    notes=""
    onNotes={() => {}}
    onDecide={() => {}}
  />
);

describe("the public pages promise only what public mode does", () => {
  it("offers approve and reject, and says nothing about redrafting", () => {
    open(controls);
    expect(screen.getAllByRole("button").map((b) => b.textContent)).toEqual(["Approve", "Reject"]);
    expect(text()).not.toMatch(/redraft|change/i);
  });

  it("has no change requests, negotiation points or live model on the landing page", () => {
    open(
      <>
        <ProofStrip />
        <UnderTheHood />
        <WhatYouGet />
      </>,
    );
    expect(text()).not.toMatch(/ask for changes|negotiation points|talking points|AI model never/i);
    expect(text()).toMatch(/no AI model reads your check/i);
  });

  it("keeps the local words in local mode", () => {
    render(
      <>
        <UnderTheHood />
        <WhatYouGet />
      </>,
    );
    expect(text()).toMatch(/ask for changes/);
    expect(text()).toMatch(/Negotiation points/);
  });

  it("says on About that this demo runs without a model", () => {
    render(<About />);
    expect(text()).toMatch(/This public demo runs the code-only path, with no AI model/);
    expect(text()).not.toMatch(/listen on this computer only/);
  });

  it("links the privacy note and the recorded example", () => {
    open(<SiteFooter />);
    expect(screen.getByRole("link", { name: "Privacy" }).getAttribute("href")).toBe("/privacy");
    expect(screen.getByRole("link", { name: "Recorded example" }).getAttribute("href")).toBe("/examples");
  });
});

describe("the privacy note", () => {
  it("says everything it has to", () => {
    render(<Privacy />);
    for (const said of [
      /suburb or postcode, bedrooms, type of home and weekly rent/i,
      /one cookie/i,
      /network address/i,
      /no AI model reads/i,
      /can't be read after 24 hours, then is deleted/i,
      /if the server has gone to sleep, when it next starts/i,
      /don.t enter personal details/i,
      /not (legal or financial )?advice/i,
      /Fly\.io/,
      /Neon/,
      /both in Singapore/,
    ]) {
      expect(text()).toMatch(said);
    }
    expect(text()).not.toMatch(/restore history|recovered/i);
  });

  it("is not a page in local mode, and nor is the example", () => {
    vi.stubEnv("FAIRRENT_MODE", "local");
    expect(() => Privacy()).toThrow();
    expect(() => Examples()).toThrow();
  });
});

describe("the recorded example", () => {
  it("is labelled as recorded and made up, and holds the model's points", () => {
    render(<Examples />);
    expect(text()).toContain("Recorded example");
    expect(text()).toContain("Made-up figures");
    expect(screen.getByRole("heading", { name: "Negotiation points" })).toBeTruthy();
  });
});

describe("starting a check", () => {
  const answer = (error: object, status = 422) =>
    vi.stubGlobal("fetch", vi.fn(async () => Response.json({ error }, { status })));

  it("sends the form and nothing else", async () => {
    const sent = vi.fn<typeof fetch>(async () => Response.json({ run_id: "x" }));
    vi.stubGlobal("fetch", sent);
    await startRun(REQUEST, "k", true);
    expect(JSON.parse(String(sent.mock.calls[0]![1]!.body))).toEqual({ request: REQUEST });
  });

  it.each([
    [{ code: "OUT_OF_COVERAGE", uncovered_state: "Victoria" }, /^Victoria isn't covered yet/],
    [{ code: "OUT_OF_COVERAGE" }, /^That area isn't covered yet/],
    [{ code: "AMBIGUOUS_AREA", candidates: ["Hamilton East", "Hamilton South"] }, /Hamilton East, Hamilton South/],
    [{ code: "INVALID_INPUT" }, /suburb name or a 4-digit postcode/],
  ])("writes the sentence for %o", async (error, said) => {
    answer(error);
    const started = await startRun(REQUEST, "k", true);
    expect("refusal" in started && started.refusal.message).toMatch(said);
    expect("refusal" in started && started.refusal.fields).toEqual(["area_text"]);
  });

  it.each([
    ["RUN_ACTIVE", /from your network is still running/],
    ["TOO_MANY_REQUESTS", /Too many requests/],
  ])("explains %s", async (code, said) => {
    answer({ code }, 429);
    const started = await startRun(REQUEST, "k", true);
    expect("refusal" in started && started.refusal.message).toMatch(said);
  });
});
