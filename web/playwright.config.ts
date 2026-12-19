import { defineConfig } from "@playwright/test";
import path from "node:path";

const root = path.resolve(__dirname, "..");
const python = path.join(root, ".venv", process.platform === "win32" ? "Scripts/python.exe" : "bin/python");
const baseURL = "http://127.0.0.1:3102";

export default defineConfig({
  testDir: "./tests",
  workers: 1,
  timeout: 45_000,
  use: { baseURL, browserName: "chromium" },
  webServer: [
    {
      cwd: root,
      command: `"${python}" -m uvicorn research.api:app --host 127.0.0.1 --port 8102`,
      env: {
        RESEARCH_DB: path.join(root, "web", "test-results", "active.sqlite3"),
        RESEARCH_ARCHIVE: path.join(root, "web", "test-results", "active-archive"),
        RESEARCH_MARKET: path.join(root, "web", "test-results", "active-archive"),
        RESEARCH_FILING_SET: "example-02",
        RESEARCH_COMPARISON_SETS: "example-02,example-03,example-04",
        RESEARCH_REVIEWS: path.join(root, "fixtures", "filings"),
        RESEARCH_COPILOT_KEY_FILE: "",
        RESEARCH_MODEL: "gpt-6.3-astra",
      },
      url: "http://127.0.0.1:8102/openapi.json",
      reuseExistingServer: false,
    },
    {
      command: "npm run dev -- --port 3102",
      env: { NEXT_TELEMETRY_DISABLED: "1", RESEARCH_API_PORT: "8102" },
      url: baseURL,
      timeout: 120_000,
      reuseExistingServer: false,
    },
  ],
});
