import os from "node:os";
import path from "node:path";
import { defineConfig, devices } from "@playwright/test";

const backendPort = Number(process.env.E2E_BACKEND_PORT ?? 18501);
const frontendPort = Number(process.env.E2E_FRONTEND_PORT ?? 18080);
const backendURL = `http://127.0.0.1:${backendPort}`;
const frontendURL = `http://127.0.0.1:${frontendPort}`;
const e2eDataDir = process.env.SPOORTRACK_E2E_DATA_DIR ?? path.join(os.tmpdir(), "spoortracker-e2e-data");
const reuseExistingServer = !process.env.CI;
const e2eAdminUsername = process.env.E2E_ADMIN_USERNAME ?? "spoortracker-e2e-admin";
const e2eAdminPassword = process.env.E2E_ADMIN_PASSWORD ?? "spoortracker-e2e-password";

export default defineConfig({
  testDir: "./tests/e2e",
  testMatch: "**/*.pw.ts",
  fullyParallel: false,
  forbidOnly: Boolean(process.env.CI),
  retries: process.env.CI ? 1 : 0,
  workers: 1,
  timeout: 90_000,
  reporter: [
    ["list"],
    ["html", { outputFolder: "playwright-report", open: "never" }],
  ],
  outputDir: "test-results",
  use: {
    baseURL: frontendURL,
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    video: "retain-on-failure",
  },
  projects: [
    {
      name: "chromium",
      use: {
        ...devices["Desktop Chrome"],
        viewport: { width: 1366, height: 768 },
      },
    },
  ],
  webServer: [
    {
      command: `python -m uvicorn app.main:app --host 127.0.0.1 --port ${backendPort}`,
      cwd: "./spoortracker-backend",
      env: {
        ...process.env,
        SPOORTRACK_DATA_DIR: e2eDataDir,
        SPOORTRACK_DISABLE_BACKGROUND_JOBS: "true",
        ADMIN_USERNAME: e2eAdminUsername,
        ADMIN_PASSWORD: e2eAdminPassword,
      },
      url: `${backendURL}/health/ready`,
      reuseExistingServer,
      stdout: "pipe",
      stderr: "pipe",
      timeout: 120_000,
    },
    {
      command: `pnpm build && pnpm exec vite preview --host 127.0.0.1 --port ${frontendPort} --strictPort`,
      cwd: ".",
      env: {
        ...process.env,
        VITE_PROXY_TARGET: backendURL,
        VITE_WS_URL: `ws://127.0.0.1:${backendPort}/ws/live-trains`,
      },
      url: frontendURL,
      reuseExistingServer,
      stdout: "pipe",
      stderr: "pipe",
      timeout: 120_000,
    },
  ],
});
