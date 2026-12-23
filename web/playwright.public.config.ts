import { defineConfig } from "@playwright/test";

// public mode (SPEC 15): its own stack, behind a stand-in for the platform's TLS proxy
export default defineConfig({
  testDir: "./e2e-public",
  outputDir: "./test-results/public",
  workers: 1,
  retries: 0,
  reporter: "list",
  use: { baseURL: "https://localhost:3443", ignoreHTTPSErrors: true },
  webServer: {
    command: "uv run python ../tests/e2e_public_stack.py",
    url: "https://localhost:3443/healthz",
    ignoreHTTPSErrors: true,
    reuseExistingServer: false,
    timeout: 120_000,
    gracefulShutdown: { signal: "SIGTERM", timeout: 15_000 },
  },
});
