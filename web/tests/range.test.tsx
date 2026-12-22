// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, it } from "vitest";

import { RangeBar } from "@/components/RangeBar";
import { SampleReport } from "@/components/SampleReport";
import sample from "@/lib/sample.json";

afterEach(cleanup);

it("draws the bar from the positions given and says it in words", () => {
  const { container } = render(<RangeBar range={sample.range} verdict="above" />);
  expect(screen.getByText(sample.range.text)).toBeTruthy();
  const svg = container.querySelector("svg")!;
  expect(svg.getAttribute("aria-hidden")).toBe("true");
  expect(svg.querySelector("circle")!.getAttribute("cx")).toBe(`${sample.range.asking_at}%`);
  expect(svg.querySelector("circle")!.getAttribute("class")).toContain("fill-above-ink");
  expect(container.querySelector("[style]")).toBeNull();
});

it.each([
  ["below", "fill-below-ink"],
  ["within", "fill-ink"],
  ["unusually_low", "fill-above-ink"],
] as const)("marks a %s rent in its verdict colour", (verdict, colour) => {
  const { container } = render(<RangeBar range={sample.range} verdict={verdict} />);
  expect(container.querySelector("circle")!.getAttribute("class")).toContain(colour);
});

it("labels the landing card as an example with made-up figures", () => {
  render(<SampleReport />);
  expect(screen.getByText("Example")).toBeTruthy();
  expect(screen.getByText("Made-up figures, to show what a report looks like.")).toBeTruthy();
  expect(screen.getByText(sample.headline)).toBeTruthy();
  // the large bar, with its four figures drawn on it
  const drawn = [...document.querySelectorAll("svg text")].map((one) => one.textContent);
  const { asking, low, median, high } = sample.range;
  expect(drawn).toEqual([`median ${median}`, asking, low, high]);
});
