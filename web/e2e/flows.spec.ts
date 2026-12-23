// The three screens in a real browser against the real API in replay mode (SPEC AC-105).
// The values typed here are the ones tests/e2e_stack.py recorded replies for.
import { spawn } from "node:child_process";
import { readFileSync } from "node:fs";
import { createServer } from "node:http";
import type { AddressInfo } from "node:net";
import { fileURLToPath } from "node:url";

import { type APIResponse, expect, type Page, type Request, test } from "@playwright/test";
import axe from "axe-core";

import results from "../src/lib/results.json" with { type: "json" };

const ORIGIN = "http://127.0.0.1:3101";
const WIDTHS = [390, 1024, 1440];
const LANDING = [390, 834, 1024, 1280, 1440];
const NOTES = "Make the explanation shorter.";
const FOLDER = fileURLToPath(new URL("../../docs/screenshots/", import.meta.url));
const SHOTS = process.env.SCREENSHOTS === "1";

const stack = () =>
  JSON.parse(readFileSync(process.env.FAIRRENT_E2E_STATE!, "utf8")) as {
    socket_dir: string;
    database: string;
    psql: string;
    token: string;
  };

interface Seen {
  violations: string[];
  foreign: string[];
  leaked: string[];
  reads: Promise<void>[];
  pages: Page[];
  apiBodies: number;
  streams: Map<Page, string>;
}

const blank = (): Seen => ({ violations: [], foreign: [], leaked: [], reads: [], pages: [],
  apiBodies: 0,
  streams: new Map(),
});

let seen = blank();

/** What the test fetches itself, so that no body can be lost before it is looked at. */
const routed = (url: URL) =>
  !url.pathname.endsWith("/events") &&
  (url.pathname.startsWith("/api/") || url.searchParams.has("_rsc"));

async function watch(page: Page, token: string, into: Seen) {
  into.pages.push(page);
  await page.exposeFunction("reportViolation", (what: string) => into.violations.push(what));
  // the event stream is copied as the app receives it: asking again later would get only its end
  await page.exposeFunction("reportStream", (part: string) => {
    into.streams.set(page, (into.streams.get(page) ?? "") + part);
  });
  await page.addInitScript(() => {
    const host = window as unknown as {
      reportViolation: (what: string) => void;
      reportStream: (part: string) => void;
    };
    document.addEventListener("securitypolicyviolation", (event) => {
      host.reportViolation(`${event.violatedDirective} ${event.blockedURI}`);
    });
    const real = window.fetch.bind(window);
    window.fetch = async (input, init) => {
      const response = await real(input, init);
      const url = input instanceof Request ? input.url : String(input);
      if (!url.endsWith("/events") || !response.body) return response;
      const [theirs, ours] = response.body.tee();
      void (async () => {
        const reader = ours.pipeThrough(new TextDecoderStream()).getReader();
        for (let part = await reader.read(); !part.done; part = await reader.read()) {
          host.reportStream(part.value);
        }
      })().catch((error: Error) => {
        // cancelled or left behind is fine; anything else means part of it went unchecked
        if (error.name !== "AbortError") host.reportViolation(`event stream copy: ${error.name}`);
      });
      return new Response(theirs, { status: response.status, headers: response.headers });
    };
  });
  page.on("console", (message) => {
    if (message.text().includes(token)) into.leaked.push("console");
  });
  page.on("pageerror", (error) => {
    if (String(error.stack ?? error).includes(token)) into.leaked.push("console (page error)");
  });
  page.on("request", (request) => {
    if (!request.url().startsWith(ORIGIN)) into.foreign.push(request.url());
    if (request.headers().authorization) into.leaked.push(`authorization on ${request.url()}`);
    if (request.url().includes(token)) into.leaked.push("url of a request");
    if (request.postData()?.includes(token)) into.leaked.push(`request body to ${request.url()}`);
    into.reads.push(
      request
        .allHeaders()
        .then((headers) => {
          if (Object.values(headers).join("\n").includes(token)) {
            into.leaked.push(`request header to ${request.url()}`);
          }
        })
        .catch(() => {
          into.leaked.push(`unread, so unchecked: request to ${request.url()}`);
        }),
    );
  });
  // API answers and the router's fetches for other pages (_rsc) are read on their way through.
  // The browser drops a body whose fetch the page cancels or aborts, as the router does, and
  // cannot hand it over later: so the test fetches these itself and owns the only sure copy.
  const owned = new Set<Request>();
  await page.route(routed, async (route) => {
    const done = (async () => {
      const url = route.request().url();
      let response: APIResponse;
      try {
        // a redirect followed here would be seen by nothing: not the scan, not the origin check
        response = await route.fetch({ maxRedirects: 0 });
        const body = await response.text();
        const headers = Object.values(response.headers()).join("\n");
        if (headers.includes(token)) into.leaked.push(`header of routed ${url}`);
        if (body.includes(token)) into.leaked.push(`body of routed ${url}`);
      } catch {
        into.leaked.push(`unread, so unchecked: ${url}`);
        await route.abort().catch(() => {});
        return;
      }
      if (response.status() >= 300 && response.status() < 400) {
        into.leaked.push(`redirect on ${url}`);
        await route.abort().catch(() => {});
        return;
      }
      if (new URL(url).pathname.startsWith("/api/")) into.apiBodies += 1;
      owned.add(route.request());
      await route.fulfill({ response }).catch((error: Error) => {
        into.leaked.push(`read, but not handed to the page: ${url}: ${error.message}`);
      });
    })();
    into.reads.push(done);
    await done;
  });
  page.on("response", (response) => {
    const url = response.url();
    const read = async () => {
      const headers = Object.values(await response.allHeaders()).join("\n");
      if (headers.includes(token)) into.leaked.push(`header of page ${url}`);
      // the event stream is checked from the copy above
      if (url.endsWith("/events")) return;
      // read above already. Anything else, a test's own mock included, is read here or fails.
      if (owned.has(response.request())) return;
      const status = response.status();
      const bodiless = status === 204 || (status >= 300 && status < 400);
      if (bodiless) return;
      if ((await response.text()).includes(token)) into.leaked.push(`body of page ${url}`);
    };
    into.reads.push(
      read().catch(() => {
        into.leaked.push(`unread, so unchecked: ${url}`);
      }),
    );
  });
}

