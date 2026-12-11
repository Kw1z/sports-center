import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "./e2e",
  fullyParallel: false,
  workers: 1,
  use: { baseURL: process.env.BLUEPULSE_E2E_URL, locale: "ru-RU", timezoneId: "Europe/Moscow" },
  reporter: "list",
  outputDir: "test-results",
});
