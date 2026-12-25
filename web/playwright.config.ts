import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "./e2e",
  timeout: 30_000,
  retries: 1,
  use: {
    baseURL: process.env.OPENMATH_BASE_URL || "http://127.0.0.1:8012",
    viewport: { width: 1440, height: 900 },
    headless: true,
  },
  reporter: [["list"]],
});
