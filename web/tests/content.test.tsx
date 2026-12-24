// @vitest-environment jsdom
// The About page and the landing page's "Under the hood" (SPEC AC-119, AC-145).
import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import About from "@/app/about/page";
import { PublicMode } from "@/components/PublicMode";
import { UnderTheHood } from "@/components/UnderTheHood";
import coverage from "@/lib/coverage.json";
import results from "@/lib/results.json";

afterEach(() => {
  cleanup();
  vi.unstubAllEnvs();
});

const text = () => document.body.textContent ?? "";

function about(mode: "public" | "local") {
  vi.stubEnv("FAIRRENT_MODE", mode);
  render(<About />);
}

describe("About", () => {
  it("opens with the author, the problem and the links", () => {
    about("public");
    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("FairRent");
    expect(text()).toContain("Built by Arsh Dang");
    expect(text()).toContain("without being allowed to invent a number");
    for (const name of ["Live demo", "GitHub", "LinkedIn"]) {
      expect(screen.getByRole("link", { name })).toBeTruthy();
    }
  });

  it("has four cards with counted figures", () => {
    about("public");
    const cards = within(screen.getByRole("list", { name: "Highlights" })).getAllByRole("listitem");
    expect(cards.map((card) => card.querySelector("p")!.textContent)).toEqual([
      String(results.tools),
      "0",
      "1",
      `${results.evals.passed}/${results.evals.total}`,
    ]);
    expect(cards[3]!.textContent).toContain(results.tests.python.toLocaleString("en-AU"));
    expect(cards[3]!.textContent).toContain(`${results.evals.skipped} Victoria ones skipped`);
  });

  it("draws the graph once, in plain words, with code names only on hover", () => {
    about("public");
    for (const drawing of document.querySelectorAll("svg[data-flow]")) {
      expect(drawing.getAttribute("aria-label")).toMatch(/Read your request.*Final report/);
      const shown = [...drawing.querySelectorAll("text")].map((node) => node.textContent).join(" ");
      expect(shown).not.toContain("_");
      expect([...drawing.querySelectorAll("title")].map((node) => node.textContent)).toContain(
        "gather_data",
      );
    }
    expect(document.querySelector("ol")).toBeNull();
  });

  it("is accurate about the public site", () => {
    about("public");
    expect(text()).toContain("This public demo runs the code-only path, with no AI model.");
    expect(text()).toContain("can't be read after 24 hours, then is deleted");
    expect(text()).not.toMatch(/30 days|seven days|this computer only|changes asked/i);
  });

  it("labels what differs when run locally", () => {
    about("local");
    expect(text()).toMatch(/When run locally[^.]*30 days/);
    expect(text()).not.toContain("This public demo");
  });

  it("mentions Claude Code once, quietly, with the decision records", () => {
    about("public");
    expect(text().match(/Claude Code/g)).toHaveLength(1);
    expect(screen.getByRole("link", { name: "decision records" }).getAttribute("href")).toMatch(
      /docs\/adr$/,
    );
    expect(text()).not.toMatch(/subagent|hooks|CLAUDE\.md|\u2014/);
  });
});

describe("Under the hood", () => {
  const show = (isPublic: boolean) =>
    render(
      <PublicMode value={isPublic}>
        <UnderTheHood />
      </PublicMode>,
    );

  it("shows the data's size and date from the committed file", () => {
    show(true);
    expect(screen.getByRole("region", { name: "Under the hood" }).id).toBe("how");
    expect(text()).toContain(coverage.records.toLocaleString("en-AU"));
    expect(text()).toContain(String(coverage.postcodes));
    expect(text()).toContain("lease records in the last 24 months");
    expect(text()).not.toMatch(/since [A-Z]/);
    // from the file, so a data refresh needs no change here
    const latest = new Date(`${coverage.latest}-01T00:00:00Z`);
    expect(text()).toContain(
      latest.toLocaleString("en-US", { month: "long", year: "numeric", timeZone: "UTC" }),
    );
    expect(text().includes("no records")).toBe(coverage.months < 24);
  });

  it("names the three tools, the code and the approval", () => {
    show(true);
    for (const said of ["Rent statistics", "Compare a rent", "Nearby areas", "Every figure is computed in code", "You approve"]) {
      expect(text()).toContain(said);
    }
    expect(text()).not.toMatch(/ask for changes|\u2014/i);
  });
});
