import { readdirSync, readFileSync } from "node:fs";
import { expect, it } from "vitest";

import { themeCss } from "../scripts/tokens.mjs";

const read = (path: string) => readFileSync(new URL(path, import.meta.url), "utf8");
const css = read("../src/app/globals.css");

it("shows a 2px ring with a 2px offset on every focused element", () => {
  const rule = /:focus-visible\s*\{([^}]*)\}/.exec(css)![1]!;
  expect(rule).toContain("outline: 2px solid var(--color-primary)");
  expect(rule).toContain("outline-offset: 2px");
  // the one exception: focus the code moves to a heading, which no keyboard can reach
  const moved = /\[tabindex="-1"\]:focus,\s*\[tabindex="-1"\]:focus-visible\s*\{([^}]*)\}/;
  expect(moved.exec(css)![1]).toContain("outline: none");
  expect(css.replace(moved, "")).not.toMatch(/outline:\s*(none|0)/);
});

it("stops motion for people who ask for less", () => {
  const block = css.slice(css.indexOf("@media (prefers-reduced-motion: reduce)"));
  expect(block).toContain("animation: none !important");
  expect(block).toContain("transition: none !important");
});

it("takes breakpoints, columns, touch size and fonts from DESIGN.md", () => {
  const changed = read("../../docs/design/DESIGN.md")
    .replace("md: 744px", "md: 700px")
    .replace("report: 720px", "report: 600px")
    .replace("touch-target: 44px", "touch-target: 40px")
    .replaceAll('Inter, system-ui, -apple-system, "Segoe UI"', "Inter, serif");
  const theme = themeCss(changed);
  for (const line of [
    "--breakpoint-md: 700px;",
    "--container-report: 600px;",
    "--spacing-touch: 40px;",
    "--font-sans: var(--font-inter), serif",
  ]) {
    expect(theme).toContain(line);
  }
});

it("uses no zero spacing class, which this theme does not generate", () => {
  const zero = /(?<![\w.-])-?(?:[pm][trblxy]?|gap|inset|top|left|right|bottom)-0(?![\w.])/;
  const root = new URL("../src/", import.meta.url);
  for (const file of readdirSync(root, { recursive: true, encoding: "utf8" })) {
    if (!file.endsWith(".tsx")) continue;
    expect(readFileSync(new URL(file, root), "utf8"), file).not.toMatch(zero);
  }
});

it("uses no font weight class, which this theme does not generate: weight comes with the type token", () => {
  const root = new URL("../src/", import.meta.url);
  for (const file of readdirSync(root, { recursive: true, encoding: "utf8" })) {
    if (!file.endsWith(".tsx")) continue;
    expect(readFileSync(new URL(file, root), "utf8"), file).not.toMatch(/\bfont-(medium|semibold|bold)\b/);
  }
});

it("names no size after a display class: a `block` size turns `inline-block` into a width", () => {
  const theme = readFileSync(new URL("../src/app/theme.css", import.meta.url), "utf8");
  expect(theme).not.toMatch(/--(spacing|container)-(block|flex|grid|table|none|contents):/);
});
