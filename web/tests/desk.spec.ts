import { expect, test } from "./journal";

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
