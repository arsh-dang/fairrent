import { tmpdir } from "node:os";
import { join } from "node:path";

import { defineConfig } from "@playwright/test";

// where the stack writes how to reach it; the workers read the same variable
process.env.FAIRRENT_E2E_STATE ??= join(tmpdir(), "fairrent-e2e-state.json");

export default defineConfig({
  testDir: "./e2e",
  outputDir: "./test-results",
  workers: 1, // one stack, and the API allows ten new runs an hour
  retries: 0,
  reporter: "list",
  use: { baseURL: "http://127.0.0.1:3101" },
  webServer: {
    command: "uv run python ../tests/e2e_stack.py",
    url: "http://127.0.0.1:3101",
    reuseExistingServer: false,
    timeout: 120_000,
    gracefulShutdown: { signal: "SIGTERM", timeout: 15_000 },
    env: { FAIRRENT_E2E_STATE: process.env.FAIRRENT_E2E_STATE },
  },
});
