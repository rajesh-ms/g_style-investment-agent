import { expect, test, type Page } from "./journal";

async function selectArchive(page: Page) {
  await page.goto("/");
  await expect(page.getByText("Synthetic demo", { exact: true })).toBeVisible();
  const source = page.getByRole("combobox", { name: "Source", exact: true });
  await expect(source).toBeVisible();
  await source.selectOption("example-02");
}

async function ask(page: Page, when: string) {
  await page.getByLabel("Decision time (UTC)").fill(when);
  await page.getByRole("button", { name: "Ask", exact: true }).press("Enter");
}

test("archived filings: show original evidence and reopen without the catalog", async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 800 });
  await selectArchive(page);
  await ask(page, "2025-05-03T05:00:00");
  await expect(page.getByText("Historical reconstruction", { exact: true })).toBeVisible();
  await expect(page.getByText("+2.0 percentage points", { exact: true })).toBeVisible();
  await expect(page.getByText("2024-12-31", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Show calculation" }).click();
  for (const division of ["10000000 / 100000000", "15000000 / 125000000"]) {
    await expect(page.getByText(division, { exact: true })).toBeVisible();
  }
  await expect(page.locator(".source code")).toHaveCount(4);
  await page.getByRole("button", { name: "Inspect filings" }).click();
  await expect(page.getByText(/governance disclosures only/)).toBeVisible();
  await expect(page.getByText("9999999902-25-000002", { exact: true })).toBeVisible();
  await expect(page.getByText(/05:00 UTC on the day after/)).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(360);
  const saved = page.url();
  await page.route("**/api/filing-sets", route => route.fulfill({ json: [] }));
  await page.reload();
  await expect(page.getByText("12.0%")).toBeVisible();
  await expect(page).toHaveURL(saved);
  await expect(page.getByText("EXAMPLE-02", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Ask", exact: true })).toBeDisabled();
  await expect(page.getByText("EXAMPLE-01")).toHaveCount(0);
});

test("archived filings: an earlier cutoff and unsupported prompts clear stale evidence", async ({ page }) => {
  await selectArchive(page);
  await ask(page, "2025-05-03T04:59:59");
  await page.getByRole("button", { name: "Inspect filings" }).click();
  await expect(page.getByText("9999999902-25-000001", { exact: true })).toBeVisible();
  await expect(page.getByText(/9999999902-25-000002|governance disclosures/)).toHaveCount(0);
  await ask(page, "2025-02-15T04:59:59");
  await expect(page.getByText("Abstained")).toBeVisible();
  await expect(page.getByText(/12\.0%|9999999902-25-000001/)).toHaveCount(0);
  await page.getByLabel("Research question").fill("Who will win?");
  await ask(page, "2025-05-03T05:00:00");
  await expect(page.getByText("This demo supports operating margin only.")).toBeVisible();
  await expect(page).not.toHaveURL(/\?run=/);
});

test("archived filings: failures never substitute synthetic figures", async ({ page }) => {
  await selectArchive(page);
  await ask(page, "2025-05-03T05:00:00");
  await page.getByRole("button", { name: "Inspect filings" }).click();
  await page.route("**/replay", route => route.fulfill({ status: 409 }));
  await page.getByRole("button", { name: "Show calculation" }).click();
  await expect(page.getByText("Replay could not be verified.")).toBeVisible();
  await expect(page.getByText(/9999999902|12\.0%|20\.0%/)).toHaveCount(0);
  await page.route("**/api/runs", route => route.fulfill({ status: 404 }));
  await ask(page, "2025-03-01T00:00:00");
  await expect(page.getByRole("main").getByRole("alert")).toContainText("archived");
  await expect(page.getByText("EXAMPLE-01")).toHaveCount(0);
});

test("archived filings: a missing saved run clears figures and open citations", async ({ page }) => {
  await selectArchive(page);
  await ask(page, "2025-05-03T05:00:00");
  await page.getByRole("button", { name: "Inspect filings" }).click();
  await expect(page.getByText(/governance disclosures only/)).toBeVisible();
  await page.route("**/replay", route => route.fulfill({ status: 404 }));
  await page.getByRole("button", { name: "Show calculation" }).click();
  await expect(page.getByRole("alert")).toBeVisible();
  await expect(page.getByText(/12\.0%|percentage points|9999999902|governance disclosures/)).toHaveCount(0);
  await expect(page.getByText("Verified", { exact: true })).toHaveCount(0);
});

test("archived filings: no selector when disabled and no automatic fallback on error", async ({ page }) => {
  await page.route("**/api/filing-sets", route => route.fulfill({ json: [] }));
  await page.goto("/");
  await expect(page.getByRole("button", { name: "Ask", exact: true })).toBeEnabled();
  await expect(page.getByRole("combobox", { name: "Source" })).toHaveCount(0);
  await page.route("**/api/filing-sets", route => route.fulfill({ status: 409 }));
  await page.reload();
  await expect(page.getByRole("main").getByRole("alert")).toContainText("catalog");
  await expect(page.getByRole("button", { name: "Ask", exact: true })).toBeDisabled();
});

test("archived filings: retry feedback once and switch back without stale numbers", async ({ page }) => {
  await selectArchive(page);
  await ask(page, "2025-05-03T05:00:00");
  await page.getByRole("button", { name: "Report an issue" }).click();
  await page.getByLabel("Note").fill("Check this fictional filing.");
  await page.route("**/feedback", async route => {
    await route.fetch();
    await route.abort();
  }, { times: 1 });
  await page.getByRole("button", { name: "Send feedback" }).click();
  await page.getByRole("button", { name: "Retry feedback" }).click();
  await expect(page.getByText("1 receipt", { exact: true })).toBeVisible();
  await page.reload();
  await expect(page.getByText("1 receipt", { exact: true })).toBeVisible();
  await page.getByRole("combobox", { name: "Source" }).selectOption("");
  await expect(page.getByText(/12\.0%|EXAMPLE-02|1 receipt/)).toHaveCount(0);
  await expect(page.getByText("Synthetic demo", { exact: true })).toBeVisible();
});

test("archived filings: failed reopen requires an explicit source choice", async ({ page }) => {
  await page.route("**/api/runs/unverified", route => route.fulfill({ status: 409 }));
  await page.goto("/?run=unverified");
  await expect(page.getByText("Replay could not be verified.")).toBeVisible();
  await expect(page.getByText("EXAMPLE-01")).toHaveCount(0);
  await expect(page.getByText("Synthetic demo")).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Ask", exact: true })).toBeDisabled();
  await page.getByRole("combobox", { name: "Source" }).selectOption("example-02");
  await ask(page, "2025-05-03T05:00:00");
  await expect(page.getByText("12.0%")).toBeVisible();
});

test("archived filings: cutoff edits clear the old comparison and note immediately", async ({ page }) => {
  await selectArchive(page);
  await ask(page, "2025-05-03T05:00:00");
  await page.getByRole("button", { name: "Inspect filings" }).click();
  await expect(page.getByText(/governance disclosures only/)).toBeVisible();
  await page.getByLabel("Decision time (UTC)").fill("2025-02-15T04:59:59");
  await expect(page.getByText(/governance disclosures only|12\.0%/)).toHaveCount(0);
  await expect(page).not.toHaveURL(/\?run=/);
});
