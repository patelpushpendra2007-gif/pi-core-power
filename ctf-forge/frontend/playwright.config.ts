import { defineConfig } from "@playwright/test";

// Needs the test stack; see README, "Browser tests".
export default defineConfig({
  testDir: "./e2e",
  timeout: 60_000,
  workers: 1,
  use: { baseURL: process.env.FORGE_URL || "http://localhost:8090", viewport: { width: 1440, height: 900 }, screenshot: "only-on-failure" },
});