/** Waits for every response to be read, then looks at everything the browser still holds. */
async function settle(token: string, found: Seen) {
  // reads that start while earlier ones are awaited are awaited too
  const drain = async () => {
    for (let n = 0; n < found.reads.length; ) {
      n = found.reads.length;
      await Promise.all(found.reads);
    }
  };
  await drain();
  for (const page of found.pages) {
    if (page.isClosed() || !page.url().startsWith("http")) continue;
    const held = await page.evaluate(() => {
      const all = (store: Storage) => JSON.stringify(Object.entries(store));
      return {
        page: document.documentElement.outerHTML,
        localStorage: all(localStorage),
        sessionStorage: all(sessionStorage),
      };
    });
    const stream = found.streams.get(page) ?? "";
    if (stream.includes(token)) found.leaked.push("event stream");
    // a run on screen came from a stream: nothing copied means nothing was checked
    if (held.sessionStorage.includes("fairrent.run") && !stream.includes("data:")) {
      found.leaked.push(`event stream unread, so unchecked, at ${page.url()}`);
    }
    for (const [place, text] of Object.entries(held)) {
      if (text.includes(token)) found.leaked.push(`${place} at ${page.url()}`);
    }
    const cookies = JSON.stringify(await page.context().cookies());
    if (cookies.includes(token)) found.leaked.push("cookie");
  }
  await drain();
}

test.beforeEach(async ({ page }) => {
  seen = blank();
  await watch(page, stack().token, seen);
});

test.afterEach(async () => {
  await settle(stack().token, seen);
  expect(seen.violations).toEqual([]);
  expect(seen.foreign).toEqual([]);
  expect(seen.leaked).toEqual([]);
});

async function fill(page: Page) {
  await page.goto("/");
  await page.getByLabel("Area").fill("2300");
  await page.getByLabel("Bedrooms").selectOption("2");
  await page.getByLabel("Type").selectOption("unit");
  await page.getByLabel("Weekly rent").fill("600");
}

const press = (page: Page, name: string) => page.getByRole("button", { name }).click();
const submit = (page: Page) =>
  page.locator("#check").getByRole("button", { name: "Check rent" }).click();
const says = (page: Page, text: string) =>
  expect(page.getByRole("status")).toContainText(text, { timeout: 20_000 }); // a whole run
const ready = (page: Page) => says(page, "The draft is ready for your review.");

async function shot(page: Page, screen: string, width: number) {
  if (!SHOTS) return;
  await page.mouse.move(0, 0); // no hover state in the picture
  await page.screenshot({
    path: `${FOLDER}${screen}-${width}.png`,
    fullPage: screen !== "report" || width >= 744, // narrow: show the bar where it sticks
    animations: "disabled",
  });
}

