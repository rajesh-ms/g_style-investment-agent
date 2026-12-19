import { expect, test } from "./journal";

const desk = "/?tool=monthly";
const endpoint = "**/api/desk/monthly";
const record = {
  id: "11111111-1111-4111-8111-111111111111", action: "evaluate", mode: "fictional",
  created_at: "2025-05-01T12:00:00Z", status: "completed", dataset_id: "sample-01",
};
const saved = `${desk}&record=${record.id}`;
const cut = "2025-01-31";
const period = {
  cut, gross_return: .01, net_return: .0098, cost_drag_bps: 2, equity: 100980, costs: 20, cash_weight: .02,
  traded: 30000, unfilled: 180, daily: [
    { session: "2025-02-03", equity: 100100 }, { session: "2025-02-04", equity: 99880 },
    { session: "2025-02-05", equity: 100980 },
  ],
  quality: { rho: .8, coverage: 1, deciles: [.025, null, null, null, null, -.01, null, null, null, null] },
  orders: [{ id: "EX-2", session: "2025-02-03", side: "buy", quantity: 12, fee: 1, status: "partial", estimated: true }],
};
const accounts = {
  "ridge_0.1": { summary: { total_return: .0098, max_drawdown: .0022 }, periods: [period] },
  momentum: { periods: [{ cut, daily: [{ session: "2025-02-04", equity: 100128 }, { session: "2025-02-05", equity: 100880 }] }] },
  equal_weight: { periods: [{ cut, net_return: .0118, daily: [{ session: "2025-02-03", equity: 100420 }, { session: "2025-02-05", equity: 101180 }] }] },
};
const months = [{
  cut, cutoff: "2025-01-31T23:00:00Z", first: "2025-02-03", end: "2025-03-03",
  complete: true, regime: "positive", digest: "a".repeat(64), ideal_equal_return: .012,
  members: [{ id: "EX-1", symbol: "FIR", sector: "Tools" }, { id: "EX-2", symbol: "ASH", sector: "Goods",
    issuer: "Example Two", price: 20, liquidity: 450000, momentum: .1, recent: .03, volatility: .02,
    available_at: "2025-01-31T22:20:00Z" }],
  excluded: [{ id: "EX-3", reason: "other_class" }],
  rankings: { "ridge_0.1": [{ id: "EX-2", score: .045 }, { id: "EX-1", score: .02 }],
    momentum: [{ id: "EX-1", score: .8 }, { id: "EX-2", score: .6 }] },
  targets: { "ridge_0.1": ["EX-2"], momentum: ["EX-1"] },
}, { cut: "2025-02-28", complete: false, members: [{ id: "EX-1", symbol: "FIR" }], targets: { momentum: null } }];
const result = {
  source: { name: "Example market", release: "v1", locator: "fixture:prices" },
  policy: { size: 2, top: 1 }, leader: "ridge_0.1", comparator: "momentum",
  decision: { verdict: "inconclusive", reason: "Insufficient months", mean_gain: .001, mean_excess: -.002,
    regimes: { positive: .001, nonpositive: null }, intervals: { 3: [-.003, .004], 6: null } },
  stresses: { double_cost: 0, delay: null },
  trials: [{ model: "ridge_0.01", stage: "validation", mean_excess: -.0006 }],
  negative_control: { repetitions: 20, flagged: true, flagged_models: ["tree_2_50"] },
};

