import { expect, test, type Page } from "./journal";

const compare = "/?tool=compare";
const results = (page: Page) => page.getByRole("region", { name: "Comparison results" });
const review = (page: Page) => page.getByRole("button", { name: "Review comparison" });
const confirm = (page: Page) => page.getByRole("button", { name: "Confirm comparison" });

async function openComparison(page: Page, shock = "-2.0") {
  await page.goto(compare);
  for (const [slot, id] of [["A", "02"], ["B", "03"], ["C", "04"]]) {
    const issuer = page.getByRole("combobox", { name: `Issuer ${slot}`, exact: true });
    await issuer.selectOption(`example-${id}`);
    await expect(issuer.locator("option:checked")).toContainText(`EXAMPLE-${id}`);
  }
  await page.getByLabel("Decision time (UTC)").fill("2025-05-03T05:00:00");
  await page.getByLabel("Ranking criterion").selectOption("projected_operating_margin");
  await page.getByLabel("Change for A").fill(shock);
  await expect(page.getByLabel("Comparison mode")).toHaveValue("local");
}

async function save(page: Page) {
  await review(page).press("Enter");
  await expect(confirm(page)).toBeVisible();
  await confirm(page).press("Enter");
  await expect(results(page)).toBeVisible();
}

test("the challenger reversal withholds a winner and preserves annual evidence and linked dissent on replay", async ({ page }) => {
  await openComparison(page);
  const posts: string[] = [];
  page.on("request", req => {
    if (req.method() === "POST") posts.push(new URL(req.url()).pathname);
  });
  await review(page).press("Enter");
  const preview = page.getByRole("region", { name: "Comparison preview" });
  await expect(preview).toContainText(/EXAMPLE-02.*12\.0%/);
  await expect(preview).toContainText("2025-05-03 05:00:00 UTC");
  await expect(preview).toContainText("-2.0");
  expect(posts).toEqual(["/api/desk/comparisons/preview"]);
  await confirm(page).press("Enter");
  const answer = results(page);
  await expect(answer).toContainText("Abstained");
  await expect(page).toHaveURL(/\/\?tool=compare&record=[\da-f-]+$/);
  await expect(answer).toContainText("No unique winner");
  await expect(answer).toContainText(/Base case:\s*EXAMPLE-02/);
  await expect(answer).toContainText(/Disputed case:\s*EXAMPLE-03/);
  await expect(answer).toContainText(/Dissent.*-2\.0/);
  await expect(answer).toContainText(/Reversal.*-1\.0/);
  const history = answer.getByRole("region", { name: "Annual operating margins" });
  await expect(history).toContainText(/EXAMPLE-02.*2023-12-31.*10\.0%.*2024-12-31.*12\.0%.*\+2\.0 pp/);
  await history.getByText("Sources for EXAMPLE-02", { exact: true }).click();
  await expect(history.getByText("9999999902-25-000001", { exact: true })).toBeVisible();
  for (const dimension of ["Business quality", "Valuation", "Portfolio fit"]) {
    await expect(answer.getByRole("term").filter({ hasText: dimension })).toBeVisible();
  }
  const exchange = answer.getByRole("region", { name: "Peer exchange" });
  await expect(exchange).toContainText(/Challenge.*Reply.*Revision/);
  const reply = exchange.getByRole("article", { name: /^Reply/ });
  await reply.getByRole("link", { name: /Challenge/i }).click();
  await expect(exchange.getByRole("article", { name: /^Challenge/ })).toBeFocused();
  const record = new URL(page.url()).searchParams.get("record");
  expect(record).toBeTruthy();
  await page.route("**/api/desk/comparisons/catalog", route => route.fulfill({ json: { sets: [] } }));
  await page.goto(`${compare}&record=${record}`);
  await page.reload();
  await expect(answer).toContainText("No unique winner");
  await page.getByRole("button", { name: "Replay comparison" }).press("Enter");
  await expect(answer.getByRole("status")).toContainText(/replay matched/i);
  expect(posts).toEqual(["/api/desk/comparisons/preview", "/api/desk/comparisons", `/api/desk/studies/${record}/replay`]);
});

