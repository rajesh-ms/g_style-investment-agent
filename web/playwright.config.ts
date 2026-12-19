import { defineConfig } from "@playwright/test";
import { randomUUID } from "node:crypto";
import path from "node:path";

const root = path.resolve(__dirname, "..");
const python = path.join(root, ".venv", process.platform === "win32" ? "Scripts/python.exe" : "bin/python");
const baseURL = "http://127.0.0.1:3000";

export default defineConfig({
  testDir: "./tests",
  workers: 1,
  timeout: 45_000,
  use: { baseURL, browserName: "chromium" },
  webServer: [
    {
      cwd: root,
      command: `"${python}" -m uvicorn research.api:app --host 127.0.0.1 --port 8000`,
      env: { RESEARCH_DB: path.join(root, "web", "test-results", `${randomUUID()}.sqlite3`) },
      url: "http://127.0.0.1:8000/openapi.json",
      reuseExistingServer: false,
    },
    {
      command: "npm run dev",
      env: { NEXT_TELEMETRY_DISABLED: "1" },
      url: baseURL,
      timeout: 120_000,
      reuseExistingServer: false,
    },
  ],
});
