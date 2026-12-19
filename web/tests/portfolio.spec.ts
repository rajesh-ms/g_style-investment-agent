import { expect, test, type Page } from "./journal";

const route = "/?tool=portfolio";
const button = (page: Page, name: string) => page.getByRole("button", { name, exact: true });
const results = (page: Page) => page.getByRole("region", { name: "Portfolio results" });
const catalog = "**/api/desk/market/catalog";

test("a failed catalog blocks portfolio review without prompting an import or losing the draft", async ({ page }) => {
  await page.route(catalog, r => r.fulfill({ status: 409 }));
  await page.goto(route);
  const alert = page.getByRole("main").getByRole("alert");
  await expect(alert).toContainText(/market catalog.*archive/i);
  await button(page, "Load fictional example").click();
  await page.getByLabel("Portfolio name").fill("Practice draft");
  await expect(page.getByText(/Import a reviewed/)).toHaveCount(0);
  await expect(button(page, "Review portfolio")).toBeDisabled();
  await page.unroute(catalog);
  await button(page, "Retry market catalog").press("Enter");
  await expect(button(page, "Review portfolio")).toBeEnabled();
  await expect(alert).toHaveCount(0);
  await expect(page.getByLabel("Portfolio name")).toHaveValue("Practice draft");
  await button(page, "Review portfolio").click();
  await expect(page.getByRole("region", { name: "Portfolio preview" })).toContainText("Practice draft");

  await page.route(catalog, r => r.fulfill({ json: { feeds: [] } }));
  await page.reload();
  await expect(page.getByText(/Import a reviewed personal price feed/)).toBeVisible();
  await expect(alert).toHaveCount(0);
  await expect(button(page, "Review portfolio")).toBeDisabled();
});

test("a saved portfolio opens before the catalog responds and survives a network error", async ({ page }) => {
  await page.goto(route);
  await button(page, "Load fictional example").click();
  await button(page, "Review portfolio").click();
  await button(page, "Save comparison").click();
  await expect(results(page)).toBeVisible();
  const gate = Promise.withResolvers<void>();
  await page.route(catalog, async r => { await gate.promise; await r.abort(); });
  await page.reload();
  await expect(results(page)).toContainText("Practice portfolio");
  gate.resolve();
  await expect(page.getByRole("main").getByRole("alert")).toContainText(/market catalog.*server/i);
  await button(page, "Replay portfolio").click();
  await expect(results(page).getByRole("status")).toContainText(/replay matched/i);
  await button(page, "Revise portfolio").click();
  await expect(button(page, "Review portfolio")).toBeDisabled();
});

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
  await page.getByLabel("Portfolio name").fill("Keep this draft");
  await expect(page.getByRole("main").getByRole("alert")).toHaveCount(0);
  const ambiguous = { ...local, cash: "0", holdings: [{ ...local.holdings[0], weights: [] }] };
  await file.setInputFiles({ name: "ambiguous.json", mimeType: "application/json",
    buffer: Buffer.from(JSON.stringify(ambiguous)) });
  await expect(page.getByRole("main").getByRole("alert")).toContainText(/JSON/);
  await expect(page.getByLabel("Cash (USD)", { exact: true })).toHaveValue("300.01");
});

test("a cap veto survives reopen and a revised allocation keeps the original", async ({ page }) => {
  await page.goto(route);
  await button(page, "Load fictional example").press("Enter");
  await expect(page.getByText("Fictional workspace", { exact: true })).toBeVisible();
  await expect(button(page, "Review portfolio")).toBeEnabled();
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

test("a first fund purchase needs dated weights and can breach the issuer cap", async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 800 });
  await page.goto(route);
  await button(page, "Load fictional example").click();
  const type = page.getByLabel("Purchase 1 type");
  await expect(type).toBeDisabled();
  await expect(type).toHaveValue("direct");
  await page.getByLabel("Purchase 1 symbol").selectOption("EXAMPLE-INDEX");
  await expect(type).toBeDisabled();
  await expect(type).toHaveValue("fund");
  await button(page, "Remove holding 2").click();
  await expect(type).toBeEnabled();
  await expect(type).toHaveValue("");
  await page.getByLabel("Holding 1 amount").fill("14");
  await page.getByLabel("Cash (USD)", { exact: true }).fill("8600");
  await page.getByLabel("Alternative 1 name").fill("Buy fund");
  await page.getByLabel("Purchase 1 (USD)").fill("1000");
  await button(page, "Review portfolio").click();
  await expect(type).toBeFocused();
  await type.selectOption("fund");
  await page.getByLabel("Purchase 1 weights session").fill("2025-05-02");
  await page.getByLabel("Purchase 1 available (UTC)").fill("2025-05-02T22:00");
  await page.getByLabel("Purchase 1 issuer 1").fill("EXAMPLE-02");
  await page.getByLabel("Purchase 1 weight 1 (%)").fill("40");
  await button(page, "Review portfolio").click();
  await expect(page.getByRole("main").getByRole("alert")).toContainText("100%");
  await button(page, "Add issuer").click();
  await page.getByLabel("Purchase 1 issuer 2").fill("EXAMPLE-03");
  await page.getByLabel("Purchase 1 weight 2 (%)").fill("60");
  await button(page, "Review portfolio").click();
  const preview = page.getByRole("region", { name: "Portfolio preview" });
  await expect(preview).toContainText(/Fund weights on 2025-05-02.*22:00:00 UTC.*EXAMPLE-02 40%.*EXAMPLE-03 60%/);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(360);
  await button(page, "Save comparison").click();
  await expect(results(page)).toContainText("EXAMPLE-02 exposure 18% exceeds 15%");
  const summary = results(page).getByRole("region", { name: "Scrollable risk table" });
  await expect(summary.getByText("Total", { exact: true }).last()).toBeVisible();
  expect(await summary.evaluate(e => e.scrollWidth - e.clientWidth)).toBeLessThanOrEqual(1);
  await expect(results(page).getByRole("row", { name: /No change/ }).first()).toContainText("14%");
  await button(page, "Revise portfolio").click();
  await expect(page.getByLabel("Purchase 1 weight 1 (%)")).toHaveValue("40");
  await page.getByLabel("Purchase 1 symbol").selectOption("EXAMPLE-03");
  await expect(type).toHaveValue("");
  await type.selectOption("direct");
  await button(page, "Review portfolio").click();
  await expect(preview).toContainText(/1000 USD of EXAMPLE-03[^.]*Direct issuer/);
  await expect(preview).not.toContainText("Fund weights on");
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
