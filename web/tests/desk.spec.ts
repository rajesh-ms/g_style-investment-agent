import { expect, test } from "./journal";

for (const tool of ["portfolio", "setups", "valuation"]) {
  test(`${tool} can retry a failed catalog while a saved record is still opening`, async ({ page }) => {
    const record = "11111111-1111-4111-8111-111111111111";
    const gate = Promise.withResolvers<void>();
    const catalog = "**/api/desk/market/catalog";
    await page.route(catalog, route => route.fulfill({ status: 409 }));
    await page.route(`**/api/desk/studies/${record}`, async route => {
      await gate.promise;
      await route.fulfill({ status: 404 });
    });
    try {
      await page.goto(`/?tool=${tool}&record=${record}`);
      const alert = page.getByRole("main").getByRole("alert");
      await expect(alert).toContainText(/market catalog.*archive/i);
      await page.unroute(catalog);
      await page.getByRole("button", { name: "Retry market catalog" }).click();
      await expect(alert).toHaveCount(0);
      await expect(page.getByText(/^Opening /)).toBeVisible();
    } finally {
      gate.resolve();
    }
    await expect(page.getByRole("main").getByRole("alert")).toContainText(/could not be verified/i);
  });
}

test("the desk links to comparisons without changing a saved run or discarding a draft", async ({ page }) => {
  await page.goto("/");
  const nav = page.getByRole("navigation", { name: "Research tools" });
  await expect(nav.getByRole("link", { name: "Research", exact: true })).toHaveAttribute("aria-current", "page");
  await page.getByRole("button", { name: "Ask", exact: true }).click();
  await expect(page.getByLabel("Follow-up question")).toBeVisible();
  const saved = page.url();
  await page.getByLabel("Follow-up question").fill("Show the calculation");
  page.once("dialog", dialog => dialog.dismiss());
  await nav.getByRole("link", { name: "Compare" }).click();
  await expect(page).toHaveURL(saved);
  await expect(page.getByLabel("Follow-up question")).toHaveValue("Show the calculation");
  await page.getByLabel("Follow-up question").clear();
  await nav.getByRole("link", { name: "Compare" }).click();
  await expect(page).toHaveURL(/\?tool=compare/);
  await expect(page.getByLabel("Research question")).toHaveCount(0);
  await page.goto(saved);
  await expect(page.getByText("20.0%", { exact: true })).toBeVisible();
});
