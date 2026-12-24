// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { AskScreen } from "@/components/AskScreen";
import { keepRunId } from "@/lib/runId";

const RUN = "6f1c2f0e-8a57-4b8e-9b0c-2c2f4b1f7a11";
const accepted = () => Response.json({ run_id: RUN, status: "running" }, { status: 202 });
const refused = (status: number, code: string, extra: object = {}, headers = {}) =>
  Response.json({ error: { code, ...extra } }, { status, headers });

let send: ReturnType<typeof vi.fn<typeof fetch>>;
beforeEach(() => {
  send = vi.fn<typeof fetch>(async () => accepted());
  vi.stubGlobal("fetch", send);
});
afterEach(() => {
  cleanup();
  keepRunId(null);
  window.sessionStorage.clear();
  vi.unstubAllGlobals();
});

const field = (label: string) => screen.getByLabelText<HTMLInputElement>(label);
const type = (label: string, value: string) =>
  fireEvent.change(field(label), { target: { value } });
// the form's own button: the call to action further down shares its words
const sendButton = () =>
  within(document.getElementById("check")!).getByRole<HTMLButtonElement>("button", { name: "Check rent" });
const submit = () => fireEvent.click(sendButton());
function fill(area = "2300") {
  type("Area", area);
  type("Bedrooms", "0");
  type("Type", "unit");
  type("Weekly rent", "520");
}
const posts = () => send.mock.calls.filter(([, init]) => init?.method === "POST").length;
const sent = (call: number) => {
  const [url, init] = send.mock.calls[call]!;
  const headers = new Headers(init!.headers);
  return { url, body: JSON.parse(String(init!.body)), key: headers.get("idempotency-key") };
};

it("posts the four values, marked synthetic, under a fresh key and no URL text", async () => {
  render(<AskScreen />);
  fill("  Newcastle East ");
  submit();
  await screen.findByRole("status");
  expect(sent(0).url).toBe("/api/runs");
  expect(sent(0).body).toEqual({
    request: {
      area_text: "Newcastle East",
      bedrooms: 0,
      dwelling_type: "unit",
      asking_weekly_rent_aud: 520,
    },
    synthetic: true,
  });
  expect(sent(0).key).toMatch(/^[0-9a-f-]{36}$/);
  expect(window.location.href).not.toMatch(/Newcastle|520/);
  expect(window.localStorage.length).toBe(0);
});

it("gives a native submit nothing to send", () => {
  const { container } = render(<AskScreen />);
  const form = container.querySelector("form")!;
  expect(form.getAttribute("method")).toBe("post");
  expect(container.querySelector("[name], [style]")).toBeNull();
});

it("shows every problem in words, linked to its field, and focuses the first", () => {
  render(<AskScreen />);
  submit();
  for (const label of ["Area", "Bedrooms", "Type", "Weekly rent"]) {
    expect(field(label).getAttribute("aria-invalid")).toBe("true");
    const id = field(label).getAttribute("aria-describedby")!.split(" ").at(-1)!; // the error
    expect(document.getElementById(id)!.textContent).not.toBe("");
  }
  expect(document.activeElement).toBe(field("Area"));
  expect(send).not.toHaveBeenCalled();
});

it.each([
  ["Area", "a<b>"],
  ["Area", "()"],
  ["Weekly rent", "49"],
  ["Weekly rent", "5001"],
  ["Weekly rent", "520.5"],
  ["Weekly rent", "1e3"],
])("refuses %s %s without sending it", (label, value) => {
  render(<AskScreen />);
  fill();
  type(label, value);
  submit();
  expect(field(label).getAttribute("aria-invalid")).toBe("true");
  expect(document.activeElement).toBe(field(label));
  expect(send).not.toHaveBeenCalled();
});

