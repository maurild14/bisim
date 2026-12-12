import { defineConfig } from "@playwright/test";
export default defineConfig({
  testDir: "./tests",
  workers: 1,
  reporter: "list",
  timeout: 65000,
  expect: { timeout: 15000 },
  use: {
    browserName: "chromium",
    locale: "en-US",
    trace: "off",
    screenshot: "off",
    video: "off",
    viewport: { width: 1220, height: 760 },
  },
});
