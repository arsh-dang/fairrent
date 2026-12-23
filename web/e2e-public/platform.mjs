// Stands in for the hosting platform's proxy in the public browser tests: it ends TLS, sets the
// client address header over whatever the visitor sent, and passes everything else on.
import { readFileSync } from "node:fs";
import { request } from "node:http";
import { createServer } from "node:https";
import { join } from "node:path";

const [folder, tlsPort, webPort] = process.argv.slice(2);

createServer(
  { key: readFileSync(join(folder, "key.pem")), cert: readFileSync(join(folder, "cert.pem")) },
  (incoming, outgoing) => {
    const headers = { ...incoming.headers, "fly-client-ip": "203.0.113.7" };
    const upstream = request(
      { host: "127.0.0.1", port: Number(webPort), method: incoming.method, path: incoming.url, headers },
      (answer) => {
        outgoing.writeHead(answer.statusCode ?? 502, answer.headers);
        answer.pipe(outgoing);
      },
    );
    upstream.on("error", () => {
      if (!outgoing.headersSent) outgoing.writeHead(502);
      outgoing.end();
    });
    outgoing.on("close", () => upstream.destroy());
    incoming.pipe(upstream);
  },
).listen(Number(tlsPort), "127.0.0.1");
