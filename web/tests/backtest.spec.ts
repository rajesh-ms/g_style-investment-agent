import { expect, test, type Page } from "./journal";

const button = (page: Page, name: string) => page.getByRole("button", { name, exact: true });
const result = (page: Page) => page.getByRole("region", { name: "Simulation record" });

async function reserve(page: Page) {
  await page.goto("/?tool=backtest");
  await button(page, "Load fictional example").press("Enter");
  await expect(page.getByLabel("First holdout session")).toHaveValue("2025-03-31");
  await button(page, "Freeze intervals").press("Enter");
  await expect(page.getByLabel("Rule name")).toHaveValue("Fictional margin change");
}

test("edit, review and reconcile a saved simulation with the reviewed market feed", async ({ page }) => {
  await reserve(page);
  await button(page, "Preview trial").press("Enter");
  const preview = page.getByRole("region", { name: "Simulation preview" });
  await expect(preview).toContainText("2025-02-03");
  await page.getByLabel("Starting cash (USD)").fill("1000");
  await expect(preview).toHaveCount(0);
  await button(page, "Preview trial").click();
  await expect(preview).toContainText("1000");
  await button(page, "Confirm simulation").press("Enter");
  await expect(page).toHaveURL(/\?tool=backtest&record=[\da-f-]+$/);
  const ledger = result(page).getByRole("table", { name: "Strategy ledger" });
  // EXAMPLE-02 opens at 92; ten shares + $1 leaves $79.
  await expect(ledger.getByRole("row", { name: /2025-02-03.*buy.*EXAMPLE-02.*10.*92.*79\.00/i })).toBeVisible();
  await expect(result(page).getByRole("table", { name: "Benchmark ledger" })).toContainText("EXAMPLE-INDEX");
  await page.reload();
  await expect(result(page)).toContainText(/simulation only/i);
  await button(page, "Replay simulation").click();
  await expect(result(page)).toContainText("Replay matched");
});

test("reject a variant, lock another and distinguish later exploration on a phone", async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 800 });
  await reserve(page);
  await button(page, "Preview trial").click();
  await page.getByLabel("Rejection reason").fill("Fee too low");
  await button(page, "Reject variant").click();
  await expect(page.getByRole("region", { name: "Trial history" })).toContainText("Fee too low");
  await page.getByLabel("Rule version").fill("2");
  await page.getByLabel("Fixed fee (USD)").fill("2");
  await button(page, "Preview trial").click();
  await button(page, "Confirm simulation").click();
  await button(page, "Lock this rule").click();
  await button(page, "Preview holdout").click();
  await expect(result(page)).toHaveCount(0);
  await button(page, "Consume holdout once").click();
  await expect(result(page)).toContainText("Locked holdout");
  await page.reload();
  await expect(button(page, "Consume holdout once")).toHaveCount(0);
  await button(page, "Explore already seen interval").click();
  await page.getByLabel("Rule version").fill("3");
  await button(page, "Preview trial").click();
  await button(page, "Confirm simulation").click();
  await expect(result(page)).toContainText("Already seen");
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(360);
});