/** WCAG A and AA rules broken on the page as it stands (AC-114). `evaluate` is not subject to the
 * page's script policy, so nothing about the policy is loosened for this. */
async function broken(page: Page): Promise<string[]> {
  await page.evaluate(axe.source);
  return page.evaluate(async () => {
    const run = (window as unknown as { axe: typeof import("axe-core") }).axe.run;
    const tags = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"];
    const found = await run(document, { runOnly: { type: "tag", values: tags } });
    return found.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target).join(" ")}`);
  });
}

for (const width of LANDING) {
  test(`the landing page is accessible and laid out at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 844 });
    await page.goto("/");
    expect(await broken(page)).toEqual([]);
    for (const [role, name] of [
      ["textbox", "Area"],
      ["combobox", "Bedrooms"],
      ["combobox", "Type"],
      ["textbox", "Weekly rent"],
      ["button", "Check rent"],
    ] as const) {
      await expect(page.locator("#check").getByRole(role, { name, exact: true })).toHaveCount(1);
    }
    const h1 = page.getByRole("heading", { level: 1 });
    await expect(h1).toHaveCSS("font-size", width >= 744 ? "56px" : "36px");
    await expect(h1).toHaveCSS("font-weight", "600");

    // the button says what it does at every width
    const form = page.locator("#check");
    expect((await form.getByText("Check rent", { exact: true }).boundingBox())!.width).toBeGreaterThan(1);

    // one field per row on a phone, two by two above, one row from 1280px
    const tops = await page.locator("form input, form select").evaluateAll((all) =>
      all.map((one) => Math.round(one.getBoundingClientRect().top)),
    );
    // one row from 1280px
    expect(new Set(tops).size).toBe(width < 744 ? 4 : width >= 1280 ? 1 : 2);

    await page.getByRole("button", { name: /^Try: / }).click();
    await expect(page.getByLabel("Area")).toHaveValue("2300");
    await expect(page.getByLabel("Bedrooms")).toHaveValue("2");
    await expect(page.getByLabel("Type")).toHaveValue("unit");
    await expect(page.getByLabel("Weekly rent")).toHaveValue("650");
    expect(page.url()).not.toContain("650");
    expect(await overflow(page)).toBeLessThanOrEqual(0);

    // nothing typed or hinted is cut off, here and at the narrowest width of each row layout
    for (const at of width === 834 ? [width, 744, 1024, 1279] : [width]) {
      await page.setViewportSize({ width: at, height: 844 });
      await page.getByLabel("Weekly rent").fill("5000");
      const cut = await page
        .getByLabel("Weekly rent")
        .evaluate((input) => input.scrollWidth - input.clientWidth);
      expect(cut, `rent at ${at}px`).toBeLessThanOrEqual(0);
      const short = await page.getByLabel("Area").evaluate((input: HTMLInputElement) => {
        const pen = document.createElement("canvas").getContext("2d")!;
        pen.font = getComputedStyle(input).font;
        const texts = [input.placeholder, "Newcastle East"];
        return Math.max(...texts.map((one) => pen.measureText(one).width)) - input.clientWidth;
      });
      expect(short, `area at ${at}px`).toBeLessThanOrEqual(0);
      expect(await overflow(page)).toBeLessThanOrEqual(0);
    }

    // with every field marked wrong
    await page.goto("/");
    await page.locator("#check").getByRole("button", { name: "Check rent" }).click();
    expect(await broken(page)).toEqual([]);
  });
}

/** A picture of the page at each of the three widths, for the README and the reviewer. */
async function pictures(page: Page, screen: string) {
  if (!SHOTS) return;
  for (const width of WIDTHS) {
    await page.setViewportSize({ width, height: 900 });
    await shot(page, screen, width);
  }
}

