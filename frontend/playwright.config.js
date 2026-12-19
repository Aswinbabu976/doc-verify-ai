import { defineConfig } from "@playwright/test";
import path from "node:path";

export default defineConfig({
  testDir: "./e2e",
  timeout: 60_000,
  fullyParallel: false,
  projects: [{ name: "chromium", use: { browserName: "chromium" } }],
  use: { baseURL: "http://127.0.0.1:15173", trace: "retain-on-failure" },
  webServer: [
    {
      command: "python -m uvicorn e2e_server:app --app-dir ../backend/tests --host 127.0.0.1 --port 18000",
      url: "http://127.0.0.1:18000/health",
      env: {
        PYTHONPATH: path.resolve("../backend"), DOCVERIFY_E2E: "1",
        MONGODB_URL: process.env.E2E_MONGODB_URL || "mongodb://127.0.0.1:27017/docverify_e2e",
      },
      reuseExistingServer: false,
      timeout: 60_000,
    },
    {
      command: "npm run dev -- --host 127.0.0.1 --port 15173 --strictPort",
      url: "http://127.0.0.1:15173",
      env: { VITE_API_URL: "http://127.0.0.1:18000" },
      reuseExistingServer: false,
    },
  ],
});
