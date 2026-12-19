import { test as base } from "@playwright/test";
import { execFileSync } from "node:child_process";
import { randomUUID } from "node:crypto";
import path from "node:path";

export { expect, type Page } from "@playwright/test";

const root = path.resolve(__dirname, "../..");
const python = path.join(root, ".venv", process.platform === "win32" ? "Scripts/python.exe" : "bin/python");

// A last background read can outlive its page. Never reuse a test's database name.
export const test = base.extend<{ journal: string }>({
  journal: [async ({ context, baseURL }, use, info) => {
    const identity = randomUUID().replaceAll("-", "");
    const folder = path.join(root, "web", "test-results", identity);
    const archive = path.join(folder, "archive");
    const sets = /comparison|learning/.test(info.file) ? ["example-02", "example-03", "example-04"] : ["example-02"];
    for (const id of sets) {
      execFileSync(python, [
        "-m", "research.filings", "import", `fixtures/filings/${id}/manifest.json`, "--archive", archive,
      ], { cwd: root });
    }
    if (/valuation|portfolio|setup|outcome|backtest|learning/.test(info.file)) {
      execFileSync(python, [
        "-m", "research.market", "import", "fixtures/market/manifest.json", "--archive", archive,
      ], { cwd: root });
    }
    await context.addCookies([{ name: "test_journal", value: identity, url: baseURL!, httpOnly: true }]);
    await use(path.join(folder, "research.sqlite3"));
  }, { auto: true }],
});