for (const width of LANDING) {
  test(`the shell, hero and sections at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    await page.goto("/");

    const header = page.getByRole("banner");
    const logo = header.locator("img");
    expect(await logo.evaluate((img: HTMLImageElement) => img.naturalWidth)).toBeGreaterThan(0);
    await expect(header).toHaveCSS("position", "sticky");
    expect((await header.boundingBox())!.height).toBeLessThanOrEqual(66);
    // the top bar's links give way to the footer's on a phone
    const nav = header.getByRole("navigation");
    if (width >= 744) {
      for (const [name, href] of [
        ["How it works", "#how"],
        ["About", "/about"],
        ["GitHub", "https://github.com/arsh-dang/fairrent"],
      ] as const) {
        await expect(nav.getByRole("link", { name })).toHaveAttribute("href", href);
      }
    } else await expect(nav).toHaveCount(0);
    for (const rel of ["icon", "apple-touch-icon"]) {
      const href = await page.locator(`head link[rel="${rel}"]`).first().getAttribute("href");
      const served = await page.request.get(href!);
      expect(served.status(), rel).toBe(200);
      expect(served.headers()["content-type"], rel).toContain(rel === "icon" ? "svg" : "png");
    }

    const h1 = page.getByRole("heading", { level: 1 });
    await expect(h1).toHaveCSS("font-size", width >= 744 ? "56px" : "36px");
    await expect(page.getByText("Covers New South Wales", { exact: true })).toBeVisible();
    await expect(page.getByText("Compare a weekly rent with real lease records")).toHaveCSS("font-size", "20px");

    // the tinted panel holds the form and the sample, side by side from two columns
    const panel = page.locator("[data-hero]");
    await expect(panel).toHaveCSS("background-color", "rgb(242, 248, 253)");
    await expect(panel).toHaveCSS("border-top-left-radius", "32px");
    const outer = (await panel.boundingBox())!;
    expect(outer.width).toBeLessThanOrEqual(1072);
    const form = (await page.locator("#check").boundingBox())!;
    const card = (await page.getByRole("figure", { name: "Example report" }).boundingBox())!;
    if (width >= 1024) expect(card.x).toBeGreaterThan(form.x + form.width);
    else expect(card.y).toBeGreaterThan(form.y + form.height);
    const sample = page.getByRole("figure", { name: "Example report" });
    for (const text of ["$160 above median", "179", "84th", "Made-up figures"]) {
      await expect(sample).toContainText(text);
    }
    const note = page.getByRole("note");
    await expect(note).toHaveText("Demo. Don't enter personal details.");
    if (width >= 1440) {
      // on one line with the example, as drawn
      const chip = (await page.getByRole("button", { name: /^Try: / }).boundingBox())!;
      expect((await note.boundingBox())!.x).toBeGreaterThan(chip.x + chip.width);
    }

    // three proofs, three steps, what you get, the call to action
    const proof = page.getByRole("region", { name: "Why trust it" });
    await expect(proof.getByRole("listitem")).toHaveCount(3);
    const how = page.getByRole("region", { name: "How it works" });
    await expect(how.getByRole("listitem")).toHaveCount(3);
    await expect(how.getByRole("listitem").first()).toHaveCSS("border-top-width", "1px");
    await expect(how.getByRole("listitem").first()).toHaveCSS("border-top-left-radius", "20px");
    await expect(how.getByRole("heading", { level: 2 })).toHaveCSS("font-size", "36px");
    const get = page.getByRole("region", { name: "What you get" });
    await expect(get.getByRole("heading", { level: 3 })).toHaveCount(4); // three points and the preview
    await expect(get).toContainText("Made-up figures");
    for (const name of ["Hamilton", "Merewether"]) await expect(get).not.toContainText(name);
    const cta = page.getByRole("region", { name: "Check a rent before you sign" });
    await expect(cta.locator(":scope > div")).toHaveCSS("background-color", "rgb(34, 34, 34)");

    // its button brings the form back into view, ready to type in
    await cta.getByRole("button", { name: "Check rent" }).click();
    await expect(page.getByLabel("Area")).toBeFocused();
    await expect(page.getByLabel("Area")).toBeInViewport();
    await page.getByLabel("Area").blur();
    await page.evaluate(() => window.scrollTo(0, 0));

    const footer = page.getByRole("contentinfo");
    for (const text of [
      "© State of New South Wales. For current information go to www.nsw.gov.au.",
      "Source: Australian Bureau of Statistics",
      "Licence: CC BY 4.0. Figures are calculated from this data.",
      "© 2026 Arsh Dang · General information, not advice",
    ]) {
      await expect(footer).toContainText(text);
    }
    await expect(footer).toHaveCSS("border-top-width", "1px");

    expect(await broken(page)).toEqual([]);
    expect(await overflow(page)).toBeLessThanOrEqual(0);
    if (WIDTHS.includes(width)) await shot(page, "landing", width);
  });
}

// the scenes a real run passes too quickly to catch: the API's replies are given here
const RANGE = {
  label: "Typical range",
  text: "Asking $600 is above the typical range of $480 to $560; the median is $520.",
  low: "$480",
  high: "$560",
  median: "$520",
  asking: "$600",
  low_at: 8,
  high_at: 64,
  median_at: 36,
  asking_at: 92,
};

for (const width of WIDTHS) {
  test(`progress scenes at ${width}px, still under reduced motion`, async ({ page }) => {
    const run_id = "6f1c2f0e-8a57-4b8e-9b0c-2c2f4b1f7a11";
    let event: object = { status: "running", step: "gather_data", subject: "2-bedroom unit", asking: "$600", widening: "months" };
    await page.route("**/api/runs", (route) => route.fulfill({ status: 202, json: { run_id, status: "running" } }));
    await page.route(`**/api/runs/${run_id}`, (route) => route.fulfill({ json: { status: "running", missing: [] } }));
    await page.route("**/events", (route) =>
      route.fulfill({ contentType: "text/event-stream", body: `data: ${JSON.stringify(event)}\n\n` }),
    );
    await page.emulateMedia({ reducedMotion: "reduce" });
    await page.setViewportSize({ width, height: 900 });
    await fill(page);
    await submit(page);

    await expect(page.getByText("Looking back further", { exact: true })).toBeVisible();
    await expect(page.locator(".fall").first()).toHaveCSS("animation-name", "none");
    await expect(page.locator(".ring-now")).toHaveCSS("animation-name", "none");
    // side by side from two columns, stacked below
    const list = (await page.getByRole("list", { name: "Progress" }).boundingBox())!;
    const scene = (await page.getByText("Gathering lease records").last().boundingBox())!;
    if (width >= 1024) expect(scene.x).toBeGreaterThan(list.x + list.width);
    else expect(scene.y).toBeGreaterThan(list.y + list.height);

    // what a real run sends next: the figures, as the draft is being written
    event = { ...event, step: "draft_report", records: 179, range: RANGE, widening: "areas" };
    await expect(page.getByText("Widening to nearby areas", { exact: true })).toBeVisible();
    await expect(page.getByText("Not a report yet")).toBeVisible();
    await expect(page.getByText("179 lease records, nearby areas included")).toBeVisible();
    expect(await broken(page)).toEqual([]);
    expect(await overflow(page)).toBeLessThanOrEqual(0);
    await shot(page, "writing", width);

    event = { ...event, step: "human_approval", status: "awaiting_approval", checks: { figures: true, verdict: true, points: true } };
    await expect(page.getByRole("list", { name: "Checks on the draft" }).getByRole("listitem")).toHaveCount(3);
    expect(await broken(page)).toEqual([]);
  });
}

test("the about page", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("banner").getByRole("link", { name: "About" }).click();
  await expect(page.getByRole("heading", { level: 1 })).toContainText("About");
  await expect(page.getByRole("list", { name: "How a check runs" }).getByRole("listitem")).toHaveCount(6);
  // one drawing at a time: left to right from two columns, top to bottom below
  for (const [width, across] of [
    [1440, true],
    [390, false],
  ] as const) {
    await page.setViewportSize({ width, height: 900 });
    const drawing = page.locator("#how svg[data-flow]:visible");
    await expect(drawing).toHaveCount(1);
    const box = (await drawing.boundingBox())!;
    expect(box.width > box.height).toBe(across);
    await expect(drawing.getByText(/^MCP data/)).toBeVisible(); // two lines when narrow
    await expect(drawing.getByText("human_approval")).toBeVisible();
    // the two loops back, and a person on approval
    await expect(drawing.getByText(/^(search|too little data)/)).toBeVisible();
    await expect(drawing.getByText(/^changes/)).toBeVisible();
    await expect(drawing.locator("[data-person]")).toHaveCount(1);
  }
  // each list of decisions is one column: no half-empty rows
  const lefts = await page
    .getByRole("list", { name: "Decisions about MCP tools" })
    .getByRole("listitem")
    .evaluateAll((all) => all.map((one) => Math.round(one.getBoundingClientRect().left)));
  expect(new Set(lefts).size).toBe(1);
  for (const name of ["MCP tools", "Evals", "Human approval", "Security"]) {
    await expect(page.getByRole("heading", { level: 2, name })).toBeVisible();
    const links = page.getByRole("list", { name: `Decisions about ${name}` }).getByRole("link");
    expect(await links.first().getAttribute("href")).toContain("/blob/master/docs/adr/");
    expect(await links.first().textContent()).toMatch(/^[A-Z].* .*ADR \d{4}$/);
  }
  await expect(page.getByRole("list", { name: "Tech stack" }).getByRole("listitem")).toHaveCount(6);
  await expect(page.getByText("Built by Arsh Dang.")).toBeVisible();
  const shown = page.getByRole("region", { name: "Results" }).locator("dd");
  const { evals, tests } = results;
  await expect(shown).toHaveText(
    [`${evals.passed}/${evals.total}`, tests.python, tests.web, tests.browser].map(String),
  );
  for (const width of WIDTHS) {
    await page.setViewportSize({ width, height: 900 });
    expect(await broken(page)).toEqual([]);
    expect(await overflow(page)).toBeLessThanOrEqual(0);
  }
  await pictures(page, "about");
});

/** The footer ends at the bottom of the window even when the page has little on it. */
async function footed(page: Page) {
  const gap = await page.evaluate(
    () => window.innerHeight - document.querySelector("footer:last-of-type")!.getBoundingClientRect().bottom,
  );
  expect(gap).toBeLessThanOrEqual(1);
}

test("the not-covered and not-found pages keep the shell", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1400 });
  await page.goto("/");
  await page.getByLabel("Area").fill("3216");
  await page.getByLabel("Bedrooms").selectOption("2");
  await page.getByLabel("Type").selectOption("unit");
  await page.getByLabel("Weekly rent").fill("600");
  await submit(page);
  await says(page, "Victoria isn't covered yet.");
  await footed(page);
  expect(await broken(page)).toEqual([]);
  await pictures(page, "not-covered");

  await page.setViewportSize({ width: 1440, height: 1400 });
  await page.goto("/nothing-here");
  await footed(page);
  expect(await broken(page)).toEqual([]);
});

test("a check that fails says so inside the shell", async ({ page }) => {
  await fill(page);
  await page.getByLabel("Weekly rent").fill("777"); // nothing is recorded for this
  await submit(page);
  await says(page, "Something went wrong");
  expect(await broken(page)).toEqual([]);
  await pictures(page, "error");
});

const overflow = (page: Page) =>
  page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);

/** Holds the rent table for a few seconds, so the check is still working while we look. */
async function holdTheData() {
  const { socket_dir, database, psql } = stack();
  const held = spawn(psql, [
    ...["-h", socket_dir, "-d", database, "-U", "admin", "-v", "ON_ERROR_STOP=1"],
    ...["-c", "BEGIN", "-c", "LOCK TABLE rent.nsw_bond_lodgements IN ACCESS EXCLUSIVE MODE"],
    ...["-c", "SELECT 'held'", "-c", "SELECT pg_sleep(3)", "-c", "COMMIT"],
  ]);
  await new Promise<void>((resolve, reject) => {
    held.stdout.on("data", (chunk) => {
      if (String(chunk).includes("held")) resolve();
    });
    held.on("error", reject);
    held.on("exit", (code) => {
      if (code) reject(new Error("could not hold the table"));
    });
  });
}

test("serves a per-request nonce policy", async ({ page }) => {
  const first = (await page.goto("/"))!.headers()["content-security-policy"]!;
  const second = (await page.reload())!.headers()["content-security-policy"]!;
  expect(first).toMatch(/script-src [^;]*'nonce-/);
  expect(first).not.toContain("unsafe-eval");
  expect(first).not.toBe(second);
});

for (const width of WIDTHS) {
  test(`ask, run and review at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 844 });
    await fill(page);
    expect(await overflow(page)).toBeLessThanOrEqual(0);
        await holdTheData();
    await submit(page);
    await says(page, "Now: Gathering lease records");
    // the dots fall one after another, not as a row
    const delays = await page.locator(".fall").evaluateAll((all) => all.map((one) => getComputedStyle(one).animationDelay));
    expect(new Set(delays).size).toBe(delays.length);
    expect(await broken(page)).toEqual([]);
    expect(await overflow(page)).toBeLessThanOrEqual(0);
    await shot(page, "progress", width);

    await ready(page);
    if (width < 744) {
      // narrow: the bar sticks to the bottom, on screen before any scrolling
      const bar = page.getByRole("group", { name: "Your decision" });
      await expect(bar).toBeInViewport({ ratio: 1 });
    }
    expect(await overflow(page)).toBeLessThanOrEqual(0);
    await shot(page, "report", width);
    await expect(page.locator("article h2")).toHaveCSS("font-size", "28px");
    expect(await broken(page)).toEqual([]);
    for (const other of [834, 1280]) {
      await page.setViewportSize({ width: other, height: 844 });
      expect(await broken(page)).toEqual([]);
    }
    await page.setViewportSize({ width, height: 844 });
    await expect(page.getByText(/^Asking \$600 is above the typical range/)).toHaveCount(1);
    const report = (await page.getByRole("article").boundingBox())!;
    const decision = (await page.getByRole("group", { name: "Your decision" }).boundingBox())!;
    if (width >= 1024) {
      // two columns: the decision is beside the report and stays in view as it is read
      expect(decision.x).toBeGreaterThan(report.x + report.width);
      await page.mouse.wheel(0, 900);
      await expect(page.getByRole("group", { name: "Your decision" })).toBeInViewport({ ratio: 1 });
    }

    await press(page, "Approve");
    await says(page, "The report is approved.");
    await expect(page.getByText("Demo Approver")).toBeVisible();
  });
}

