// Which requests this server answers (ADR-0019). It listens on loopback only, but a page on
// another site can still aim the browser here, or point its own domain name at 127.0.0.1. So the
// Host must be one of ours, and a write must come from our own origin.

export function allowedHost(host: string | null): boolean {
  const port = process.env.FAIRRENT_WEB_PORT;
  return Boolean(port) && (host === `127.0.0.1:${port}` || host === `localhost:${port}`);
}

export function sameOrigin(request: Request): boolean {
  const origin = request.headers.get("origin");
  const site = request.headers.get("sec-fetch-site");
  if (site && site !== "same-origin" && site !== "none") return false;
  if (!origin) return request.method === "GET";
  return origin === `http://${request.headers.get("host")}`;
}
