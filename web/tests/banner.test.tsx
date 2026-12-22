// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, it } from "vitest";

import { DemoBanner } from "@/components/DemoBanner";

afterEach(cleanup);

it("says it is a demo, in the words of the spec, and cannot be dismissed", () => {
  render(<DemoBanner />);
  expect(screen.getByRole("note").textContent).toBe(
    "Demo: don't enter personal details. Requests go to a free-tier AI model.",
  );
  expect(screen.queryByRole("button")).toBeNull();
});
