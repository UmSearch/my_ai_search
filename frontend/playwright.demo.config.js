import { defineConfig } from "@playwright/test";
export default defineConfig({
  testDir: "./tests",
  testMatch: "demo.spec.js",
  workers: 1,
  timeout: 90000,
  globalSetup: "./tests/static-server.js",
  metadata: { staticDirectory: "dist", port: 5175 },
  use: {
    actionTimeout: 15000,
    screenshot: "only-on-failure",
    baseURL: "http://127.0.0.1:5175",
    launchOptions: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE ? { executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE } : {},
  },
});