it("keeps the key while the same values are retried, and changes it with a value", async () => {
  send.mockImplementation(async () => {
    throw new TypeError("offline");
  });
  render(<AskScreen />);
  fill();
  for (const rent of ["520", "520", "530"]) {
    type("Weekly rent", rent);
    submit();
    const calls = send.mock.calls.length;
    await waitFor(() => expect(screen.getByRole("alert").textContent).toContain("can't be reached"));
    await waitFor(() => expect(send.mock.calls.length).toBe(calls));
    await waitFor(() =>
      expect(sendButton().disabled).toBe(false),
    );
  }
  expect(sent(1).key).toBe(sent(0).key);
  expect(sent(2).key).not.toBe(sent(0).key);
});

it("sends once while a request is in flight", async () => {
  let release: (answer: Response) => void = () => {};
  send.mockImplementation(() => new Promise<Response>((done) => (release = done)));
  const { container } = render(<AskScreen />);
  fill();
  submit();
  fireEvent.submit(container.querySelector("form")!);
  expect(sendButton().disabled).toBe(true);
  expect(send).toHaveBeenCalledTimes(1);
  release(accepted());
  await screen.findByRole("status");
});

it.each([
  [refused(429, "RATE_LIMITED", {}, { "retry-after": "601" }), "Try again in 11 minutes"],
  [refused(429, "SERVER_BUSY", {}, { "retry-after": "5" }), "Try again in 5 seconds"],
  [refused(429, "SPEND_LIMIT", {}, { "retry-after": "7200" }), "Try again in 2 hours"],
  [refused(503, "MODEL_QUOTA"), "AI model limit is used up"],
  [refused(503, "API_DOWN"), "can't be reached"],
  [refused(503, "DB_UNAVAILABLE"), "data service is unavailable"],
  [refused(500, "INTERNAL"), "could not be started"],
  [new Response("<html>", { status: 502 }), "could not be started"],
])("says why a run was not started (%#)", async (answer, words) => {
  send.mockImplementation(async () => answer.clone());
  render(<AskScreen />);
  fill();
  submit();
  const alert = await screen.findByRole("alert");
  expect(alert.textContent).toContain(words);
  expect(alert.textContent).toMatch(/Code: [A-Z_]+/);
  expect(field("Weekly rent").value).toBe("520");
});

it("puts a field the server refuses back on that field", async () => {
  send.mockImplementation(async () => refused(422, "INVALID", { fields: ["area_text"] }));
  render(<AskScreen />);
  fill();
  submit();
  await waitFor(() => expect(field("Area").getAttribute("aria-invalid")).toBe("true"));
  expect(document.activeElement).toBe(field("Area"));
});

it("drops a field's error as soon as its value changes", () => {
  render(<AskScreen />);
  submit();
  type("Area", "2300");
  expect(field("Area").hasAttribute("aria-invalid")).toBe(false);
  expect(screen.queryByText(/^Area: enter/)).toBeNull();
  expect(field("Weekly rent").getAttribute("aria-invalid")).toBe("true");
});

it("accepts the bounds themselves and an area of 80 characters, not 81", async () => {
  for (const [rent, area] of [
    ["50", "a".repeat(80)],
    ["5000", "2300"],
  ] as const) {
    render(<AskScreen />);
    fill(area);
    type("Weekly rent", rent);
    submit();
    await screen.findByRole("status");
    cleanup();
    keepRunId(null);
  }
  expect(posts()).toBe(2);
  render(<AskScreen />);
  expect(field("Area").hasAttribute("maxlength")).toBe(false); // never cut without saying
  fill("a".repeat(81));
  submit();
  expect(field("Area").getAttribute("aria-invalid")).toBe("true");
  expect(posts()).toBe(2);
});

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

it("keeps the run id, a UUID and nothing else, across a reload", async () => {
  render(<AskScreen />);
  fill("Newcastle East");
  submit();
  await screen.findByRole("status");
  expect(window.sessionStorage.length).toBe(1);
  const kept = window.sessionStorage.getItem(window.sessionStorage.key(0)!)!;
  expect(kept).toBe(RUN);
  expect(kept).toMatch(UUID);
  expect(window.localStorage.length).toBe(0);
  cleanup();
  render(<AskScreen />); // a reload
  await screen.findByText(/has started/);
  fireEvent.click(screen.getByRole("button", { name: "Check another rent" }));
  expect(window.sessionStorage.length).toBe(0);
  expect(field("Area").value).toBe("");
});

