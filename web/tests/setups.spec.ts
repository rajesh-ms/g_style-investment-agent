import { expect, test, type Page } from "./journal";

const button = (page: Page, name: string) => page.getByRole("button", { name, exact: true });
const result = (page: Page) => page.getByRole("region", { name: "Setup replay" });
const catalog = "**/api/desk/market/catalog";

async function example(page: Page) {
  await page.goto("/?tool=setups");
  const load = button(page, "Load fictional example");
  await expect(load).toBeEnabled();
  await load.press("Enter");
  await expect(page.getByRole("combobox", { name: "Symbol", exact: true })).toHaveValue("EXAMPLE-02");
}

test("a failed setup catalog can be retried and only an empty catalog prompts an import", async ({ page }) => {
  await page.route(catalog, r => r.fulfill({ status: 409 }));
  await page.goto("/?tool=setups");
  const alert = page.getByRole("main").getByRole("alert");
  const empty = page.getByText(/No reviewed prices/);
  await expect(alert).toContainText(/market catalog.*archive/i);
  await expect(empty).toHaveCount(0);
  await expect(button(page, "Review setup")).toBeDisabled();
  await page.unroute(catalog);
  await page.route(catalog, r => r.fulfill({ json: { feeds: [null] } }), { times: 1 });
  await button(page, "Retry market catalog").press("Enter");
  await expect(alert).toContainText(/market catalog.*server/i);
  await expect(empty).toHaveCount(0);
  await expect(button(page, "Review setup")).toBeDisabled();
  await button(page, "Retry market catalog").press("Enter");
  await button(page, "Load fictional example").click();
  await button(page, "Review setup").click();
  await expect(page.getByRole("region", { name: "Setup preview" })).toBeVisible();
  await expect(alert).toHaveCount(0);

  await page.route(catalog, r => r.fulfill({ json: { feeds: [] } }));
  await page.reload();
  await expect(empty).toBeVisible();
  await expect(alert).toHaveCount(0);
  await expect(button(page, "Review setup")).toBeDisabled();
});

test("a saved setup opens before the catalog responds and survives a network error", async ({ page }) => {
  await example(page);
  await button(page, "Review setup").click();
  await button(page, "Confirm setup").click();
  await expect(result(page)).toBeVisible();
  const gate = Promise.withResolvers<void>();
  await page.route(catalog, async r => { await gate.promise; await r.abort(); });
  await page.reload();
  await expect(result(page)).toContainText("Fictional breakout");
  gate.resolve();
  await expect(page.getByRole("main").getByRole("alert")).toContainText(/market catalog.*server/i);
  await button(page, "Replay setup").click();
  await expect(result(page).getByRole("status")).toContainText(/replay matched/i);
});

test("review a versioned rule, step through the close and reopen the trigger", async ({ page }) => {
  await example(page);
  await button(page, "Review setup").press("Enter");
  const preview = page.getByRole("region", { name: "Setup preview" });
  await expect(preview).toContainText("2025-05-06 22:00:00 UTC");
  await page.getByLabel("Rule name").fill("Two closes");
  await expect(preview).toHaveCount(0);
  await button(page, "Review setup").click();
  await expect(preview).toContainText("Two closes");
  await button(page, "Confirm setup").press("Enter");
  await expect(page).toHaveURL(/\?tool=setups&record=[\da-f-]+$/);
  const id = new URL(page.url()).searchParams.get("record");
  const replay = result(page);
  await expect(replay.getByRole("img", { name: /close and volume/i })).toBeVisible();
  const table = replay.getByRole("table", { name: /session history/i });
  await expect(table.getByRole("row", { name: /2025-05-06.*110.*1,000.*triggered/i })).toBeVisible();
  await button(page, "Previous session").press("Enter");
  await expect(replay.getByRole("status")).toContainText(/2025-05-05.*watching/i);
  await button(page, "Next session").press("Enter");
  await expect(replay.getByRole("status")).toContainText(/2025-05-06.*triggered/i);
  await expect(button(page, "Next session")).toBeDisabled();
  await page.reload();
  await expect(replay).toContainText("Two closes");
  await button(page, "Replay setup").click();
  await expect(replay.getByRole("status")).toContainText(/replay matched/i);
  await expect(replay.getByRole("link", { name: "Review outcome" }))
    .toHaveAttribute("href", `/?tool=outcomes&setup=${id}`);
});

test("a stale cutoff preserves the rule; invalidation wins a tie on a phone", async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 800 });
  await example(page);
  await page.getByLabel("Invalidate at or below (USD)").fill("110");
  await page.getByLabel("First session").fill("2025-05-06");
  await page.getByLabel("Decision time (UTC)").fill("2025-05-06T21:59:59Z");
  await button(page, "Review setup").click();
  await expect(page.getByRole("main").getByRole("alert")).toContainText(/session/i);
  await expect(button(page, "Confirm setup")).toHaveCount(0);
  await expect(page.getByLabel("Invalidate at or below (USD)")).toHaveValue("110");
  await page.getByLabel("Decision time (UTC)").fill("2025-05-06T22:00:00Z");
  await button(page, "Review setup").click();
  await button(page, "Confirm setup").click();
  await expect(result(page).getByRole("status")).toContainText(/invalidated/i);
  await expect(result(page).getByRole("link", { name: "Review outcome" })).toHaveCount(0);
  await result(page).getByText("Price evidence", { exact: true }).click();
  await expect(result(page)).toContainText("Example Exchange");
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(360);
});

test("expire on the third close and clear results if replay fails", async ({ page }) => {
  await example(page);
  await page.getByLabel("Decision time (UTC)").fill("2025-05-07T22:00:00Z");
  await page.getByLabel("Minimum volume (shares)").fill("1001");
  await button(page, "Review setup").click();
  await button(page, "Confirm setup").click();
  await expect(result(page).getByRole("status")).toContainText(/2025-05-07.*expired/i);
  await page.route("**/api/desk/studies/*/replay", route => route.fulfill({ status: 409 }));
  await button(page, "Replay setup").click();
  await expect(page.getByRole("main").getByRole("alert")).toContainText(/could not be verified/i);
  await expect(result(page)).toHaveCount(0);
});

test("an equivalent UTC cutoff and a lost receipt keep the same confirmation", async ({ page }) => {
  await example(page);
  await page.getByLabel("Decision time (UTC)").fill("2025-05-06T22:00:00+00:00");
  await button(page, "Review setup").click();
  const endpoint = "**/api/desk/setups";
  await page.route(endpoint, async route => {
    const saved = await route.fetch();
    expect(saved.status()).toBe(201);
    await route.abort();
  }, { times: 1 });
  const first = page.waitForRequest(endpoint);
  await button(page, "Confirm setup").click();
  const retry = page.waitForRequest(endpoint);
  await button(page, "Retry setup").click();
  expect((await retry).postDataJSON()).toEqual((await first).postDataJSON());
  await expect(result(page).getByRole("status")).toContainText(/triggered/i);
});
