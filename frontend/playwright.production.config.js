import { defineConfig } from "@playwright/test";
export default defineConfig({
  testDir: "./tests",
  testMatch: ["mobile-layout.spec.js", "production-isolation.spec.js"],
  globalSetup: "./tests/static-server.js",
  metadata: { staticDirectory: "dist-production", port: 5176 },
  use: {
    baseURL: "http://127.0.0.1:5176",
    launchOptions: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE ? { executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE } : {},
  },
});

