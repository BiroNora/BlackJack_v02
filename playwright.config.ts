import { defineConfig, devices } from "@playwright/test";

const BASE_URL = "http://localhost:5173";

export default defineConfig({
  testDir: "./my_app/tests/e2e",
  fullyParallel: true,
  workers: 1,
  reporter: "list",
  use: {
    baseURL: BASE_URL,
    trace: "on-first-retry",
  },
  webServer: [
    {
      command: ".venv\\Scripts\\python.exe run.py",
      port: 5000,
      reuseExistingServer: false,
      env: {
        APP_ENV: "test",
      },
    },
    {
      command: "npm run dev --prefix my_app/react",
      url: BASE_URL,
      reuseExistingServer: false,
    },
  ],
  projects: [
    {
      name: "chromium",
      use: { ...devices["Desktop Chrome"] },
    },
  ],
});
