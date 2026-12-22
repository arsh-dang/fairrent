import { afterAll, beforeAll, expect, it } from "vitest";

import { stubServer } from "../scripts/stub-api.mjs";

const server = stubServer();
let base = "";
beforeAll(async () => {
  await new Promise<void>((done) => server.listen(0, "127.0.0.1", done));
  base = `http://127.0.0.1:${(server.address() as { port: number }).port}`;
});
afterAll(() => void server.close());

const ID = "6f1c2f0e-8a57-4b8e-9b0c-2c2f4b1f7a11";

it("answers the four routes with made-up data", async () => {
  const made = await fetch(`${base}/runs`, { method: "POST", body: "{}" });
  expect(made.status).toBe(202);
  const run = (await (await fetch(`${base}/runs/${ID}`)).json()) as Record<string, unknown>;
  expect(run.status).toBe("awaiting_approval");
  expect(run.view).toBeTruthy();
  const stream = await fetch(`${base}/runs/${ID}/events`);
  expect(stream.headers.get("content-type")).toBe("text/event-stream");
  expect(await stream.text()).toContain('"status":"awaiting_approval"');
  const decided = await fetch(`${base}/runs/${ID}/decision`, { method: "POST", body: "{}" });
  expect(decided.status).toBe(200);
});

it("answers create and revise as the API does", async () => {
  const made = await fetch(`${base}/runs`, { method: "POST", headers: { "idempotency-key": ID } });
  expect([made.status, await made.json()]).toEqual([202, { run_id: ID, status: "running" }]);
  const revised = await fetch(`${base}/runs/${ID}/decision`, {
    method: "POST",
    body: JSON.stringify({ decision: "revise", draft_version: 1, notes: "shorter" }),
  });
  expect([revised.status, await revised.json()]).toEqual([202, { run_id: ID, status: "running" }]);
});