test("rejecting leaves no report", async ({ page }) => {
  await fill(page);
  await submit(page);
  await ready(page);
  await press(page, "Reject");
  await says(page, "Rejected. No report was made");
  expect(seen.apiBodies).toBeGreaterThanOrEqual(3); // start, read and decision were looked at
});

test("the heading the code focuses shows no ring; a keyboard focus still does", async ({
  page,
}) => {
  await fill(page);
  await page.getByLabel("Weekly rent").press("Enter");
  await ready(page);
  const heading = page.getByRole("heading", { level: 1 });
  await expect(heading).toBeFocused();
  await expect(heading).toHaveCSS("outline-style", "none");
  await page.keyboard.press("Tab");
  await expect(page.locator(":focus")).toHaveCSS("outline-style", "solid");
  await press(page, "Reject");
  await says(page, "Rejected. No report was made");
});

test("a change request brings a new draft, by keyboard", async ({ page }) => {
  await fill(page);
  await page.getByLabel("Weekly rent").press("Enter");
  await ready(page);
  await expect(page.getByText("what it includes")).toBeVisible();
  await page.getByRole("button", { name: "Request changes" }).press("Enter");
  await expect(page.getByLabel("What should change?")).toBeFocused();
  await page.keyboard.type(NOTES);
  await page.getByRole("button", { name: "Send changes" }).press("Enter");
  await ready(page);
  await expect(page.getByText("move on the rent")).toBeVisible();
  await expect(page.getByText("what it includes")).toHaveCount(0);
  await press(page, "Approve");
  await says(page, "The report is approved.");
});

