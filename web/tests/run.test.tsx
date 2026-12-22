// @vitest-environment jsdom
import { cleanup, fireEvent, render, renderHook, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { RunView } from "@/components/RunView";
import { watchSteps } from "@/lib/run";
import { useRun } from "@/lib/useRun";

const ID = "6f1c2f0e-8a57-4b8e-9b0c-2c2f4b1f7a11";
const view = {
  subject: "2-bedroom unit, postcode 2300",
  asking: "$520",
  basis: "record",
  basis_label: "individual bond lodgements",
  records: "42",
  median: "$500",
  gap: "$20 (4.0%) above the median",
  verdict: "above",
  verdict_text: "The asking rent is above the middle half of recent records.",
  percentile: "82",
  fair_range: "$460 to $510",
  nearby_cheaper: [
    { area: "2304", median: "$450", cheaper_by: "$50" },
    { area: "2291", median: "$470", cheaper_by: "$30" },
  ],
  nearby_compared: true,
  sections: [{ title: "What this means", lines: ["<img src=x> stays text."] }],
  caveats: ["Bond data lags the market."],
  sources: ["Source one, exactly.", "Source two, exactly."],
};
const run = (over: object = {}) => ({
  run_id: ID,
  status: "awaiting_approval",
  reason_code: null,
  missing: [],
  draft: "Plain draft.",
  view,
  report: null,
  approval_stamp: null,
  ...over,
});
const refused = (status: number, code: string) => Response.json({ error: { code } }, { status });
const stream = (...events: object[]) =>
  new Response(events.map((event) => `: heartbeat\n\ndata: ${JSON.stringify(event)}\n\n`).join(""), {
    headers: { "content-type": "text/event-stream" },
  });

let reads: (() => Response)[];
let events: () => Response | Promise<Response>;
let send: ReturnType<typeof vi.fn<typeof fetch>>;
beforeEach(() => {
  reads = [() => Response.json(run())];
  events = () => stream({ status: "awaiting_approval", step: "human_approval" });
  send = vi.fn<typeof fetch>(async (url) => {
    if (String(url).endsWith("/events")) return events();
    return (reads.length > 1 ? reads.shift()! : reads[0]!)();
  });
  vi.stubGlobal("fetch", send);
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});
const show = (onDone = () => {}) => render(<RunView runId={ID} onDone={onDone} pollMs={5} />);

// narrow, unless a test says otherwise: from two columns the verdict is in the panel too
const columns = (two: boolean) =>
  vi.spyOn(window, "matchMedia").mockImplementation(
    () => ({ matches: two, addEventListener() {}, removeEventListener() {} }) as unknown as MediaQueryList,
  );
beforeEach(() => void columns(false));

it("puts the verdict, asking rent and median beside the report from two columns", async () => {
  columns(true);
  reads = [() => Response.json(run())];
  show();
  const panel = await screen.findByRole("complementary", { name: "Verdict and decision" });
  await waitFor(() => expect(within(panel).getByText("Above typical")).toBeTruthy());
  expect(within(panel).getByText("$520")).toBeTruthy();
  expect(within(panel).getByText("Median $500")).toBeTruthy();
  expect(within(panel).getByRole("button", { name: "Approve" })).toBeTruthy();
});

it("shows the steps in a polite live region while the run works, then the draft", async () => {
  reads = [() => Response.json(run({ status: "running", view: null })), () => Response.json(run())];
  let close = () => {};
  events = () =>
    new Response(
      new ReadableStream({
        start(controller) {
          const data = JSON.stringify({ status: "running", step: "draft_report" });
          controller.enqueue(new TextEncoder().encode(`data: ${data}\n\n`));
          close = () => controller.close();
        },
      }),
      { headers: { "content-type": "text/event-stream" } },
    );
  const { container } = show();
  const current = await waitFor(() => {
    const found = container.querySelector("[aria-current='step']");
    expect(found?.textContent).toContain("Writing the draft");
    return found!;
  });
  // one region, and it says the step's words
  expect(screen.getByRole("status").textContent).toContain("Writing the draft");
  expect(container.querySelectorAll("[aria-live], [role='status']")).toHaveLength(1);
  expect(current.closest("ol")!.textContent).toMatch(/Waiting.*Ready for your review/);
  expect(current.closest("ol")!.textContent).toMatch(/Done.*Gathering lease records/);
  expect(send.mock.calls.map(([url]) => url)).toEqual([
    `/api/runs/${ID}`,
    `/api/runs/${ID}/events`,
  ]);
  close();
  await screen.findByText("2-bedroom unit, postcode 2300");
});

it("draws the view as text, in the order given, with every source line", async () => {
  const { container } = show();
  await screen.findByText(view.subject);
  for (const text of ["$520", view.verdict_text, "$500", "42", "82", view.fair_range]) {
    expect(screen.getByText(text, { exact: false })).toBeTruthy();
  }
  expect(screen.getByText(view.basis_label, { exact: false })).toBeTruthy();
  const rows = within(screen.getByRole("list", { name: "Cheaper areas nearby" })).getAllByRole(
    "listitem",
  );
  expect(rows.map((row) => row.textContent!.slice(0, 4))).toEqual(["2304", "2291"]);
  expect(screen.getByText("<img src=x> stays text.")).toBeTruthy();
  expect(container.querySelector("img")).toBeNull();
  for (const line of [...view.sources, ...view.caveats]) expect(screen.getByText(line)).toBeTruthy();
});

it.each([
  ["below", "Below typical", "bg-below-surface"],
  ["within", "About typical", "bg-surface-soft"],
  ["above", "Above typical", "bg-above-surface"],
  [null, "No verdict", "bg-surface-soft"],
])("badges a %s verdict with an icon and words", async (verdict, label, surface) => {
  reads = [() => Response.json(run({ view: { ...view, verdict, percentile: null } }))];
  show();
  const badge = await screen.findByText(label);
  expect(badge.className).toContain(surface);
  expect(badge.querySelector("svg[aria-hidden='true']")).not.toBeNull();
  expect(screen.queryByText("Percentile")).toBeNull();
});

it("shows the plain draft when there is no view", async () => {
  reads = [() => Response.json(run({ view: null, draft: "## Old <b>draft</b>" }))];
  show();
  expect(await screen.findByText("## Old <b>draft</b>")).toBeTruthy();
});

it("shows the approved report with its stamp", async () => {
  reads = [
    () => Response.json(run({ status: "approved", approval_stamp: "Approved by Ada, 22 Dec" })),
  ];
  show();
  expect(await screen.findByText("Approved by Ada, 22 Dec")).toBeTruthy();
});

it.each([
  ["rejected_by_human", null, "Rejected. No report was made"],
  ["expired", "EXPIRED", "Expired without a decision"],
  ["rejected_request", "OUT_OF_SCOPE", "Not something this tool answers"],
  ["needs_clarification", "MISSING_FIELDS", "A few details are missing"],
  ["insufficient_data", "TOO_FEW_RECORDS", "Not enough data to compare"],
  ["error", "DRAFT_FAILED", "Something went wrong"],
])("has its own state for %s", async (status, reason_code, label) => {
  reads = [() => Response.json(run({ status, reason_code, view: null, draft: null }))];
  show();
  expect(await screen.findByText(label)).toBeTruthy();
  if (status === "error") expect(screen.getByText("Code: DRAFT_FAILED")).toBeTruthy();
});

it("asks for a postcode, naming the suburbs that matched", async () => {
  reads = [
    () =>
      Response.json(
        run({
          status: "needs_clarification",
          reason_code: "AMBIGUOUS_AREA",
          missing: ["Hamilton (North)", "Hamilton (South)"],
          view: null,
        }),
      ),
  ];
  show();
  expect((await screen.findAllByText(/Enter the 4-digit postcode/)).length).toBe(2); // said and shown
  expect(screen.getByText("Hamilton (North)", { exact: false })).toBeTruthy();
});

it("says a run it cannot find is no longer available, and lets go of it", async () => {
  reads = [() => refused(404, "NOT_FOUND")];
  const done = vi.fn();
  show(done);
  expect(await screen.findByText(/no longer available/)).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Check another rent" }));
  expect(done).toHaveBeenCalled();
});

it("offers a retry when the run cannot be read", async () => {
  reads = [() => refused(503, "API_DOWN"), () => Response.json(run())];
  show();
  fireEvent.click(await screen.findByRole("button", { name: "Try again" }));
  expect(await screen.findByText(view.subject)).toBeTruthy();
});

it("reads the run again when the stream is refused", async () => {
  const waiting = () => Response.json(run({ status: "running", view: null }));
  reads = [waiting, waiting, () => Response.json(run())];
  events = () => refused(429, "TOO_MANY_STREAMS");
  show();
  expect(await screen.findByText(view.subject)).toBeTruthy();
});

it("stops reading when the view is left", async () => {
  reads = [() => Response.json(run({ status: "running", view: null }))];
  events = () => refused(429, "TOO_MANY_STREAMS");
  const { unmount } = show();
  await waitFor(() => expect(send.mock.calls.length).toBeGreaterThan(2));
  unmount();
  const calls = send.mock.calls.length;
  await new Promise((done) => setTimeout(done, 40));
  expect(send.mock.calls.length).toBe(calls);
});

it("takes focus once, then leaves it where the reader put it", async () => {
  reads = [() => Response.json(run({ status: "running", view: null }))];
  events = () => refused(429, "TOO_MANY_STREAMS");
  show();
  expect(document.activeElement).toBe(screen.getByRole("heading", { level: 1 }));
  const button = screen.getByRole("button", { name: "Check another rent" });
  button.focus();
  await waitFor(() => expect(send.mock.calls.length).toBeGreaterThan(4));
  expect(document.activeElement).toBe(button);
});

it.each(["NOT_FOUND", "API_DOWN"])("says nothing about starting on %s", async (code) => {
  reads = [() => refused(503, code)];
  show();
  await screen.findByRole("alert");
  expect(screen.queryByText(/has started/)).toBeNull();
});

it("shows when to retry a refused read", async () => {
  reads = [
    () =>
      Response.json(
        { error: { code: "SERVER_BUSY" } },
        { status: 429, headers: { "retry-after": "5" } },
      ),
  ];
  show();
  expect(await screen.findByText(/Try again in 5 seconds/)).toBeTruthy();
  expect(screen.getByRole("alert").textContent).toContain("Too many checks");
});

it.each([
  [true, "None found."],
  [false, "We couldn't compare nearby areas fairly this time."],
])("says why there is no cheaper area (compared %s)", async (nearby_compared, words) => {
  reads = [
    () => Response.json(run({ view: { ...view, nearby_cheaper: [], nearby_compared } })),
  ];
  show();
  expect(await screen.findByText(words)).toBeTruthy();
});

it("shows the plain report of an approved run without a view", async () => {
  reads = [() => Response.json(run({ status: "approved", view: null, report: "Final text." }))];
  show();
  expect(await screen.findByText("Final text.")).toBeTruthy();
});

it("puts the report on a card", async () => {
  const { container } = show();
  await screen.findByText(view.subject);
  const card = container.querySelector("article")!;
  for (const name of ["rounded-card", "p-lg", "shadow-raised"]) {
    expect(card.className).toContain(name);
  }
});

it.each([
  ["rejected_by_human", "Start a new check if you still want a report."],
  ["expired", "Run the check again for a fresh draft."],
])("says what to do after %s", async (status, words) => {
  reads = [() => Response.json(run({ status, view: null, draft: null }))];
  show();
  expect(await screen.findByText(words)).toBeTruthy();
});

it("reads the run again when the events answer is not a stream", async () => {
  reads = [() => Response.json(run({ status: "running", view: null })), () => Response.json(run())];
  events = () => Response.json({});
  show();
  expect(await screen.findByText(view.subject)).toBeTruthy();
});

it.each([
  ["unreadable data", "data: {not json\n\n"],
  ["null data", "data: null\n\n"],
  ["an event with no end", "data: " + "x".repeat(5000)],
])("cancels a stream carrying %s", async (_name, chunk) => {
  const cancel = vi.fn();
  events = () =>
    new Response(
      new ReadableStream({
        start: (controller) => controller.enqueue(new TextEncoder().encode(chunk)),
        cancel,
      }),
      { headers: { "content-type": "text/event-stream" } },
    );
  await watchSteps(ID, (progress) => void progress.step, new AbortController().signal);
  expect(cancel).toHaveBeenCalled();
});

it.each([
  ["error", "DRAFT_FAILED", "Something went wrong"],
  ["expired", "EXPIRED", "Expired without a decision"],
])("announces how a run ended (%s)", async (status, reason_code, label) => {
  reads = [() => Response.json(run({ status, reason_code, view: null, draft: null }))];
  show();
  await screen.findByText(label);
  expect(screen.getByRole("status").textContent).toContain(label);
});

it.each([null, "a_step_we_do_not_know"])("claims no step when it knows none (%s)", async (step) => {
  reads = [() => Response.json(run({ status: "running", view: null }))];
  events = () => stream({ status: "running", step });
  const { container } = show();
  await waitFor(() => expect(send.mock.calls.length).toBeGreaterThan(2));
  expect(container.querySelector("[aria-current]")).toBeNull();
  expect(screen.getByRole("status").textContent).toBe("Your check has started.");
});

it.each(["rejected_request", "insufficient_data", "error"])(
  "says what to do next after %s",
  async (status) => {
    reads = [() => Response.json(run({ status, reason_code: "NO_ROWS", view: null }))];
    show();
    expect(await screen.findByText(/Use "Check another rent"/)).toBeTruthy();
  },
);

it.each([
  ["MODEL_QUOTA", "Daily model limit reached"],
  ["MODEL_RATE_LIMITED", "Too many checks"],
])("shows a run that hit %s as a limit, not a failure", async (reason_code, label) => {
  reads = [() => Response.json(run({ status: "error", reason_code, view: null }))];
  show();
  expect((await screen.findAllByText(label, { exact: false })).length).toBeGreaterThan(0);
  expect(screen.queryByText("Something went wrong")).toBeNull();
  expect(screen.getByText(`Code: ${reason_code}`)).toBeTruthy();
});

it("names missing details in the form's words", async () => {
  reads = [
    () =>
      Response.json(
        run({
          status: "needs_clarification",
          reason_code: "MISSING_FIELDS",
          missing: ["area_text", "asking_weekly_rent_aud"],
          view: null,
        }),
      ),
  ];
  show();
  expect(await screen.findByText("Area, Weekly rent")).toBeTruthy();
});

it("keeps the focus on the page when a retry removes the button", async () => {
  reads = [() => refused(503, "API_DOWN"), () => Response.json(run())];
  show();
  const button = await screen.findByRole("button", { name: "Try again" });
  button.focus();
  fireEvent.click(button);
  expect(document.activeElement).toBe(screen.getByRole("heading", { level: 1 }));
});

it("closes an open stream when the view is left", async () => {
  reads = [() => Response.json(run({ status: "running", view: null }))];
  const cancel = vi.fn();
  events = () =>
    new Response(new ReadableStream({ cancel }), {
      headers: { "content-type": "text/event-stream" },
    });
  const { unmount } = show();
  await waitFor(() => expect(send.mock.calls.length).toBe(2));
  const signal = send.mock.calls[1]![1]!.signal!;
  unmount();
  expect(signal.aborted).toBe(true);
});

it("leaves no abort listener behind between polls", async () => {
  reads = [() => Response.json(run({ status: "running", view: null }))];
  events = () => refused(429, "TOO_MANY_STREAMS");
  const added = vi.spyOn(AbortSignal.prototype, "addEventListener");
  const removed = vi.spyOn(AbortSignal.prototype, "removeEventListener");
  show();
  await waitFor(() => expect(send.mock.calls.length).toBeGreaterThan(8));
  const aborts = (spy: typeof added) => spy.mock.calls.filter(([type]) => type === "abort").length;
  expect(aborts(added) - aborts(removed)).toBeLessThanOrEqual(1);
  vi.restoreAllMocks();
});

it("shows an unusually low rent as a warning, never as good news", async () => {
  reads = [() => Response.json(run({ view: { ...view, verdict: "unusually_low" } }))];
  show();
  const badge = await screen.findByText("Unusually low");
  expect(badge.className).toContain("bg-above-surface");
  expect(screen.queryByText("Below typical")).toBeNull();
});

it("says the gap once and labels the figures in plain words", async () => {
  reads = [() => Response.json(run({ view }))];
  show();
  await screen.findByText(view.verdict_text);
  expect(screen.queryByText(view.gap)).toBeNull();
  for (const label of ["Recent leases", "Typical range"]) {
    expect(screen.getByText(label)).toBeTruthy();
  }
});

const cheaper = { area: "2303", median: "$588", cheaper_by: "$152" };
const withNearby = (over: object) =>
  run({ view: { ...view, nearby_cheaper: [cheaper], nearby_baseline: "2300", ...over } });

it("says what a nearby area is cheaper than", async () => {
  reads = [() => Response.json(withNearby({ verdict: "above" }))];
  show();
  expect(await screen.findByText("median $588, $152 below 2300's median")).toBeTruthy();
});

it("hides cheaper areas when the view says so", async () => {
  reads = [() => Response.json(withNearby({ verdict: "below", nearby_shown: false }))];
  show();
  await screen.findByText("Keep in mind");
  expect(screen.queryByText("Cheaper areas nearby")).toBeNull();
});

it("uses tabular figures on figures only: they widen hyphens in words", async () => {
  reads = [() => Response.json(withNearby({ verdict: "above" }))];
  const { container } = show();
  await screen.findByText("Keep in mind");
  expect(container.querySelector("article")!.className).not.toContain("tabular-nums");
  for (const figure of container.querySelectorAll("dd")) {
    expect(figure.className).toContain("tabular-nums");
  }
});

it.each([
  ["Victoria", "Victoria isn't covered yet. This version covers New South Wales."],
  [null, "That area isn't covered yet. This version covers New South Wales."],
])("shows one message for an uncovered area (%s)", async (uncovered_state, message) => {
  const over = { status: "rejected_request", reason_code: "OUT_OF_COVERAGE", view: null };
  reads = [() => Response.json(run({ ...over, uncovered_state, draft: null }))];
  show();
  await waitFor(() => expect(screen.getByRole("status").textContent).toBe(message));
  expect(screen.getByRole("status").className).toContain("sr-only");
  expect(screen.getAllByText(message)).toHaveLength(2); // one seen, one read out
  expect(screen.queryByText(/Not something this tool answers/)).toBeNull();
  expect(screen.queryByText(/try again or change the details/)).toBeNull();
});

it("drops the last run's progress once the run has stopped", async () => {
  let reads = 0;
  const states = ["running", "awaiting_approval"];
  events = () =>
    reads > 1
      ? refused(429, "TOO_MANY_STREAMS")
      : stream({ status: "awaiting_approval", step: "human_approval", checks: { figures: true, verdict: true, points: true } });
  const { result, unmount } = renderHook(() => useRun(ID, 5));
  send.mockImplementation(async (url) =>
    String(url).endsWith("/events")
      ? events()
      : Response.json({ status: states[reads++] ?? "awaiting_approval", missing: [] }),
  );
  await waitFor(() => expect(result.current.run?.status).toBe("awaiting_approval"));
  expect(result.current.progress).toBeNull();
  unmount();
});