test("an empty monthly journal explains how to save a fictional rehearsal locally", async ({ page }) => {
  await page.route(endpoint, route => route.fulfill({ json: { records: [] } }));
  await page.goto(desk);
  await expect(page.getByRole("heading", { name: "Monthly selection" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Monthly selection" })).toHaveAttribute("aria-current", "page");
  await expect(page.getByText("python -m research.monthly demo")).toBeVisible();
  await expect(page.getByRole("main")).toContainText(/fictional/i);
});

test("a missing recorded cost drag stays unavailable on older accounts", async ({ page }) => {
  const legacy = { ...period, cost_drag_bps: undefined };
  await page.route(`${endpoint}/${record.id}`, route => route.fulfill({ json: {
    ...record, result: { months, accounts: { momentum: { periods: [legacy] } } },
  } }));
  await page.goto(saved);
  const row = page.getByRole("table", { name: "Monthly accounts" }).getByRole("row").nth(1);
  await expect(row.getByRole("cell").nth(2)).toHaveText("—");
});

test("registration shows frozen intent without claiming fills or a settled result", async ({ page }) => {
  const pending = {
    months: [months[0]], accounts: {}, decision: { verdict: "pending", reason: "Awaiting settlement" },
    intents: { momentum: { equity: 100000, orders: [
      { id: "EX-1", side: "buy", requested: 14, quantity: 10, reference: 55, limit: 55.55 },
    ] } },
  };
  await page.route(`${endpoint}/${record.id}`, route =>
    route.fulfill({ json: { ...record, mode: "forward", action: "register", result: pending } }));
  await page.goto(saved);
  const report = page.getByRole("article");
  await expect(report).toContainText(/forward paper.*registration.*pending.*awaiting settlement/i);
  await report.getByLabel("Ranking model").selectOption("momentum");
  await expect(report.getByRole("table", { name: "Registered intent" })).toContainText(/EX-1.*buy.*14.*10.*\$55.00.*\$55.55/);
  await expect(report).toContainText("$100,000.00");
  await expect(report.getByRole("table", { name: "Monthly accounts" })).toHaveCount(0);
  await expect(report.getByRole("region", { name: "Monthly inspector" })).toContainText(/ranking outcomes pending/i);
});

test("simulated settlement opens its snapshot and distinguishes carried accounts from rankings", async ({ page }) => {
  const earlier = "2024-12-31";
  const settlement = { ...record, mode: "simulated", action: "settle", result: {
    months: [{ ...months[0], mode: "fictional" }],
    accounts: { "ridge_0.1": { periods: [{ cut: earlier, equity: 99000, index_return: null }, period] } },
  } };
  await page.route(`${endpoint}/${record.id}`, route => route.fulfill({ json: settlement }));
  await page.goto(saved);
  const inspector = page.getByRole("region", { name: "Monthly inspector" });
  const date = inspector.getByLabel("Decision month");
  await expect(date).toHaveValue(cut);
  await expect(page.getByRole("heading", { name: /simulated paper.*fictional.*settlement/i })).toBeVisible();
  await expect(inspector).toContainText("Spearman ρ: 0.8");
  await date.selectOption(earlier);
  await expect(inspector).toContainText(/carried.*no snapshot/i);
  await expect(inspector).toContainText("$99,000.00");
  await expect(inspector).toContainText(/ranking outcomes pending/i);
  await expect(inspector.getByRole("table", { name: "Monthly rankings" })).toHaveCount(0);
});

test("unresolved payouts show provisional prices and recovery bounds by account", async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 800 });
  await page.route(`${endpoint}/${record.id}`, route => route.fulfill({ json: { ...record, result: {
    accounts: { momentum: { periods: [{ ...period, complete: false, unresolved_weight: .1 }] } },
    recovery_bounds: [
      { recovery: 0, verdict: "inconclusive", equity: { momentum: 90000, equal_weight: 89000 } },
      { recovery: 1, verdict: "paper", equity: { equal_weight: 99000, momentum: 100000 } },
    ],
  } } }));
  await page.goto(saved);
  await expect(page.getByRole("figure", { name: /daily equity/i })).toContainText(/carried.*provisional/i);
  const bounds = page.getByRole("table", { name: /recovery bounds/i });
  await expect(bounds.getByRole("columnheader")).toHaveText(["Assumed recovery", "Verdict", "momentum", "equal_weight"]);
  await expect(bounds.getByRole("row").nth(1)).toContainText(/0%.*inconclusive.*\$90,000.00.*\$89,000.00/i);
  await expect(bounds.getByRole("row").nth(2)).toContainText(/100%.*paper.*\$100,000.00.*\$99,000.00/i);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(360);
});

