import { test as base, expect } from "@playwright/test";
import { execFileSync } from "node:child_process";
import { existsSync, renameSync } from "node:fs";
import path from "node:path";

export { expect, type Page } from "@playwright/test";

const root = path.resolve(__dirname, "../..");
const python = path.join(root, ".venv", process.platform === "win32" ? "Scripts/python.exe" : "bin/python");

// The shared API runs one test at a time. Each test owns its archive and journal.
export const test = base.extend<{ journal: void }>({
  journal: [async ({}, use, info) => {
    const db = path.join(info.project.outputDir, "active.sqlite3");
    const archive = path.join(info.project.outputDir, "active-archive");
    expect(existsSync(db) || existsSync(archive)).toBe(false);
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
    try {
      await use();
    } finally {
      if (existsSync(db)) renameSync(db, info.outputPath("research.sqlite3"));
      renameSync(archive, info.outputPath("archive"));
    }
  }, { auto: true }],
});
