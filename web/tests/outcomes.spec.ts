import { expect, test, type Page } from "./journal";

const button = (page: Page, name: string) => page.getByRole("button", { name, exact: true });
const receipt = (page: Page) => page.getByRole("region", { name: "Outcome receipt" });

test("review a forecast, resolve once and keep voluntary observations separate", async ({ page }) => {
  await page.goto("/?tool=outcomes");
  await button(page, "Load fictional example").press("Enter");
  await button(page, "Review registration").press("Enter");
  const preview = page.getByRole("region", { name: "Outcome preview" });
  await expect(preview).toContainText("Historical simulation");
  await page.getByLabel("Target close (USD)").fill("115");
  await expect(preview).toHaveCount(0);
  await page.getByLabel("Process review").selectOption("failed");
  await button(page, "Review registration").click();
  await expect(preview).toContainText("115");
  await button(page, "Confirm registration").press("Enter");
  await expect(page).toHaveURL(/\?tool=outcomes&record=[\da-f-]+$/);
  await expect(receipt(page)).toContainText("pending");
  await button(page, "Review resolution").click();
  await expect(preview).toContainText("Brier score");
  await expect(receipt(page)).toContainText("pending");
  await button(page, "Confirm resolution").click();
  await expect(receipt(page)).toContainText("Process: failed");
  await expect(receipt(page)).toContainText("0.04");
  await expect(button(page, "Review resolution")).toHaveCount(0);
  await page.getByLabel("Actual net return (fraction)").fill("-0.1");
  await button(page, "Review observation").click();
  await expect(preview).toContainText("-0.1");
  await button(page, "Confirm observation").click();
  await expect(receipt(page)).toContainText("Voluntary actual return");
  await page.reload();
  await button(page, "Replay outcome").click();
  await expect(receipt(page)).toContainText("Replay matched");
  await expect(page.getByRole("region", { name: "Scorecard" })).toContainText("1 resolved");
  await page.getByRole("link", { name: "New forecast" }).click();
  await page.getByRole("link", { name: /EXAMPLE-02.*resolved/ }).click();
  await expect(receipt(page)).toContainText("0.04");
});

test("backdating is refused without losing the draft; missing prices expire", async ({ page }) => {
  await page.goto("/?tool=outcomes");
  await button(page, "Load fictional example").click();
  await page.getByLabel("Evidence mode").selectOption("prospective");
  await button(page, "Review registration").click();
  await expect(page.getByRole("main").getByRole("alert")).toContainText(/future/i);
  await expect(button(page, "Confirm registration")).toHaveCount(0);
  await expect(page.getByLabel("Probability (0–1)")).toHaveValue("0.8");
  await page.getByLabel("Evidence mode").selectOption("historical");
  await page.getByLabel("Horizon session").fill("2025-05-12");
  await page.getByLabel("Evidence deadline (UTC)").fill("2025-05-12T22:00:00Z");
  await button(page, "Review registration").click();
  await button(page, "Confirm registration").click();
  await button(page, "Review resolution").click();
  await button(page, "Confirm resolution").click();
  await expect(receipt(page)).toContainText("expired");
  await expect(receipt(page)).not.toContainText("Brier score");
});

test("replay replaces a pending projection and scorecard when only the clock advanced", async ({ page }) => {
  const id = "f5a345de-9ca6-406e-a89c-eac238c7dc7a";
  const path = `**/api/desk/outcomes/${id}`;
  const at = "2025-05-06T22:00:00Z";
  const digest = "e".repeat(64);
  const inputs = {
    action: "register", mode: "prospective", rule: "open-close-v1", feed_id: "initial",
    symbol: "EXAMPLE-02", benchmark: "EXAMPLE-INDEX", probability: "0.8", target_usd: "114",
    start_session: "2025-05-07", horizon_session: "2025-05-09", deadline: "2025-05-09T22:00:00Z",
    cost_bps: "10", process: "reviewed", setup_id: null, tie_policy: "hit", missing_policy: "expire",
  };
  const pending = {
    outcome_id: id, inputs, cohort: "simulated", provider: "Example Exchange", registered_at: at,
    status: "pending", sequence: 1, digest, initial_digest: "f".repeat(64),
    history: [{ action: "register", digest, at, parent: null, sequence: 1, feed_id: "initial",
      evidence_digest: "f".repeat(64), status: "pending", cohort: "simulated", provider: "Example Exchange" }],
  };
  let expired = false;
  await page.route(path, route => route.fulfill({ json: pending }));
  await page.route(`${path}/replay`, route => {
    expired = true;
    return route.fulfill({ json: { ...pending, status: "expired", reason: "Evidence deadline passed." } });
  });
  await page.route("**/api/desk/outcomes", async route => {
    const index = await (await route.fetch()).json();
    Object.assign(index.summary.simulated, {
      total: 1, pending: expired ? 0 : 1, expired: expired ? 1 : 0, coverage: "0",
    });
    index.records.push({ outcome_id: id, symbol: inputs.symbol, horizon_session: inputs.horizon_session,
      cohort: pending.cohort, status: expired ? "expired" : "pending" });
    await route.fulfill({ json: index });
  });
  await page.goto(`/?tool=outcomes&record=${id}`);
  const card = page.getByRole("region", { name: "Scorecard" });
  await expect(card).toContainText("1 pending");
  await expect(button(page, "Review resolution")).toBeVisible();
  await button(page, "Replay outcome").press("Enter");
  await expect(receipt(page)).toContainText("EXAMPLE-02 · expired");
  await expect(receipt(page)).toContainText("Evidence deadline passed.");
  await expect(button(page, "Review resolution")).toHaveCount(0);
  await expect(card).toContainText("0 pending · 1 expired");
  await expect(card).not.toContainText("Mean net return");
});

test("follow a setup to its simulated fill on a phone; clear unverified replay", async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 800 });
  await page.goto("/?tool=setups");
  await button(page, "Load fictional example").click();
  await button(page, "Review setup").click();
  await button(page, "Confirm setup").click();
  const trigger = page.getByRole("link", { name: "Review outcome" });
  await trigger.click();
  await button(page, "Load fictional example").click();
  await button(page, "Review registration").click();
  await button(page, "Confirm registration").click();
  await button(page, "Review resolution").click();
  await button(page, "Confirm resolution").click();
  await expect(receipt(page)).toContainText("Simulated fill");
  await expect(receipt(page).getByRole("link", { name: "Open setup" })).toBeVisible();
  await expect(receipt(page)).toContainText("Drawdown");
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(360);
  await page.route("**/api/desk/outcomes/*/replay", route => route.fulfill({ status: 409 }));
  await button(page, "Replay outcome").click();
  await expect(page.getByRole("main").getByRole("alert")).toContainText(/verified/i);
  await expect(receipt(page)).toHaveCount(0);
  await expect(page.getByRole("region", { name: "Scorecard" })).toHaveCount(0);
  await expect(page.getByText(/Mean net return/)).toHaveCount(0);
});
