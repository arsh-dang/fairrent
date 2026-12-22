// Turns the design tokens in docs/design/DESIGN.md into the Tailwind theme, so the two cannot
// drift. Everything Tailwind ships is removed first: a class that is not a token does nothing.
import { readFileSync, writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { parse } from "yaml";

export function themeCss(markdown) {
  const tokens = parse(markdown.split("---\n")[1]);
  const lines = ["--*: initial;"];
  const add = (name, value) => lines.push(`--${name}: ${value};`);
  for (const [name, value] of Object.entries(tokens.colors)) add(`color-${name}`, value);
  add("color-transparent", "transparent");
  // Inter is served by the app, under the name next/font gives it
  add("font-sans", tokens.typography.body.fontFamily.replace(/^Inter\b/, "var(--font-inter)"));
  add("font-mono", tokens.typography.code.fontFamily);
  for (const [name, style] of Object.entries(tokens.typography)) {
    add(`text-${name}`, style.fontSize);
    add(`text-${name}--line-height`, style.lineHeight);
    add(`text-${name}--font-weight`, style.fontWeight);
    if (style.letterSpacing) add(`text-${name}--letter-spacing`, style.letterSpacing);
  }
  for (const [name, value] of Object.entries(tokens.rounded)) add(`radius-${name}`, value);
  for (const [name, value] of Object.entries(tokens.spacing)) add(`spacing-${name}`, value);
  add("spacing-touch", tokens["touch-target"]);
  add("spacing-control", tokens.components["button-approve"].height);
  add("spacing-pill", tokens.components["rent-check-pill"].height);
  for (const [name, value] of Object.entries(tokens.shadows)) add(`shadow-${name}`, value);
  for (const [name, value] of Object.entries(tokens.breakpoints)) add(`breakpoint-${name}`, value);
  for (const [name, value] of Object.entries(tokens.containers)) add(`container-${name}`, value);
  return [
    "/* Generated from docs/design/DESIGN.md by scripts/tokens.mjs. Do not edit. */",
    "@theme {",
    ...lines.map((line) => `  ${line}`),
    "}",
    "",
  ].join("\n");
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const design = new URL("../../docs/design/DESIGN.md", import.meta.url);
  writeFileSync(
    new URL("../src/app/theme.css", import.meta.url),
    themeCss(readFileSync(design, "utf8")),
  );
}
