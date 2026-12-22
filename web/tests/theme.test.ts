import { readFileSync } from "node:fs";
import { compile } from "tailwindcss";
import { expect, it } from "vitest";

import { themeCss } from "../scripts/tokens.mjs";

const read = (path: string) => readFileSync(new URL(path, import.meta.url), "utf8");

it("is generated from DESIGN.md and up to date (run `pnpm tokens`)", () => {
  expect(read("../src/app/theme.css")).toBe(themeCss(read("../../docs/design/DESIGN.md")));
});

it("offers the design tokens and none of Tailwind's default palette or scale", async () => {
  const { build } = await compile(`${read("../src/app/theme.css")}\n@tailwind utilities;`);
  const css = build(["bg-primary", "text-ink-muted", "rounded-card", "p-md", "bg-red-500", "p-4"]);
  for (const used of [".bg-primary", ".text-ink-muted", ".rounded-card", ".p-md"]) {
    expect(css).toContain(used);
  }
  expect(css).not.toContain("bg-red-500");
  expect(css).not.toContain(".p-4");
});
