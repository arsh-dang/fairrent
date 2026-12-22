// @vitest-environment jsdom
import { readFileSync } from "node:fs";

import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, it } from "vitest";

import { SiteFooter } from "@/components/SiteFooter";
import { COVERED } from "@/lib/credits";
import { reasonMessage } from "@/lib/messages";
import { keepRunId } from "@/lib/runId";

afterEach(() => {
  cleanup();
  keepRunId(null);
  window.sessionStorage.clear();
});

it("leaves the footer off while a run is shown, which carries its own credits", () => {
  keepRunId("6f1c2f0e-8a57-4b8e-9b0c-2c2f4b1f7a11");
  render(<SiteFooter />);
  expect(screen.queryByRole("contentinfo")).toBeNull();
});

it("ships the supplied icon as the favicon and the header's logo", () => {
  const icon = readFileSync("src/app/icon.svg", "utf8");
  expect(icon).toContain('aria-label="FairRent"');
  expect(icon).not.toMatch(/<script|<foreignObject|\son\w+=|xlink:href|href="http/);
  const apple = readFileSync("src/app/apple-icon.png");
  expect([apple.readUInt32BE(16), apple.readUInt32BE(20)]).toEqual([180, 180]);
});

it("says what is covered in the footer and in the not-covered message alike", () => {
  render(<SiteFooter />);
  expect(screen.getByText(`Covers ${COVERED}.`)).toBeTruthy();
  expect(COVERED).toBe("New South Wales");
  expect(reasonMessage("OUT_OF_COVERAGE")).toContain(`covers ${COVERED}.`);
});
