// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, it } from "vitest";

import NotFound from "@/app/not-found";
import Home from "@/app/page";

afterEach(cleanup);

it.each([
  ["home", Home, /\bmax-w-shell\b.*\bpx-lg\b/], // the landing page's one column
  ["not found", NotFound, /\bpx-md\b.*\bmd:px-xl\b.*\blg:px-xxl\b/],
])("the %s page is guttered and has no inline style", (_name, Page, gutters) => {
  const { container } = render(<Page />);
  const main = screen.getByRole("main");
  const guttered = main.className.includes("px-") ? main : main.firstElementChild!;
  expect(guttered.className).toMatch(gutters);
  expect(container.querySelector("[style], style")).toBeNull();
});