test("a redraft that cannot run leaves the draft to be decided", async ({ page }) => {
  await fill(page);
  await submit(page);
  await ready(page);
  await press(page, "Request changes");
  await page.getByLabel("What should change?").fill("Something nobody recorded.");
  await press(page, "Send changes");
  await says(page, "Your draft is unchanged.");
  await expect(page.getByText("what it includes")).toBeVisible();
  await press(page, "Approve");
  await says(page, "The report is approved.");
});

test("a draft changed in another tab cannot be approved unread", async ({ page, context }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await fill(page);
  await submit(page);
  await ready(page);
  const run = await page.evaluate(() => sessionStorage.getItem("fairrent.run"));

  const other = await context.newPage();
  await watch(other, stack().token, seen);
  await other.addInitScript((id) => sessionStorage.setItem("fairrent.run", id), run!);
  await other.goto("/");
  await ready(other);
  await press(other, "Request changes");
  await other.getByLabel("What should change?").fill(NOTES);
  await press(other, "Send changes");
  await expect(other.getByText("what it includes")).toHaveCount(0);
  await ready(other); // the redraft has finished, not just started

  await press(page, "Approve");
  const card = page.getByRole("alert").filter({ hasText: "changed since you read it" });
  await expect(card).toBeInViewport({ ratio: 1 }); // a 390px screen: it must not be out of sight
  await expect(page.getByRole("button", { name: "Approve" })).toHaveCount(0);
  await press(page, "Review the new draft");
  await expect(page.getByText("move on the rent")).toBeVisible();
  await expect(page.getByText("what it includes")).toHaveCount(0);
  await page.waitForTimeout(600); // a press sooner than this is taken for a double tap
  await press(page, "Approve");
  await says(page, "The report is approved.");
});

