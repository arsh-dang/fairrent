// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { RunView } from "@/components/RunView";

const ID = "6f1c2f0e-8a57-4b8e-9b0c-2c2f4b1f7a11";
const run = (over: object = {}) => ({
  run_id: ID,
  status: "awaiting_approval",
  reason_code: null,
  missing: [],
  draft: "First draft.",
  draft_version: 1,
  revisions_left: 2,
  view: null,
  report: null,
  approval_stamp: null,
  ...over,
});
const VIEW = {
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
const answer = (status: number, body: object, headers = {}) => () =>
  Response.json(body, { status, headers });
const refused = (status: number, code: string, headers = {}) =>
  answer(status, { error: { code } }, headers);

let reads: (() => Response)[];
let decision: () => Response | Promise<Response>;
let send: ReturnType<typeof vi.fn<typeof fetch>>;
beforeEach(() => {
  reads = [answer(200, run())];
  decision = answer(200, { run_id: ID, status: "approved" });
  send = vi.fn<typeof fetch>(async (url, init) => {
    if (init?.method === "POST") return decision();
    if (String(url).endsWith("/events")) return Response.json({});
    return (reads.length > 1 ? reads.shift()! : reads[0]!)();
  });
  vi.stubGlobal("fetch", send);
});
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

const show = () => render(<RunView runId={ID} onDone={() => {}} pollMs={5} />);
const button = (name: string) => screen.getByRole<HTMLButtonElement>("button", { name });
const press = (name: string) => fireEvent.click(button(name));
const posts = () => send.mock.calls.filter(([, init]) => init?.method === "POST");
const body = () => JSON.parse(String(posts()[0]![1]!.body));
const ready = async () => {
  show();
  await screen.findByText("First draft.");
};
const writeNotes = (text: string) => {
  press("Request changes");
  fireEvent.change(screen.getByLabelText("What should change?"), { target: { value: text } });
};

it.each([
  ["Approve", "approve", "approved", "The report is approved."],
  ["Reject", "reject", "rejected_by_human", "Rejected. No report was made"],
])("%s sends the version shown and reads the run again", async (name, sent, status, said) => {
  reads = [answer(200, run()), answer(200, run({ status, report: "Final." }))];
  await ready();
  press(name);
  await waitFor(() => expect(screen.getByRole("status").textContent).toContain(said));
  expect(posts()[0]![0]).toBe(`/api/runs/${ID}/decision`);
  expect(body()).toEqual({ decision: sent, draft_version: 1 });
  expect(screen.queryByRole("button", { name: "Approve" })).toBeNull();
});

it("orders the three controls, with reject quiet and not red", async () => {
  await ready();
  expect(button("Approve").className).toContain("bg-primary");
  expect(button("Request changes").className).toContain("border-ink");
  expect(button("Reject").className).not.toMatch(/error|border|bg-primary/);
  for (const name of ["Approve", "Request changes", "Reject"]) {
    expect(button(name).className).toContain("h-control");
  }
  const bar = button("Approve").closest("div[role='group']")!;
  expect(bar.className).toContain("max-md:sticky");
});

it("counts the notes, keeps them whole and refuses blank or long ones", async () => {
  await ready();
  writeNotes("   ");
  expect(document.activeElement).toBe(screen.getByLabelText("What should change?"));
  press("Send changes");
  expect(screen.getByText("Write what should change.")).toBeTruthy();
  const notes = screen.getByLabelText<HTMLTextAreaElement>("What should change?");
  expect(notes.hasAttribute("maxlength")).toBe(false);
  fireEvent.change(notes, { target: { value: "😀".repeat(500) } });
  expect(screen.getByText("500 / 500").className).toContain("text-ink-muted");
  fireEvent.change(notes, { target: { value: "x".repeat(501) } });
  expect(screen.getByText("501 / 500").className).toContain("text-error-ink");
  press("Send changes");
  expect(notes.getAttribute("aria-invalid")).toBe("true");
  expect(posts()).toHaveLength(0);
  press("Cancel");
  expect(document.activeElement).toBe(button("Request changes"));
});

it("sends the notes, then follows the redraft", async () => {
  decision = answer(202, { run_id: ID, status: "running" });
  reads = [
    answer(200, run()),
    answer(200, run({ status: "running" })),
    answer(200, run({ draft: "Second draft.", draft_version: 2, revisions_left: 1 })),
  ];
  await ready();
  writeNotes("Shorter, please.");
  press("Send changes");
  expect(await screen.findByText("Second draft.")).toBeTruthy();
  expect(body()).toEqual({ decision: "revise", draft_version: 1, notes: "Shorter, please." });
  expect(screen.queryByLabelText("What should change?")).toBeNull();
});

it("offers no more changes once none are left", async () => {
  reads = [answer(200, run({ revisions_left: 0 }))];
  await ready();
  expect(screen.queryByRole("button", { name: "Request changes" })).toBeNull();
  expect(screen.getByText("No more changes can be requested.")).toBeTruthy();
});

it("says there is nothing to redraft when the draft has no points", async () => {
  const view = { ...VIEW, sections: [{ title: "What this means", lines: ["It is in line."] }] };
  reads = [answer(200, run({ revisions_left: 0, view }))];
  show();
  expect(await screen.findByText("This report has nothing to redraft.")).toBeTruthy();
  expect(screen.queryByText("No more changes can be requested.")).toBeNull();
});

it("shows the latest draft and why, after a stale one", async () => {
  decision = refused(409, "STALE_DRAFT");
  reads = [answer(200, run()), answer(200, run({ draft: "Newer draft.", draft_version: 2 }))];
  await ready();
  press("Approve");
  expect(await screen.findByText("Newer draft.")).toBeTruthy();
  expect(screen.getByRole("alert").textContent).toContain("changed since you read it");
  // nothing can be decided until the reader asks: a second tap must not approve unread text
  for (const name of ["Approve", "Reject", "Request changes"]) {
    expect(screen.queryByRole("button", { name })).toBeNull();
  }
  decision = answer(200, { run_id: ID, status: "approved" });
  press("Review the new draft");
  press("Approve"); // the second tap of a double tap
  expect(posts()).toHaveLength(1);
  vi.spyOn(Date, "now").mockReturnValue(Date.now() + 1000);
  press("Approve");
  await waitFor(() => expect(posts()).toHaveLength(2));
  expect(JSON.parse(String(posts()[1]![1]!.body)).draft_version).toBe(2);
});

it("keeps the notes through a stale draft", async () => {
  decision = refused(409, "STALE_DRAFT");
  reads = [answer(200, run()), answer(200, run({ draft: "Newer draft.", draft_version: 2 }))];
  await ready();
  writeNotes("Keep me.");
  press("Send changes");
  await screen.findByText("Newer draft.");
  press("Review the new draft");
  press("Request changes");
  expect(screen.getByLabelText<HTMLTextAreaElement>("What should change?").value).toBe("Keep me.");
});

it.each([
  [refused(409, "EXPIRED"), run({ status: "expired" }), "Expired without a decision"],
  [refused(409, "NOT_AWAITING"), run({ status: "approved", report: "F." }), "report is approved"],
  [refused(404, "NOT_FOUND"), run({ status: "expired" }), "Expired without a decision"],
])("shows the run as it now is (%#)", async (refusal, now, said) => {
  decision = refusal;
  reads = [answer(200, run()), answer(200, now)];
  await ready();
  press("Approve");
  await waitFor(() => expect(screen.getByRole("status").textContent).toContain(said));
});

it.each([
  [refused(409, "BUSY"), "still being worked on"],
  [refused(409, "REVISE_LIMIT"), "No more changes"],
  [refused(503, "MODEL_QUOTA"), "AI model limit is used up"],
  [refused(429, "SPEND_LIMIT", { "retry-after": "7200" }), "Try again in 2 hours"],
  [refused(429, "SERVER_BUSY", { "retry-after": "5" }), "Try again in 5 seconds"],
  [refused(503, "API_DOWN"), "may not have been recorded"],
  [refused(503, "DB_UNAVAILABLE"), "may not have been recorded"],
  [refused(500, "INTERNAL"), "may not have been recorded"],
  [refused(422, "INVALID"), "was not recorded"],
])("keeps the draft and notes when a decision is refused (%#)", async (refusal, words) => {
  decision = refusal;
  await ready();
  writeNotes("Keep me.");
  press("Send changes");
  expect((await screen.findByRole("alert")).textContent).toContain(words);
  expect(screen.getByText("First draft.")).toBeTruthy();
  expect(screen.getByLabelText<HTMLTextAreaElement>("What should change?").value).toBe("Keep me.");
});

it("sends one decision while one is in flight", async () => {
  decision = () => new Promise<Response>(() => {});
  await ready();
  button("Approve").focus();
  act(() => {
    button("Approve").click(); // twice before the screen can redraw
    button("Approve").click();
  });
  for (const name of ["Approve", "Request changes", "Reject"]) {
    expect(button(name).getAttribute("aria-disabled")).toBe("true");
    expect(button(name).disabled).toBe(false); // focus stays on the page
    expect(button(name).className).toContain("aria-disabled:");
  }
  press("Reject");
  press("Request changes");
  expect(screen.queryByLabelText("What should change?")).toBeNull();
  expect(document.activeElement).toBe(button("Approve"));
  expect(screen.getByRole("status").textContent).toContain("Sending your decision");
  expect(posts()).toHaveLength(1);
});

it("keeps notes out of URLs and storage", async () => {
  decision = refused(409, "BUSY");
  await ready();
  writeNotes("secret note");
  press("Send changes");
  await screen.findByRole("alert");
  expect(send.mock.calls.every(([url]) => !String(url).includes("secret"))).toBe(true);
  expect(window.sessionStorage.length + window.localStorage.length).toBe(0);
});

it("finds out what happened when the reply is lost", async () => {
  decision = () => {
    throw new TypeError("network");
  };
  reads = [answer(200, run()), answer(200, run({ status: "approved", report: "Final." }))];
  await ready();
  press("Approve");
  await waitFor(() =>
    expect(screen.getByRole("status").textContent).toContain("The report is approved."),
  );
});

it("says the notes go to a model, and links that to the box", async () => {
  await ready();
  press("Request changes");
  const hint = screen.getByText("Sent to a free-tier AI model. No personal details.");
  const notes = screen.getByLabelText("What should change?");
  expect(notes.getAttribute("aria-describedby")!.split(" ")).toContain(hint.id);
});

it("has the error on the page when the box takes focus", async () => {
  await ready();
  press("Request changes");
  const notes = screen.getByLabelText("What should change?");
  let seen = "";
  notes.blur();
  notes.addEventListener("focus", () => {
    seen = notes.getAttribute("aria-describedby") ?? "";
  });
  press("Send changes");
  expect(seen).toContain("revise-error");
  expect(screen.getByRole("alert").textContent).toBe("Write what should change.");
});

it("puts notes the API finds blank back on the field", async () => {
  decision = answer(422, { error: { code: "INVALID", fields: ["notes"] } });
  await ready();
  writeNotes("***");
  press("Send changes");
  const alert = await screen.findByRole("alert");
  expect(alert.textContent).toBe("Write what should change.");
  expect(document.activeElement).toBe(screen.getByLabelText("What should change?"));
});

it("keeps the refusal card outside the bar that sticks", async () => {
  decision = refused(409, "BUSY");
  await ready();
  press("Approve");
  const alert = await screen.findByRole("alert");
  expect(screen.getByRole("group", { name: "Your decision" }).contains(alert)).toBe(false);
});

it("moves focus to the heading and clears sent notes after an accepted revise", async () => {
  decision = answer(202, { run_id: ID, status: "running" });
  reads = [answer(200, run()), answer(200, run({ draft: "Second.", draft_version: 2 }))];
  await ready();
  writeNotes("Shorter.");
  press("Send changes");
  await screen.findByText("Second.");
  expect(document.activeElement).toBe(screen.getByRole("heading", { level: 1 }));
  press("Request changes");
  expect(screen.getByLabelText<HTMLTextAreaElement>("What should change?").value).toBe("");
});

const newer = () => answer(200, run({ draft: "Newer draft.", draft_version: 2 }));
const lost = () => {
  throw new TypeError("network");
};
const noControls = () => {
  for (const name of ["Approve", "Reject", "Request changes"]) {
    expect(screen.queryByRole("button", { name })).toBeNull();
  }
};

it.each([
  ["a lost reply", lost],
  ["a run that had moved on", refused(409, "NOT_AWAITING")],
])("holds the controls when %s brings a newer draft", async (_name, reply) => {
  decision = reply;
  reads = [answer(200, run()), newer()];
  await ready();
  press("Approve");
  await screen.findByText("Newer draft.");
  noControls();
  expect(posts()).toHaveLength(1);
});

it("holds them too when Try again brings the newer draft", async () => {
  decision = lost;
  reads = [answer(200, run()), refused(503, "API_DOWN"), newer()];
  await ready();
  writeNotes("Shorter.");
  press("Send changes");
  fireEvent.click(await screen.findByRole("button", { name: "Try again" }));
  await screen.findByText("Newer draft.");
  noControls();
});

it("drops the blank-notes error once the notes are edited", async () => {
  decision = answer(422, { error: { code: "INVALID", fields: ["notes"] } });
  await ready();
  writeNotes("***");
  press("Send changes");
  await screen.findByRole("alert");
  fireEvent.change(screen.getByLabelText("What should change?"), { target: { value: "Shorter." } });
  expect(screen.queryByRole("alert")).toBeNull();
});

it("says a newer draft arrived, not that the decision may be missing", async () => {
  decision = lost;
  reads = [answer(200, run()), newer()];
  await ready();
  press("Approve");
  await screen.findByText("Newer draft.");
  expect(screen.getByRole("alert").textContent).toContain("newer draft");
  expect(screen.queryByText(/may not have been recorded/)).toBeNull();
});

it("drops the doubt once the run shows what happened, and keeps the focus on the page", async () => {
  decision = lost;
  reads = [answer(200, run()), answer(200, run({ status: "approved", report: "Final." }))];
  await ready();
  button("Approve").focus();
  press("Approve");
  await screen.findByText("Final.");
  expect(screen.queryByRole("alert")).toBeNull();
  expect(document.activeElement).toBe(screen.getByRole("heading", { level: 1 }));
});

it("brings a refusal into view", async () => {
  const into = vi.fn();
  Element.prototype.scrollIntoView = into;
  decision = refused(409, "BUSY");
  await ready();
  press("Approve");
  await screen.findByRole("alert");
  expect(into).toHaveBeenCalled();
});

const kept = (over: object = {}) =>
  answer(200, run({ redraft_error: "NO_RECORDING", revisions_left: 1, ...over }));

it("says the draft is unchanged when the redraft could not run, and lets it be decided", async () => {
  decision = answer(202, { run_id: ID, status: "running" });
  reads = [answer(200, run()), kept()];
  await ready();
  writeNotes("Shorter.");
  press("Send changes");
  await waitFor(() =>
    expect(screen.getByRole("status").textContent).toContain(
      "Your draft is unchanged. This demo can't redraft that note. Try running live.",
    ),
  );
  expect(screen.getByText("First draft.")).toBeTruthy();
  expect(screen.queryByRole("alert")).toBeNull();
  press("Approve");
  await waitFor(() => expect(posts()).toHaveLength(2));
  expect(JSON.parse(String(posts()[1]![1]!.body))).toEqual({
    decision: "approve",
    draft_version: 1,
  });
});

it("gives the other reasons in the usual words, after a reload too", async () => {
  reads = [kept({ redraft_error: "DRAFT_FAILED" })];
  await ready();
  expect(screen.getByRole("status").textContent).toContain(
    "Your draft is unchanged. A report that passes our checks could not be written.",
  );
});

it("keeps what was written when the redraft fails", async () => {
  decision = answer(202, { run_id: ID, status: "running" });
  reads = [answer(200, run()), kept()];
  await ready();
  writeNotes("Shorter.");
  press("Send changes");
  await waitFor(() => expect(screen.getByRole("status").textContent).toContain("unchanged"));
  press("Request changes");
  expect(screen.getByLabelText<HTMLTextAreaElement>("What should change?").value).toBe("Shorter.");
});

it("drops the doubt when the run shows the lost request was tried", async () => {
  decision = () => {
    throw new TypeError("network");
  };
  reads = [answer(200, run()), kept()];
  await ready();
  writeNotes("Shorter.");
  press("Send changes");
  await waitFor(() => expect(screen.getByRole("status").textContent).toContain("unchanged"));
  expect(screen.queryByText(/may not have been recorded/)).toBeNull();
});