it("ignores a stored value that is not a run id, and an id that is not one", async () => {
  window.sessionStorage.setItem("fairrent.run", "<img src=x>");
  render(<AskScreen />);
  expect(field("Area")).toBeTruthy();
  send.mockImplementation(async () => Response.json({ run_id: "Newcastle" }, { status: 202 }));
  fill();
  submit();
  expect((await screen.findByRole("alert")).textContent).toContain("could not be started");
  expect(window.sessionStorage.getItem("fairrent.run")).not.toBe("Newcastle");
});

it.each([
  ["RATE_LIMITED", "Too many checks", "bg-surface-soft"],
  ["SERVER_BUSY", "Too many checks", "bg-surface-soft"],
  ["MODEL_QUOTA", "Daily model limit reached", "bg-surface-soft"],
  ["SPEND_LIMIT", "Daily model limit reached", "bg-surface-soft"],
  ["API_DOWN", "The service is not reachable", "bg-error-surface"],
  ["INTERNAL", "Something went wrong", "bg-error-surface"],
])("shows %s as its own state, with an icon and a label", async (code, label, surface) => {
  send.mockImplementation(async () => refused(503, code));
  render(<AskScreen />);
  fill();
  submit();
  const alert = await screen.findByRole("alert");
  expect(alert.textContent).toContain(label);
  expect(alert.className).toContain(surface);
  expect(alert.querySelector("svg[aria-hidden='true']")).not.toBeNull();
});

it("does not ask for marked values when the server names no field", async () => {
  send.mockImplementation(async () => refused(422, "INVALID", { fields: ["body"] }));
  render(<AskScreen />);
  fill();
  submit();
  expect((await screen.findByRole("alert")).textContent).toContain("could not be started");
});

it("announces that the check is starting, with a skeleton", () => {
  send.mockImplementation(() => new Promise<Response>(() => {}));
  const { container } = render(<AskScreen />);
  fill();
  submit();
  const live = container.querySelector("[aria-live='polite']")!;
  expect(live.textContent).toContain("Starting the check");
  expect(live.querySelector("[aria-hidden='true'].bg-surface-soft")).not.toBeNull();
});

it("keeps hints readable and the segment label and tint right on focus", () => {
  render(<AskScreen />);
  for (const label of ["Area", "Weekly rent"]) {
    expect(field(label).className).toContain("placeholder:text-ink-muted");
    const segment = field(label).closest(".group")!;
    expect(segment.className).toContain("focus-within:hover:bg-selected-tint");
    expect(segment.querySelector("label")!.className).toContain("group-focus-within:text-ink");
  }
});

it("still moves on when the browser lets storage be read but not written", async () => {
  vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
    throw new DOMException("full", "QuotaExceededError");
  });
  render(<AskScreen />);
  fill();
  submit();
  await screen.findByText(/has started/);
  vi.restoreAllMocks();
});

it("shows the three tools under the hood", () => {
  render(<AskScreen />);
  const region = screen.getByRole("region", { name: "Under the hood" });
  expect(region.querySelectorAll("li")).toHaveLength(3);
});

it("fills the form from the example, sending nothing and putting nothing in the URL", () => {
  render(<AskScreen />);
  fireEvent.click(screen.getByRole("button", { name: /^Try: / }));
  expect(
    ["Area", "Bedrooms", "Type", "Weekly rent"].map((label) => field(label).value),
  ).toEqual(["2300", "2", "unit", "650"]);
  expect(posts()).toBe(0);
  expect(window.location.href).not.toMatch(/2300|650/);
});

it("shows the rent's units beside the field and describes the field with them", () => {
  render(<AskScreen />);
  const rent = field("Weekly rent");
  const described = rent.getAttribute("aria-describedby")!.split(" ");
  expect(described.map((id) => document.getElementById(id)!.textContent)).toContain(
    "in dollars per week",
  );
  expect(screen.getByText("$")).toBeTruthy();
  expect(screen.getByText("/week")).toBeTruthy();
});
