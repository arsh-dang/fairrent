// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, it } from "vitest";

import { ProgressView } from "@/components/ProgressView";
import type { Progress } from "@/lib/run";

afterEach(cleanup);

const RANGE = {
  label: "Typical range",
  text: "Asking $900 is above the typical range of $625 to $850; the median is $740.",
  low: "$625",
  high: "$850",
  median: "$740",
  asking: "$900",
  low_at: 8,
  high_at: 76.7,
  median_at: 43.1,
  asking_at: 92,
};
const BASE: Progress = {
  status: "running",
  step: null,
  subject: null,
  asking: null,
  records: null,
  widening: null,
  range: null,
  rewriting: false,
  checks: null,
};
const show = (over: Partial<Progress>) => render(<ProgressView progress={{ ...BASE, ...over }} />);
const steps = () => screen.getByRole("list", { name: "Progress" });
const current = () => steps().querySelector("[aria-current='step']")?.textContent;

it("marks no step done or current before an event names one", () => {
  render(<ProgressView progress={null} />);
  expect(steps().querySelectorAll("li")).toHaveLength(5);
  expect(current()).toBeUndefined();
  expect(steps().textContent).not.toContain("Done");
});

it("shows the home and the asking rent only once the run has read them", () => {
  show({ step: "gather_data", subject: "2-bedroom unit", asking: "$900" });
  expect(screen.getByText("2-bedroom unit · $900 a week")).toBeTruthy();
  expect(current()).toContain("Gathering lease records");
});

it.each([
  [null, []],
  ["areas", ["Widening to nearby areas"]],
  ["months", ["Looking back further"]],
] as const)("says how the search widened (%s) only when it did", (widening, said) => {
  show({ step: "gather_data", widening });
  const tags = ["Widening to nearby areas", "Looking back further"];
  expect(tags.filter((tag) => screen.queryByText(tag))).toEqual(said);
});

// the figures are known when the next step starts, so that is where a real run shows them
it("shows no figure and no axis while gathering, even on a wider second search", () => {
  const { container } = show({ step: "gather_data", records: 16, widening: "months" });
  expect(screen.queryByText(/^\d+ lease records?/)).toBeNull();
  expect(container.querySelector("svg text")).toBeNull();
});

it("shows the count while checking, before there is any range", () => {
  show({ step: "check_results", records: 179 });
  expect(screen.getByText("179 lease records")).toBeTruthy();
  expect(screen.queryByText("Typical range")).toBeNull();
});

it("shows the count and range while the draft is written", () => {
  show({ step: "draft_report", records: 179, range: RANGE });
  expect(screen.getByText("179 lease records")).toBeTruthy();
  expect(screen.getByText("Not a report yet")).toBeTruthy();
  expect(screen.getByText(RANGE.text)).toBeTruthy();
});

it("says when the figures are of several areas together", () => {
  show({ step: "draft_report", records: 24, widening: "areas" });
  expect(screen.getByText("24 lease records, nearby areas included")).toBeTruthy();
});

it("draws no range and no label when there is none to draw", () => {
  show({ step: "draft_report" });
  expect(screen.queryByText("Typical range")).toBeNull();
  expect(screen.queryByText("Not a report yet")).toBeNull();
});

it("says a draft is being written again without saying why", () => {
  show({ step: "draft_report", rewriting: true });
  expect(screen.getByText("Writing it again: a check did not pass.")).toBeTruthy();
});

it.each([
  [null, []],
  [{ figures: true, verdict: true, points: true }, ["figures", "verdict", "points"]],
  [{ figures: true, verdict: false, points: false }, ["figures"]],
] as const)("ticks only the checks that ran (%o)", (checks, ran) => {
  show({ step: "human_approval", status: "awaiting_approval", checks });
  const said = {
    figures: "Figures come from the data",
    verdict: "Verdict matches the calculation",
    points: "No figures in negotiation points",
  };
  expect(Object.entries(said).filter(([, text]) => screen.queryByText(text)).map(([k]) => k)).toEqual(ran);
});
