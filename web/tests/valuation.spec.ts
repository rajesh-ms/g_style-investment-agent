import { expect, test, type Page } from "./journal";

const route = "/?tool=valuation";
const action = (page: Page, name: string) => page.getByRole("button", { name, exact: true });
const result = (page: Page) => page.getByRole("region", { name: "Valuation results" });
const catalog = "**/api/desk/market/catalog";

async function example(page: Page) {
  await page.goto(route);
  await action(page, "Load fictional example").click();
  await expect(page.getByRole("combobox", { name: "Symbol", exact: true })).toHaveValue("EXAMPLE-02");
}

test("a failed valuation catalog can be retried and only an empty catalog prompts an import", async ({ page }) => {
  await page.route(catalog, r => r.fulfill({ status: 409 }));
  await page.goto(route);
  const alert = page.getByRole("main").getByRole("alert");
  const empty = page.getByText(/No reviewed prices/);
  await expect(alert).toContainText(/market catalog.*archive/i);
  await expect(empty).toHaveCount(0);
  await expect(action(page, "Review valuation")).toBeDisabled();
  await page.unroute(catalog);
  await action(page, "Retry market catalog").press("Enter");
  await action(page, "Load fictional example").click();
  await action(page, "Review valuation").click();
  await expect(page.getByRole("region", { name: "Valuation preview" })).toBeVisible();
  await expect(alert).toHaveCount(0);

  await page.route(catalog, r => r.fulfill({ json: { feeds: [] } }));
  await page.reload();
  await expect(empty).toBeVisible();
  await expect(alert).toHaveCount(0);
  await expect(action(page, "Review valuation")).toBeDisabled();
});

test("a saved valuation opens before the catalog responds and survives a network error", async ({ page }) => {
  await example(page);
  await action(page, "Review valuation").click();
  await action(page, "Confirm valuation").click();
  await expect(result(page)).toBeVisible();
  const gate = Promise.withResolvers<void>();
  await page.route(catalog, async r => { await gate.promise; await r.abort(); });
  await page.reload();
  await expect(result(page)).toContainText("81.82");
  gate.resolve();
  await expect(page.getByRole("main").getByRole("alert")).toContainText(/market catalog.*server/i);
  await action(page, "Replay valuation").click();
  await expect(result(page).getByRole("status")).toContainText(/replay matched/i);
  await action(page, "Change scenario").click();
  await expect(action(page, "Review valuation")).toBeDisabled();
  await page.unroute(catalog);
  await action(page, "Retry market catalog").click();
  await expect(action(page, "Review valuation")).toBeEnabled();
});

test("review real inputs, stress a saved valuation at the same close and reopen both runs", async ({ page }) => {
  await example(page);
  await action(page, "Review valuation").press("Enter");
  const preview = page.getByRole("region", { name: "Valuation preview" });
  await expect(preview).toContainText(/EXAMPLE-02.*2025-05-02.*100/);
  await expect(preview).toContainText("2025-05-02 22:00:00 UTC");
  await page.getByLabel("Year 1 cash flow").fill("110");
  await expect(preview).toHaveCount(0);
  await action(page, "Review valuation").click();
  await expect(preview).toContainText("110");
  await action(page, "Confirm valuation").press("Enter");
  await expect(result(page)).toContainText("100.91");
  const original = page.url();
  expect(original).toMatch(/\?tool=valuation&record=[\da-f-]+$/);

  await action(page, "Change scenario").press("Enter");
  await expect(result(page)).toHaveCount(0);
  await expect(page.getByLabel("Year 1 cash flow")).toBeDisabled();
  await page.getByLabel("Rate shock").fill("0");
  await page.getByLabel("Demand change").fill("-10");
  await action(page, "Review valuation").click();
  await action(page, "Confirm valuation").click();
  await expect(result(page)).toContainText("90.91");
  expect(page.url()).not.toBe(original);
  await page.reload();
  await expect(result(page)).toContainText(/Reference price.*100/);
  await expect(result(page)).toContainText(/Break-even demand.*-0\.91%/);
  await expect(result(page)).toContainText("0.909091");
  await action(page, "Replay valuation").press("Enter");
  await expect(result(page).getByRole("status")).toContainText(/replay matched/i);
  await page.getByRole("link", { name: "Open parent valuation" }).click();
  await expect(page).toHaveURL(original);
  await expect(result(page)).toContainText("100.91");
  await expect(result(page)).not.toContainText("90.91");
});

test("a stale close blocks review without discarding the draft on a phone", async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 800 });
  await example(page);
  await page.getByLabel("Price session").fill("2025-05-01");
  await action(page, "Review valuation").click();
  await expect(page.getByRole("main").getByRole("alert")).toContainText(/session/i);
  await expect(action(page, "Confirm valuation")).toHaveCount(0);
  await expect(page.getByLabel("Year 1 cash flow")).toHaveValue("100");
  await page.getByLabel("Price session").fill("2025-05-02");
  await action(page, "Review valuation").click();
  await action(page, "Confirm valuation").click();
  await result(page).getByText("Price evidence", { exact: true }).click();
  await expect(result(page)).toContainText("Example Exchange");
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(360);
});

test("choosing a feed preserves manually entered cash flows", async ({ page }) => {
  await page.goto(route);
  await page.getByLabel("Year 1 cash flow").fill("137.25");
  await page.getByRole("combobox", { name: "Price feed", exact: true }).selectOption("example-eod");
  await expect(page.getByLabel("Year 1 cash flow")).toHaveValue("137.25");
  await expect(page.getByRole("combobox", { name: "Symbol", exact: true })).toHaveValue("");
});

test("a lost receipt retries the same submission; failed replay removes the saved answer", async ({ page }) => {
  await example(page);
  await action(page, "Review valuation").click();
  const endpoint = "**/api/desk/valuations";
  await page.route(endpoint, async route => {
    const response = await route.fetch();
    expect(response.status()).toBe(201);
    await route.abort();
  }, { times: 1 });
  const first = page.waitForRequest(endpoint);
  await action(page, "Confirm valuation").click();
  const retry = page.waitForRequest(endpoint);
  await action(page, "Retry valuation").click();
  expect((await retry).postDataJSON()).toEqual((await first).postDataJSON());
  await expect(result(page)).toContainText("81.82");
  await page.route("**/api/desk/studies/*/replay", route => route.fulfill({ status: 409 }));
  await action(page, "Replay valuation").click();
  await expect(page.getByRole("main").getByRole("alert")).toContainText(/could not be verified/i);
  await expect(result(page)).toHaveCount(0);
});
