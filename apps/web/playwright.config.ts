import { defineConfig } from "@playwright/test";

const pythonCommand =
  process.platform === "win32" ? "../../.venv/Scripts/python.exe" : "python";

export default defineConfig({
  testDir: "./tests/e2e",
  fullyParallel: false,
  workers: 1,
  reporter: "line",
  timeout: 30_000,
  use: {
    baseURL: "http://127.0.0.1:3000",
    channel: process.env.CI ? undefined : "chrome",
    headless: true,
    trace: "retain-on-failure",
  },
  webServer: [
    {
      command: `${pythonCommand} -m uvicorn app.main:app --app-dir ../api --host 127.0.0.1 --port 8000`,
      port: 8000,
      reuseExistingServer: !process.env.CI,
      timeout: 60_000,
    },
    {
      command: "npm run dev -- --hostname 127.0.0.1",
      port: 3000,
      reuseExistingServer: !process.env.CI,
      timeout: 60_000,
    },
  ],
});
