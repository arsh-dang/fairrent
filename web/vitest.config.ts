import react from "@vitejs/plugin-react";
import { fileURLToPath } from "node:url";
import { defineConfig } from "vitest/config";

const path = (relative: string) => fileURLToPath(new URL(relative, import.meta.url));

export default defineConfig({
  plugins: [react()],
  resolve: {
    alias: { "@": path("./src"), "server-only": path("./tests/empty.ts") },
  },
  test: { include: ["tests/**/*.test.{ts,tsx}"] },
});