for (const width of WIDTHS) {
  test(`each field's focus ring clears its label and stays in the pill at ${width}px`, async ({
    page,
  }) => {
    await page.setViewportSize({ width, height: 844 });
    await page.goto("/");
    await page.getByLabel("Area").focus();
    for (let field = 0; field < 4; field++) {
      const found = await page.evaluate(() => {
        const input = document.activeElement as HTMLInputElement;
        let ringed: HTMLElement = input;
        while (getComputedStyle(ringed).outlineStyle === "none") ringed = ringed.parentElement!;
        const style = getComputedStyle(ringed);
        const reach = parseFloat(style.outlineOffset) + parseFloat(style.outlineWidth);
        const ring = ringed.getBoundingClientRect();
        const card = input.closest("form")!.firstElementChild!.getBoundingClientRect();
        const label = input.labels![0]!.getBoundingClientRect();
        return {
          name: input.labels![0]!.textContent,
          labelInside: label.top >= ring.top && label.bottom <= ring.bottom,
          ringInCard:
            ring.top - reach >= card.top &&
            ring.bottom + reach <= card.bottom &&
            ring.left - reach >= card.left &&
            ring.right + reach <= card.right,
        };
      });
      expect(found).toEqual({ name: found.name, labelInside: true, ringInCard: true });
      await page.keyboard.press("Tab");
    }
  });
}

