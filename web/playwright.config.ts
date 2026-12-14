import { defineConfig } from "@playwright/test";

// Runs against an already started stack (see README). BASE_URL defaults to the compose address.
export default defineConfig({
  testDir: "e2e",
  timeout: 150_000,
  workers: 1,
  projects: [
    { name: "setup", testMatch: /auth\.setup\.ts/ },
    {
      name: "app",
      testMatch: /review\.spec\.ts/,
      dependencies: ["setup"],
      use: { storageState: ".auth/reviewer.json" },
    },
  ],
  use: {
    baseURL: process.env.BASE_URL ?? "http://localhost:3000",
    launchOptions: process.env.CHROMIUM_PATH
      ? { executablePath: process.env.CHROMIUM_PATH, args: ["--no-sandbox"] }
      : {},
  },
});