test("a one-point tie names both leaders; an earlier cutoff removes stale projections and explains missing periods", async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 800 });
  await openComparison(page, "-1.0");
  await save(page);
  const answer = results(page);
  await expect(answer).toContainText(/Disputed case:\s*Tie.*EXAMPLE-02.*EXAMPLE-03/);
  await expect(answer).toContainText("No unique winner");
  await answer.getByText("Sources for EXAMPLE-02", { exact: true }).click();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(360);
  await page.getByLabel("Decision time (UTC)").fill("2025-02-15T04:59:59");
  await expect(answer).toHaveCount(0);
  await expect(page).toHaveURL(compare);
  await save(page);
  await expect(answer).toContainText(/missing period/i);
  await expect(answer).not.toContainText(/12\.0%|9999999902-25-000001|Disputed case:/);
});

test("Copilot requires review of every possible input; changing any selection invalidates confirmation", async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 800 });
  await openComparison(page);
  const mode = page.getByLabel("Comparison mode");
  await mode.selectOption("copilot");
  const response = page.waitForResponse("**/api/desk/comparisons/preview");
  await review(page).click();
  const { outbound, model } = await (await response).json();
  expect(outbound.length).toBeGreaterThan(0);
  const payload = page.getByLabel("Outbound payload");
  await expect(page.getByText(model, { exact: true })).toBeVisible();
  expect(JSON.parse(await payload.innerText())).toEqual(outbound);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(360);
  await page.getByLabel("Change for A").fill("-0.5");
  await expect(payload).toHaveCount(0);
  await expect(confirm(page)).toHaveCount(0);
  await review(page).click();
  await expect(confirm(page)).toBeVisible();
  await mode.selectOption("local");
  await expect(confirm(page)).toHaveCount(0);
  await review(page).click();
  await expect(confirm(page)).toBeVisible();
  await page.getByLabel("Protocol").selectOption("targeted");
  await expect(confirm(page)).toHaveCount(0);
  await review(page).click();
  await expect(confirm(page)).toBeVisible();
  await page.getByRole("combobox", { name: "Issuer A", exact: true }).selectOption("example-03");
  await expect(confirm(page)).toHaveCount(0);
  await expect(review(page)).toBeDisabled();
  await page.getByRole("combobox", { name: "Issuer B", exact: true }).selectOption("example-02");
  await expect(review(page)).toBeEnabled();
});

test("a new review replaces the saved result and a rejected preview cannot be confirmed again", async ({ page }) => {
  await openComparison(page, "-0.5");
  await save(page);
  await review(page).click();
  await expect(confirm(page)).toBeVisible();
  await expect(results(page)).toHaveCount(0);
  await expect(page).toHaveURL(compare);
  await page.route("**/api/desk/comparisons", route => route.fulfill({ status: 409 }));
  await confirm(page).click();
  await expect(page.getByRole("main").getByRole("alert")).toContainText(/review again/i);
  await expect(confirm(page)).toHaveCount(0);
  await expect(page.getByLabel("Change for A")).toHaveValue("-0.5");
  await expect(review(page)).toBeEnabled();
});

test("a lost confirmation retries the same record, and replay conflict clears its evidence", async ({ page }) => {
  await openComparison(page, "-0.5");
  await page.route("**/api/desk/comparisons", async route => {
    const saved = await route.fetch();
    expect(saved.status()).toBe(201);
    await route.abort();
  }, { times: 1 });
  const attempts: string[] = [];
  page.on("request", req => {
    if (req.url().endsWith("/api/desk/comparisons")) attempts.push(req.postDataJSON().submission_id);
  });
  await review(page).click();
  await confirm(page).click();
  await page.getByRole("button", { name: "Retry comparison" }).click();
  await expect(results(page)).toContainText("Winner: EXAMPLE-02");
  expect(attempts[0]).toMatch(/^[\da-f-]{36}$/);
  expect(attempts).toEqual([attempts[0], attempts[0]]);
  await page.route("**/api/desk/studies/*/replay", route => route.fulfill({ status: 409 }));
  await page.getByRole("button", { name: "Replay comparison" }).click();
  await expect(page.getByRole("main").getByRole("alert")).toContainText(/could not be verified/i);
  await expect(results(page)).toHaveCount(0);
  await expect(page.getByText(/12\.0%|9999999902|Winner: EXAMPLE/)).toHaveCount(0);
});

test("reopening rejects an exchange message from another run", async ({ page }) => {
  await openComparison(page);
  await save(page);
  await page.route("**/api/desk/studies/*", async route => {
    const response = await route.fetch();
    const study = await response.json();
    study.result.exchange[0].run_id = "another-run";
    await route.fulfill({ response, json: study });
  });
  await page.reload();
  await expect(page.getByRole("main").getByRole("alert")).toContainText(/could not be verified/i);
  await expect(results(page)).toHaveCount(0);
});
