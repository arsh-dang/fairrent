// A stand-in for `fairrent serve` while working on the screens: the four routes, made-up data, no
// token and nothing kept. Run `pnpm stub` beside `pnpm dev`.
import { createServer } from "node:http";
import { pathToFileURL } from "node:url";

const view = {
  subject: "2-bedroom unit, postcode 0000 (made-up data)",
  asking: "$520",
  basis: "record",
  basis_label: "individual bond lodgements",
  records: "42",
  median: "$500",
  gap: "$20 (4.0%) above the median",
  verdict: "within",
  verdict_text: "The asking rent of $520 is within the middle half of recent matching records.",
  percentile: "55",
  fair_range: "$460 to $560",
  nearby_cheaper: [{ area: "0001", median: "$470", cheaper_by: "$30" }],
  nearby_compared: true,
  sections: [{ title: "What this means", lines: ["This is placeholder text from the stub."] }],
  caveats: ["Made-up data for building screens."],
  sources: ["Stub data, not real rents."],
};

export function stubServer() {
  return createServer((request, response) => {
    const send = (status, body) => {
      response.writeHead(status, { "content-type": "application/json" });
      response.end(JSON.stringify(body));
    };
    const [, runs, id, action] = (request.url ?? "").split("/");
    if (runs !== "runs") return send(404, { error: { code: "NOT_FOUND" } });
    if (request.method === "POST" && !id) {
      const run_id = request.headers["idempotency-key"] ?? "00000000-0000-4000-8000-000000000000";
      return send(202, { run_id, status: "running" });
    }
    if (request.method === "POST" && action === "decision") {
      let body = "";
      request.on("data", (chunk) => (body += chunk));
      return request.on("end", () => {
        const revise = body.includes('"revise"');
        const rejected = body.includes('"reject"');
        const status = revise ? "running" : rejected ? "rejected_by_human" : "approved";
        send(revise ? 202 : 200, { run_id: id, status });
      });
    }
    if (action === "events") {
      response.writeHead(200, { "content-type": "text/event-stream" });
      for (const [status, step] of [
        ["running", "understand_request"],
        ["running", "gather_data"],
        ["awaiting_approval", "human_approval"],
      ]) {
        response.write(`data: ${JSON.stringify({ status, step })}\n\n`);
      }
      return response.end();
    }
    send(200, {
      run_id: id,
      status: "awaiting_approval",
      reason_code: null,
      missing: [],
      usage: { llm_calls: 1, tokens_total: 0, cost_usd: 0, active_s: 0 },
      expires_at: "2030-01-01T00:00:00+00:00",
      draft: "Made-up draft from the stub.",
      draft_version: 1,
      revisions_left: 2,
      view,
      report: null,
      approval_stamp: null,
    });
  });
}

if (import.meta.url === pathToFileURL(process.argv[1] ?? "").href) {
  stubServer().listen(8787, "127.0.0.1", () => {
    console.log("stub API on http://127.0.0.1:8787 (made-up data)");
  });
}
