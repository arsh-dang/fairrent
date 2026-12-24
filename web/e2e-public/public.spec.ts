// Public mode in a real browser against the real API and a hosted database (SPEC 15).
import { request as httpRequest } from "node:http";

import { expect, type Page, test } from "@playwright/test";
import axe from "axe-core";

const COOKIE = "__Host-fairrent";

/** Collects policy violations and requests to any other origin. */
function watch(page: Page, origin: string) {
  const bad: string[] = [];
  page.on("console", (message) => {
    if (/content security policy/i.test(message.text())) bad.push(message.text());
  });
  page.on("request", (request) => {
    if (!request.url().startsWith(origin)) bad.push(request.url());
  });
  return bad;
}

async function accessible(page: Page) {
  await page.evaluate(axe.source);
  const found = await page.evaluate(async () => {
    const run = (window as unknown as { axe: typeof axe }).axe;
    return (await run.run(document)).violations.map((violation) => violation.id);
  });
  expect(found).toEqual([]);
}

async function check(page: Page, area: string) {
  await page.getByLabel("Area").fill(area);
  await page.getByLabel("Bedrooms").selectOption("2");
  await page.getByLabel("Type").selectOption("unit");
  await page.getByLabel("Weekly rent").fill("650");
  await page.getByRole("button", { name: "Check rent" }).first().click();
}

test("the landing page sets the visitor's cookie and promises no model", async ({
  page,
  context,
  baseURL,
}) => {
  const bad = watch(page, baseURL!);
  const answer = await page.goto("/");
  expect(answer!.headers()["strict-transport-security"]).toBe("max-age=31536000");
  const cookie = (await context.cookies()).find((c) => c.name === COOKIE)!;
  expect(cookie).toMatchObject({ httpOnly: true, secure: true, sameSite: "Lax", path: "/" });
  await expect(page.getByRole("heading", { name: "Is this rent fair?" })).toBeVisible();
  await expect(page.locator("body")).not.toContainText(/negotiation points|ask for changes/i);
  await expect(page.getByRole("link", { name: "What is kept" })).toBeVisible();
  await accessible(page);
  expect(bad).toEqual([]);
});

test("a check is approved by the person who asked, and is theirs alone", async ({
  page,
  browser,
  baseURL,
}) => {
  const bad = watch(page, baseURL!);
  await page.goto("/");
  await check(page, "2300");
  const approve = page.getByRole("button", { name: "Approve" });
  await expect(approve).toBeVisible({ timeout: 30_000 });
  await expect(page.getByRole("button", { name: "Request changes" })).toHaveCount(0);
  const runId = await page.evaluate(() => Object.values(sessionStorage)[0] as string);

  const stranger = await browser.newContext({ baseURL: baseURL!, ignoreHTTPSErrors: true });
  const other = await stranger.newPage();
  await other.goto("/");
  const refused = await other.evaluate(async (id) => (await fetch(`/api/runs/${id}`)).status, runId);
  expect(refused).toBe(404);
  await stranger.close();

  await accessible(page);
  await approve.click();
  await expect(page.getByText(/the person who asked/)).toBeVisible({ timeout: 30_000 });
  expect(bad).toEqual([]);
});

test("a second tab is taken to the check already running", async ({ context }) => {
  const first = await context.newPage();
  const second = await context.newPage();
  await first.goto("/");
  await second.goto("/");
  await check(first, "2300");
  await expect(first.getByRole("heading", { name: "Checking your rent" })).toBeVisible();
  await check(second, "2300");
  await expect(second.getByText("You already have a check running")).toBeVisible();
  await expect(second.locator("body")).not.toContainText(/RUN_ACTIVE|Code:/);
  await second.getByRole("button", { name: "View" }).click();
  await expect(second.getByRole("button", { name: "Approve" })).toBeVisible({ timeout: 30_000 });
  const ids = await Promise.all(
    [first, second].map((page) => page.evaluate(() => Object.values(sessionStorage)[0])),
  );
  expect(ids[1]).toBe(ids[0]);
});

test("a report lines up with the header", async ({ page }) => {
  for (const width of [390, 900, 1440]) {
    await page.setViewportSize({ width, height: 900 });
    await page.goto("/");
    if (width === 390) await check(page, "2300");
    const title = page.getByRole("heading", { name: "Your rent check" });
    await expect(title).toBeVisible({ timeout: 30_000 });
    await expect(page.getByRole("button", { name: "Approve" })).toBeVisible({ timeout: 30_000 });
    const logo = page.getByRole("banner").getByRole("link", { name: "FairRent" });
    expect((await title.boundingBox())!.x).toBeCloseTo((await logo.boundingBox())!.x, 0);
  }
});

test("an area that is not covered is refused in words", async ({ page }) => {
  await page.goto("/");
  await check(page, "3000");
  await expect(page.getByRole("alert").first()).toContainText("Victoria isn't covered yet");
  await expect(page.getByRole("button", { name: "Approve" })).toHaveCount(0);
});

test("the privacy note and the recorded example can be read", async ({ page, baseURL }) => {
  const bad = watch(page, baseURL!);
  await page.goto("/privacy");
  await expect(page.getByRole("heading", { name: "Privacy" })).toBeVisible();
  await accessible(page);
  await page.goto("/examples");
  await expect(page.getByText("Recorded example").first()).toBeVisible();
  await expect(page.getByRole("heading", { name: "Negotiation points" })).toBeVisible();
  await accessible(page);
  expect(bad).toEqual([]);
});

test("the server itself answers only the public host, and its health path", async () => {
  const ask = (path: string, host: string) =>
    new Promise<number>((done, failed) => {
      const sent = httpRequest({ host: "127.0.0.1", port: 3102, path, headers: { host } }, (got) => {
        got.resume();
        done(got.statusCode!);
      });
      sent.on("error", failed);
      sent.end();
    });
  expect(await ask("/", "127.0.0.1:3102")).toBe(400);
  expect(await ask("/", "evil.example")).toBe(400);
  expect(await ask("/healthz", "evil.example")).toBe(200);
});
