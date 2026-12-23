// The only code that holds the API token. It forwards the four API routes to the local API, adds
// the bearer header, and passes nothing else through in either direction (ADR-0019).
import "server-only";

import { allowedHost, publicMode, sameOrigin } from "@/lib/guard";
import { clientAddress, visitorOf } from "@/lib/server/visitor";

const MAX_BODY_BYTES = 4096;
const TIMEOUT_MS = 30_000;
const RUN_ID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const SENT = ["content-type", "idempotency-key"];
const RETURNED = ["content-type", "retry-after"];
const ANSWERS = ["application/json", "text/event-stream"];

const BUSY_RETRY_S = 10;
const BODY_MS = 5_000;

function refuse(status: number, code: string): Response {
  // the code and nothing else: no path, header, body or cause (ADR-0019)
  // eslint-disable-next-line no-console
  console.warn(`proxy: ${status} ${code}`);
  return Response.json({ error: { code } }, { status, headers: { "cache-control": "no-store" } });
}

/** The body; or why there is none. Stops at the size the API accepts and after `BODY_MS`, so a
 * sender that trickles cannot hold one of the server's places. */
async function smallBody(
  request: Request,
): Promise<Uint8Array<ArrayBuffer> | "too large" | "too slow"> {
  const chunks: Uint8Array[] = [];
  let size = 0;
  const reader = request.body?.getReader();
  let late = false;
  const deadline = setTimeout(() => {
    late = true;
    void reader?.cancel().catch(() => {}); // ends the pending read
  }, BODY_MS);
  try {
    while (reader) {
      const { done, value } = await reader.read();
      if (done) break;
      size += value.byteLength;
      if (size > MAX_BODY_BYTES) {
        void reader.cancel().catch(() => {});
        return "too large";
      }
      chunks.push(value);
    }
  } finally {
    clearTimeout(deadline);
  }
  if (late) return "too slow";
  const whole = new Uint8Array(size);
  let offset = 0;
  for (const chunk of chunks) {
    whole.set(chunk, offset);
    offset += chunk.byteLength;
  }
  return whole;
}

export async function forward(
  request: Request,
  route: { id?: string; action?: "decision" | "events" },
): Promise<Response> {
  if (!allowedHost(request.headers.get("host"))) return refuse(400, "BAD_HOST");
  if (!sameOrigin(request)) return refuse(403, "BAD_ORIGIN");
  if (route.id !== undefined && !RUN_ID.test(route.id)) return refuse(404, "NOT_FOUND");

  const token = process.env.FAIRRENT_API_TOKEN;
  const port = Number(process.env.FAIRRENT_API_PORT);
  // the development server holds no token (it talks to the stub API); any other must have one
  const dev = process.env.NODE_ENV === "development";
  if (dev ? token : !token) return refuse(503, "API_DOWN");
  if (!Number.isInteger(port) || port <= 0) return refuse(503, "API_DOWN");

  const headers = new Headers(token ? { authorization: `Bearer ${token}` } : {});
  if (publicMode()) {
    // built here every time: the browser's own headers of these names are never copied
    const visitor = visitorOf(request.headers);
    const address = clientAddress(request.headers);
    if (visitor) headers.set("x-fairrent-visitor", visitor);
    if (address) headers.set("x-fairrent-address", address);
  }
  let body: Uint8Array<ArrayBuffer> | undefined;
  if (request.method === "POST") {
    if (!request.headers.get("content-type")?.startsWith("application/json")) {
      return refuse(415, "UNSUPPORTED_MEDIA_TYPE");
    }
    const read = await smallBody(request);
    if (read === "too large") return refuse(413, "TOO_LARGE");
    if (read === "too slow") return refuse(408, "TOO_SLOW");
    body = read;
    for (const name of SENT) {
      const value = request.headers.get(name);
      if (value) headers.set(name, value);
    }
  }

  const path = ["/runs", route.id, route.action].filter(Boolean).join("/");
  // a stream stays open until the browser leaves; anything else also has a time limit
  const signal =
    route.action === "events"
      ? request.signal
      : AbortSignal.any([request.signal, AbortSignal.timeout(TIMEOUT_MS)]);
  let answer: Response;
  try {
    answer = await fetch(`http://127.0.0.1:${port}${path}`, {
      method: request.method,
      headers,
      body,
      signal,
      redirect: "error",
      cache: "no-store",
    });
  } catch {
    return refuse(503, "API_DOWN"); // the cause may quote the request, so it goes nowhere
  }
  const kind = answer.headers.get("content-type") ?? "";
  if (!ANSWERS.some((accepted) => kind.startsWith(accepted))) {
    // the API's own cap on connections answers in plain text: it is busy, not gone
    if (answer.status !== 503) return refuse(503, "API_DOWN");
    const busy = refuse(503, "SERVER_BUSY");
    busy.headers.set("retry-after", String(BUSY_RETRY_S));
    return busy;
  }

  const returned = new Headers({ "cache-control": "no-store" });
  for (const name of RETURNED) {
    const value = answer.headers.get(name);
    if (value) returned.set(name, value);
  }
  return new Response(answer.body, { status: answer.status, headers: returned });
}
