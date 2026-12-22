// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, it } from "vitest";

import NotFound from "@/app/not-found";
import Home from "@/app/page";

afterEach(cleanup);

it.each([
  ["home", Home],
  ["not found", NotFound],
])("the %s page has the three gutters and no inline style", (_name, Page) => {
  const { container } = render(<Page />);
  expect(screen.getByRole("main").className).toMatch(/\bpx-md\b.*\bmd:px-xl\b.*\blg:px-xxl\b/);
  expect(container.querySelector("[style], style")).toBeNull();
});
