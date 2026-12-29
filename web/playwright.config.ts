import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "./e2e",
  timeout: 30_000,
  retries: 1,
  use: {
    baseURL: process.env.OPENMATH_BASE_URL || "http://127.0.0.1:8012",
    channel: process.env.OPENMATH_PW_CHANNEL || undefined,
    viewport: { width: 1440, height: 900 },
    headless: true,
    launchOptions: process.platform === "win32"
      ? { ignoreDefaultArgs: ["--headless"], args: ["--headless=new"] }
      : {},
  },
  reporter: [["list"]],
});
