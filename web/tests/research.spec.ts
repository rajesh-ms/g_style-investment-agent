import { expect, test, type Page } from "@playwright/test";
import { existsSync, renameSync } from "node:fs";
import path from "node:path";

const question = "How did operating margin change?";

test.beforeEach(async ({}, info) => {
  const db = path.join(info.project.outputDir, "active.sqlite3");
  expect(existsSync(db), "Every test starts with a fresh journal").toBe(false);
});

// One worker. The API closes each connection before responding, so the next
// scenario gets a fresh database while a failed test keeps its own evidence.
test.afterEach(async ({}, info) => {
  const db = path.join(info.project.outputDir, "active.sqlite3");
  if (existsSync(db)) renameSync(db, info.outputPath("research.sqlite3"));
});

async function ask(page: Page, text = question) {
  const box = page.getByRole("textbox", { name: "Research question" });
  await box.fill(text);
  await box.press("Enter");
}

test("inspect evidence, report once and reopen the saved research run offline", async ({ page }) => {
  const external: string[] = [];
  await page.route("**/*", route => {
    const url = new URL(route.request().url());
    if (url.hostname === "127.0.0.1") return route.continue();
    external.push(url.hostname);
    return route.abort();
  });
  await page.goto("/");
  await expect(page.getByText("Synthetic demo", { exact: true })).toBeVisible();
  await ask(page);
  await expect(page).toHaveURL(/\?run=[\da-f-]+$/);
  const saved = page.url();
  for (const text of ["18.0%", "20.0%", "+2.0 percentage points", "No cause established from these figures."]) {
    await expect(page.getByText(text, { exact: true })).toBeVisible();
  }

  await page.getByRole("button", { name: "Show calculation" }).click();
  for (const text of ["18 / 100", "25 / 125", "sample:FY1#/revenue", "sample:FY1#/operating_income",
    "sample:FY2#/revenue", "sample:FY2#/operating_income"]) {
    await expect(page.getByText(text, { exact: true })).toBeVisible();
  }
  await page.getByRole("button", { name: "Report an issue" }).click();
  await page.getByLabel("Category").selectOption("missing_evidence");
  await page.getByLabel("Note").fill("Please explain what caused this change.");
  await page.getByRole("button", { name: "Send feedback" }).click();
  await expect(page.getByText("Feedback received", { exact: true })).toBeVisible();
  await page.reload();
  await expect(page.getByText("20.0%", { exact: true })).toBeVisible();
  await expect(page).toHaveURL(saved);
  await expect(page.getByText("1 receipt", { exact: true })).toBeVisible();
  expect(external).toEqual([]);
});

test("early cutoff clears metrics; unsupported prompts never create runs", async ({ page }) => {
  let posts = 0;
  page.on("request", req => {
    if (req.method() === "POST" && req.url().endsWith("/api/runs")) posts++;
  });
  await page.goto("/");
  await ask(page, "  HOW   did operating margin change ");
  await expect(page.getByText("20.0%")).toBeVisible();
  await page.getByLabel("Decision time (UTC)").fill("2026-02-01T14:59:59");
  await ask(page);
  await expect(page.getByText(/not yet available/i)).toBeVisible();
  await expect(page.getByText(/20\.0%|18\.0%|percentage points/)).toHaveCount(0);
  await ask(page, "Which stock will double?");
  await expect(page.getByText("This demo supports operating margin only.")).toBeVisible();
  expect(posts).toBe(2);
  await expect(page).not.toHaveURL(/\?run=/);
});

test("replay mismatch hides all metrics and locators", async ({ page }) => {
  await page.goto("/");
  await ask(page);
  await page.getByRole("button", { name: "Show calculation" }).click();
  await expect(page.getByText("18 / 100")).toBeVisible();
  await page.getByRole("button", { name: "Hide calculation" }).click();
  await page.route("**/replay", route => route.fulfill({ status: 409, json: { detail: "Mismatch" } }));
  await page.getByRole("button", { name: "Show calculation" }).click();
  await expect(page.getByText("Replay could not be verified.")).toBeVisible();
  await expect(page.getByText(/20\.0%|18\.0%|sample:FY/)).toHaveCount(0);
});

test("lost receipt retries reuse the submission ID on a narrow display", async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 780 });
  await page.goto("/");
  await ask(page);
  await page.getByRole("button", { name: "Report an issue" }).click();
  await page.getByLabel("Note").fill("Could you show the evidence?");
  await page.route("**/feedback", async route => {
    await route.fetch();
    await route.abort();
  }, { times: 1 });
  await page.getByRole("button", { name: "Send feedback" }).click();
  await expect(page.getByText(/Receipt not confirmed/)).toBeVisible();
  await page.getByLabel("Note").fill("  Could you show the evidence?  ");
  await page.getByRole("button", { name: "Retry feedback" }).click();
  await expect(page.getByText("1 receipt", { exact: true })).toBeVisible();
  await page.reload();
  await expect(page.getByText("1 receipt", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Show calculation" }).click();
  await expect(page.getByText("sample:FY2#/operating_income")).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(360);
});

test("a delayed receipt list cannot overwrite a new receipt", async ({ page }) => {
  await page.goto("/");
  await ask(page);
  const report = async (note: string) => {
    await page.getByRole("button", { name: "Report an issue" }).click();
    await page.getByLabel("Note").fill(note);
    await page.getByRole("button", { name: "Send feedback" }).click();
    await expect(page.getByText("Feedback received", { exact: true })).toBeVisible();
  };
  await report("First report");
  let release!: () => void;
  let captured!: () => void;
  const pending = new Promise<void>(resolve => { release = resolve; });
  const started = new Promise<void>(resolve => { captured = resolve; });
  await page.route("**/feedback", async route => {
    if (route.request().method() !== "GET") return route.continue();
    const response = await route.fetch();
    captured();
    await pending;
    await route.fulfill({ response });
  });
  await page.reload();
  await started;
  await report("Second report");
  release();
  await expect(page.getByText("2 receipts", { exact: true })).toBeVisible();
});

test("asking another question protects an unsent note", async ({ page }) => {
  await page.goto("/");
  await ask(page);
  await page.getByRole("button", { name: "Report an issue" }).click();
  const saved = page.url();
  await page.getByLabel("Note").fill("Check the source for FY1.");
  page.once("dialog", dialog => dialog.dismiss());
  await ask(page, "Anything else?");
  await expect(page.getByLabel("Note")).toHaveValue("Check the source for FY1.");
  await expect(page).toHaveURL(saved);
  page.once("dialog", dialog => dialog.accept());
  await ask(page, "Anything else?");
  await expect(page.getByText("This demo supports operating margin only.")).toBeVisible();
});