for (const width of [360, 1280]) {
  test(`month and rule keep original ranks, missing deciles and costs tied to the same cut at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 800 });
    await page.route(`${endpoint}/${record.id}`, route =>
      route.fulfill({ json: { ...record, result: { ...result, months, accounts } } }));
    await page.goto(saved);
    const inspector = page.getByRole("region", { name: "Monthly inspector" });
    await expect(inspector).toContainText(/2025-01-31 23:00:00 UTC/);
    await expect(inspector).toContainText(/2 members.*1 excluded/i);
    const ranking = inspector.getByRole("table", { name: "Monthly rankings" });
    await expect(ranking.getByRole("row").nth(1)).toContainText(/ASH.*1.*0.045.*Yes.*Example Two.*\$20.00/);
    const search = inspector.getByRole("searchbox");
    await search.fill("fir");
    await expect(ranking.getByRole("row")).toHaveCount(2);
    await expect(ranking).toContainText(/FIR.*2.*0.02.*No/);
    await search.fill("EX-3");
    await expect(inspector.getByRole("table", { name: "Excluded securities" })).toContainText(/EX-3.*other class/);
    await search.clear();
    const returns = inspector.getByRole("table", { name: "Monthly accounts" });
    await expect(returns).toContainText(/ridge_0.1.*1%.*0.98%.*2 bp.*\$20.00.*\$180.00/);
    await expect(inspector).toContainText(/ideal equal weight.*\+1\.2%.*executed net.*\+1\.18%/i);
    await inspector.getByText(/order details/i).click();
    await expect(inspector.getByRole("table", { name: "Order details" })).toContainText(/EX-2.*partial.*estimated/i);
    const deciles = inspector.getByRole("figure", { name: /decile/i });
    await expect(deciles).toContainText(/D1.*\+2.5%.*D2.*—.*D6.*-1%/);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width);
    await inspector.getByLabel("Ranking model").selectOption("momentum");
    await expect(ranking.getByRole("row").nth(1)).toContainText(/FIR.*1.*0.8.*Yes/);
    await expect(deciles).toHaveCount(0);
    await inspector.getByLabel("Decision month").selectOption("2025-02-28");
    await expect(inspector).toContainText(/incomplete/i);
    await expect(inspector).not.toContainText("ASH");
    await expect(inspector).not.toContainText("$180.00");
  });

  test(`portfolio lines and exact daily values align by session at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 800 });
    await page.route(`${endpoint}/${record.id}`, route =>
      route.fulfill({ json: { ...record, result: { ...result, accounts } } }));
    await page.goto(saved);
    const chart = page.getByRole("img", { name: /equity.*ridge_0.1.*momentum.*equal_weight/i });
    await expect(chart).toBeVisible();
    await expect(chart).toContainText(/2025-02-03.*2025-02-05/);
    await expect(page.getByRole("table", { name: "Account summary" })).toContainText(/ridge_0.1.*0.98%.*0.22%/);
    await page.getByText("Daily equity", { exact: true }).click();
    const marks = page.getByRole("table", { name: "Daily equity" });
    await expect(marks.getByRole("row", { name: /2025-02-04/ }).getByRole("cell"))
      .toHaveText(["$99,880.00", "$100,128.00", "—"]);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width);
  });

  test(`locked rehearsal shows the saved verdict and separates unavailable evidence from zero at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 800 });
    await page.route(`${endpoint}/${record.id}`, route =>
      route.fulfill({ json: { ...record, digest: "f".repeat(64), result } }));
    await page.goto(saved);
    const report = page.getByRole("article");
    await expect(report).toContainText(/fictional.*locked evaluation.*completed/i);
    await expect(report).toContainText(/inconclusive.*insufficient months/i);
    await expect(report).toContainText(/momentum.*\+0\.1%/i);
    await expect(report).toContainText(/equal weight.*-0\.2%/i);
    await expect(report).toContainText(/double cost.*0%.*delay.*—/i);
    await expect(report).toContainText(/3 months.*-0\.3%.*0\.4%/);
    await expect(report).toContainText(/20.*flagged.*tree_2_50/i);
    await expect(page.getByRole("table", { name: "Trial history" })).toContainText(/ridge_0.01.*validation.*-0.06%/);
    await page.getByText("Source and record").click();
    await expect(report).toContainText(/Example market.*v1.*fixture:prices.*sample-01/);
    await expect(page.getByText("f".repeat(64), { exact: true })).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width);
  });

  test(`history distinguishes simulated corrections and rejects mismatched records at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 800 });
    const correction = { ...record, id: "22222222-2222-4222-8222-222222222222",
      mode: "simulated", origin: "as_of", action: "correct", status: "failed", parent_id: record.id };
    await page.route(endpoint, route => route.fulfill({ json: { records: [correction, record] } }));
    await page.route(`${endpoint}/*`, route =>
      route.fulfill({ json: { ...correction, result: { reason: "Check inputs and timing." } } }));
    await page.goto(desk);
    const entry = page.getByRole("link", { name: /simulated.*correct/i });
    await expect(entry).toContainText(/historical as-of/i);
    await entry.press("Enter");
    await expect(page).toHaveURL(`${desk}&record=${correction.id}`);
    const main = page.getByRole("main");
    await expect(main).toContainText(/simulated.*failed/i);
    await expect(main).toContainText(/not forward evidence/i);
    await expect(main).toContainText(/no verdict/i);
    await expect(main).toContainText("Check inputs and timing.");
    await page.getByRole("link", { name: /parent record/i }).click();
    await expect(page).toHaveURL(saved);
    await expect(main.getByRole("alert")).toContainText(/record/i);
    await expect(main).not.toContainText(correction.id);
    await page.getByRole("link", { name: /monthly history/i }).click();
    await expect(page.getByRole("link", { name: /fictional.*evaluation/i })).toBeVisible();
    await page.route(endpoint, route => route.fulfill({ status: 503 }));
    await page.reload();
    await expect(main.getByRole("alert")).toContainText(/history/i);
    await expect(main).not.toContainText("demo");
  });
}