// a real server, so that the check is exercised on the same paths as the app
function planted(canary: string) {
  return createServer((request, response) => {
    const headers = { "x-planted": canary };
    if (request.url?.includes("_rsc=")) {
      // as the router's fetch for another page: streamed, or cut off half way
      response.writeHead(200, { "content-type": "text/x-component" });
      if (request.url.startsWith("/broken")) {
        response.write("half", () => response.destroy());
      } else {
        response.end(`${canary} `.repeat(3));
      }
    } else if (request.url === "/broken.txt") {
      response.writeHead(200, { "content-type": "text/plain" });
      response.write("half", () => response.destroy());
    } else if (request.url === "/api/redirect") {
      response.writeHead(302, { ...headers, location: "/api/planted" });
      response.end();
    } else if (request.url === "/api/runs/x/events") {
      response.writeHead(200, { "content-type": "text/event-stream" });
      response.end(`data: ${canary}\n\n`);
    } else if (request.url?.startsWith("/api/")) {
      response.writeHead(200, { ...headers, "content-type": "application/json" });
      response.end(JSON.stringify({ planted: canary }));
    } else {
      response.writeHead(200, { ...headers, "content-type": "text/html" });
      response.end(`<p hidden>${canary}</p>`);
    }
  });
}

test("the token check finds a planted token wherever it is", async ({ context }) => {
  const canary = "planted-canary-0123456789";
  const server = planted(canary);
  await new Promise<void>((resolve) => server.listen(0, "127.0.0.1", resolve));
  const { port } = server.address() as AddressInfo;
  const page = await context.newPage();
  const found = blank();
  await watch(page, canary, found);
  await page.goto(`http://127.0.0.1:${port}/`);
  await page.evaluate(async (value) => {
    localStorage.setItem("planted", value);
    sessionStorage.setItem("planted", value);
    document.cookie = `planted=${value}`;
    // eslint-disable-next-line no-console -- the planted leak the check must find
    console.log(value);
    setTimeout(() => {
      throw new Error(value);
    });
    await fetch(`/api/url?t=${value}`, { headers: { authorization: value } });
    await (await fetch("/api/planted")).text();
    await fetch("/api/sent", { method: "POST", headers: { "x-sent": value }, body: value });
    await (await fetch("/api/runs/x/events")).text();
    // a router that stops reading: the browser drops the body, so only the test's copy is left
    await (await fetch("/cancelled?_rsc=1")).body!.cancel();
    // the test aborts what it cannot read, so the page sees this fetch fail
    await fetch("/broken?_rsc=2")
      .then((r) => r.text())
      .catch(() => {});
    // cut off on the path the test does not fetch itself
    await fetch("/broken.txt")
      .then((r) => r.text())
      .catch(() => {});
    await fetch("/api/redirect").catch(() => {});
  }, canary);
  await settle(canary, found);
  server.close();
  const leaks = found.leaked.join("\n");
  for (const place of [
    "header of page",
    "body of page",
    "header of routed",
    "body of routed",
    "event stream",
    "request header",
    "request body",
    "console",
    "console (page error)",
    "url of a request",
    "authorization on",
    "page at",
    "localStorage",
    "sessionStorage",
    "cookie",
    `body of routed http://127.0.0.1:${port}/cancelled?_rsc=1`,
    `unread, so unchecked: http://127.0.0.1:${port}/broken?_rsc=2`,
    `unread, so unchecked: http://127.0.0.1:${port}/broken.txt`,
    `header of routed http://127.0.0.1:${port}/api/redirect`,
    `redirect on http://127.0.0.1:${port}/api/redirect`,
  ]) {
    expect(leaks).toContain(place);
  }
  // the dropped body was read all the same
  expect(leaks).not.toContain(`unread, so unchecked: http://127.0.0.1:${port}/cancelled`);
});
