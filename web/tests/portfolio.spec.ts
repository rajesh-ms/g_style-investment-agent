import { expect, test, type Page } from "./journal";

const route = "/?tool=portfolio";
const button = (page: Page, name: string) => page.getByRole("button", { name, exact: true });
const results = (page: Page) => page.getByRole("region", { name: "Portfolio results" });

test("real policy edits revoke confirmation and do not replace the draft with practice data", async ({ page }) => {
  await page.goto(route);
  await page.getByLabel("Portfolio name").fill("Fictional draft");
  const confirm = page.getByRole("checkbox", { name: /confirm this policy/i });
  await expect(confirm).not.toBeChecked();
  await confirm.check();
  await page.getByLabel("Issuer cap (%)").fill("12");
  await expect(confirm).not.toBeChecked();
  await button(page, "Load fictional example").click();
  await button(page, "Return to my draft").click();
  await expect(page.getByLabel("Portfolio name")).toHaveValue("Fictional draft");
  await expect(page.getByLabel("Issuer cap (%)")).toHaveValue("12");
});

test("local import loads editable holdings and never carries policy approval", async ({ page }) => {
  await page.goto(route);
  const file = page.getByLabel("Load portfolio JSON");
  const local = {
    name: "Practice import", cash: "300.01", holdings_session: "2025-05-02",
    available_at: "2025-05-02T22:00:00Z",
    holdings: [{ kind: "direct", symbol: "EXAMPLE-04", amount: "2", unit: "shares" }],
    policy: { name: "Practice policy", confirmed: true },
  };
  await file.setInputFiles({ name: "practice.json", mimeType: "application/json", buffer: Buffer.from(JSON.stringify(local)) });
  await expect(page.getByLabel("Holding 1 amount")).toHaveValue("2");
  await expect(page.getByLabel("Policy name")).toHaveValue("Practice policy");
  await expect(page.getByRole("checkbox", { name: /confirm this policy/i })).not.toBeChecked();
  await file.setInputFiles({ name: "bad.json", mimeType: "application/json", buffer: Buffer.from("{}") });
  await expect(page.getByRole("main").getByRole("alert")).toContainText(/JSON/);
  await expect(page.getByLabel("Cash (USD)", { exact: true })).toHaveValue("300.01");
});

test("a cap veto survives reopen and a revised allocation keeps the original", async ({ page }) => {
  await page.goto(route);
  await button(page, "Load fictional example").press("Enter");
  await expect(page.getByText("Fictional workspace", { exact: true })).toBeVisible();
  await button(page, "Review portfolio").press("Enter");
  const preview = page.getByRole("region", { name: "Portfolio preview" });
  await expect(preview).toContainText(/EXAMPLE-02.*100/);
  await expect(preview).toContainText("2025-05-02 22:00:00 UTC");
  await page.getByLabel("Portfolio name").fill("Practice account");
  await expect(preview).toHaveCount(0);
  await button(page, "Review portfolio").click();
  await button(page, "Save comparison").press("Enter");
  await expect(results(page)).toContainText("EXAMPLE-02 exposure 17% exceeds 15%");
  await expect(results(page).getByRole("row", { name: /No change/ }).first()).toContainText("12%");
  const original = page.url();
  expect(original).toMatch(/\?tool=portfolio&record=[\da-f-]+$/);
  await page.reload();
  await expect(results(page)).toContainText("Practice account");
  await button(page, "Replay portfolio").press("Enter");
  await expect(results(page).getByRole("status")).toContainText(/replay matched/i);
  await button(page, "Revise portfolio").click();
  await page.getByLabel("Purchase 1 (USD)").fill("300");
  await button(page, "Review portfolio").click();
  await button(page, "Save comparison").click();
  await expect(results(page)).toContainText("15%");
  await expect(results(page)).not.toContainText("exceeds 15%");
  await page.getByRole("link", { name: "Open parent portfolio" }).click();
  await expect(page).toHaveURL(original);
  await expect(results(page)).toContainText("EXAMPLE-02 exposure 17% exceeds 15%");
});

test("a phone can correct stale holdings and compare an unfunded sale", async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 800 });
  await page.goto(route);
  await button(page, "Load fictional example").click();
  await page.getByLabel("Holdings session").fill("2025-05-01");
  await button(page, "Review portfolio").click();
  await expect(page.getByRole("main").getByRole("alert")).toContainText(/session/i);
  await page.getByLabel("Holdings session").fill("2025-05-02");
  await page.getByLabel("Funding 1").selectOption("EXAMPLE-INDEX");
  await page.getByLabel("Purchase 1 (USD)").fill("1001");
  await button(page, "Review portfolio").click();
  await button(page, "Save comparison").click();
  await expect(results(page)).toContainText(/insufficient/i);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(360);
  await page.route("**/api/desk/studies/*/replay", route => route.fulfill({ status: 409 }));
  await button(page, "Replay portfolio").click();
  await expect(page.getByRole("main").getByRole("alert")).toContainText(/could not be verified/i);
  await expect(results(page)).toHaveCount(0);
});
