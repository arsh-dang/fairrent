// @vitest-environment jsdom
import { readFileSync } from "node:fs";

import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, it } from "vitest";

import { AskScreen } from "@/components/AskScreen";
import About from "@/app/about/page";
import { SiteFooter } from "@/components/SiteFooter";
import { COVERED } from "@/lib/credits";
import { reasonMessage } from "@/lib/messages";

afterEach(cleanup);

it("ships the supplied icon as the favicon and the header's logo", () => {
  const icon = readFileSync("src/app/icon.svg", "utf8");
  expect(icon).toContain('aria-label="FairRent"');
  expect(icon).not.toMatch(/<script|<foreignObject|\son\w+=|xlink:href|href="http/);
  const apple = readFileSync("src/app/apple-icon.png");
  expect([apple.readUInt32BE(16), apple.readUInt32BE(20)]).toEqual([180, 180]);
});

it("says what is covered above the headline and in the not-covered message alike", () => {
  render(<AskScreen />);
  expect(screen.getByText(`Covers ${COVERED}`)).toBeTruthy();
  expect(COVERED).toBe("New South Wales");
  expect(reasonMessage("OUT_OF_COVERAGE")).toContain(`covers ${COVERED}.`);
});

it("credits the data in the footer, with the licence as a link to its text", () => {
  render(<SiteFooter />);
  const licence = screen.getByRole("link", { name: "CC BY 4.0" });
  expect(licence.getAttribute("href")).toBe("https://creativecommons.org/licenses/by/4.0/");
  expect(screen.getByRole("contentinfo").textContent).toContain(
    "Licence: CC BY 4.0. Figures are calculated from this data.",
  );
  expect(screen.getByText("© 2026 Arsh Dang · General information, not advice")).toBeTruthy();
  const links = screen.getByRole("navigation", { name: "Footer" });
  expect([...links.querySelectorAll("a")].map((a) => a.textContent)).toEqual([
    "Under the hood",
    "About",
    "GitHub",
    "LinkedIn",
  ]);
});

it("links the author's profiles on the About page", () => {
  render(<About />);
  for (const [name, href] of [
    ["LinkedIn", "https://www.linkedin.com/in/arshdang"],
    ["Arsh Dang", "https://github.com/arsh-dang"],
    ["GitHub", "https://github.com/arsh-dang/fairrent"],
  ] as const) {
    expect(screen.getByRole("link", { name }).getAttribute("href")).toBe(href);
  }
});
