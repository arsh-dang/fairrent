// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, it } from "vitest";

import { DemoNote } from "@/components/DemoNote";

afterEach(cleanup);

it("says it is a demo, in the words of the spec, and cannot be dismissed", () => {
  render(<DemoNote />);
  expect(screen.getByRole("note").textContent).toBe("Demo. Don't enter personal details.");
  expect(screen.queryByRole("button")).toBeNull();
});
