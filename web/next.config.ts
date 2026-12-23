import type { NextConfig } from "next";
import { PHASE_DEVELOPMENT_SERVER } from "next/constants";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";

// The development server answers some paths before proxy.ts can check the Host, so a website can
// reach them (ADR-0019). One opens the Node inspector, which is code execution: it is disabled
// before Next loads that route. Another opens any local file in an editor: there is no editor.
createRequire(import.meta.url)("./scripts/no-inspector.cjs");
process.env.REACT_EDITOR = "none";

const config: NextConfig = {
  compress: false, // a compressed event stream arrives in lumps, or not at all
  poweredByHeader: false,
  reactStrictMode: true,
  // no AGENTS.md written into the project, and no MCP endpoint on the development server
  agentRules: false,
  experimental: {
    mcpServer: false,
    agentUpgrade: false,
    agentFeedback: false,
    // with a proxy.ts every body is held in memory first, 10 MB by default; the API takes 4 KB
    proxyClientMaxBodySize: 8192,
  },
  // a lock file higher up must not move the project root
  turbopack: { root: fileURLToPath(new URL(".", import.meta.url)) },
};

export default function configFor(phase: string): NextConfig {
  // the phase says which server this is; NODE_ENV can be inherited from the shell
  if (phase === PHASE_DEVELOPMENT_SERVER && process.env.FAIRRENT_API_TOKEN) {
    throw new Error("the development server must not have FAIRRENT_API_TOKEN: unset it");
  }
  return config;
}
