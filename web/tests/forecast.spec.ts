import { expect, test, type Page } from "./journal";
import type { Run } from "../app/desk/ForecastData";

const desk = "/?tool=forecast";
const endpoint = "**/api/desk/forecast";
const button = (page: Page, name: string) => page.getByRole("button", { name, exact: true });

async function preview(page: Page) {
  await page.goto("/");
  await page.getByRole("link", { name: "Forecast Lab" }).press("Enter");
  await expect(page.getByLabel("Dataset version")).toHaveValue("example");
  await button(page, "Preview run").press("Enter");
  const draft = page.getByRole("region", { name: "Run preview" });
  await expect(draft).toBeFocused();
  await expect(draft).toContainText(/gaps/i);
  await expect(draft).toContainText(/cost/i);
  await expect(draft).toContainText(/outbound/i);
}

async function confirm(page: Page) {
  await button(page, "Confirm run").press("Enter");
  await expect(page).toHaveURL(/\?tool=forecast&record=[\da-f-]{36}$/, { timeout: 30_000 });
  await expect(page.getByRole("table", { name: "Quarterly prices" })).toBeVisible();
  return page.url();
}

async function savedRun(page: Page): Promise<Run> {
  await preview(page);
  await confirm(page);
  return page.evaluate(async () => {
    const id = new URLSearchParams(location.search).get("record");
    return (await fetch(`/api/desk/forecast/${id}`)).json();
  });
}

test("VectorBT compares only this saved run's baskets without changing the stock forecast", async ({ page }) => {
  const record = await savedRun(page);
  const comparison = page.getByRole("region", { name: "VectorBT strategy comparison" });
  await expect(comparison).toHaveCount(0);
  const scores = { scored: 4, mape: .075, direction: .75, within10: .5 };
  const hold = { scored: 0, mape: null, direction: null, within10: null, orders: 2, max_drawdown: -.08 };
  const report = {
    id: "trial", parent_id: record.id, parent_digest: record.digest!, engine: "vectorbt",
    symbols: ["EXAMPLE-01", "EXAMPLE-02"], benchmark: "EXAMPLE-INDEX",
    initial_cash: 10000, fee: 1.25, slippage_bps: 3, sessions: 125, first: "2026-04-01", last: "2026-09-30",
    quarters: [
      { cut: "2026-03-18", first: "2026-04-01", end: "2026-06-30" },
      { cut: "2026-06-18", first: "2026-07-01", end: "2026-09-30" },
    ],
    models: {
      flat: { ...scores, direction: null, total_return: null, cagr: null, max_drawdown: null, orders: null, values: [] },
      combined: { ...scores, total_return: .05, cagr: .103, max_drawdown: -.032, orders: 2, values: [10200, 10500] },
      tree: { ...scores, total_return: -.02, cagr: -.04, max_drawdown: -.06, orders: 3, values: [9900, 9800],
        periods: [{ scored: 2, mape: .04, return: -.01 }, { scored: 2, mape: .11, return: -.010101 }] },
      basket_hold: { ...hold, total_return: .02, cagr: .04, values: [10100, 10200] },
      benchmark_hold: { ...hold, orders: 1, total_return: .03, cagr: .06, values: [9800, 10300] },
    },
  };
  const stale = [
    { ...report, id: "other", parent_id: "another-run" },
    { ...report, id: "old", parent_digest: "old-digest" },
  ];
  record.strategy_reports = [...stale, report, { ...report, id: "second", benchmark: "EXAMPLE-OTHER" }];
  await page.route(`${endpoint}/${record.id}`, route => route.fulfill({ json: record }));
  await page.reload();
  await expect(comparison.getByRole("heading", { name: "VectorBT strategy comparison" })).toBeVisible();
  const reports = comparison.getByLabel("Strategy report");
  await expect(reports.locator("option")).toHaveCount(2);
  await expect(comparison).toContainText(/EXAMPLE-01, EXAMPLE-02/);
  await expect(comparison).toContainText(/\$1\.25 per fill.*3 bps/);
  await expect(comparison.getByRole("img")).toHaveAccessibleName(/combined.*basket.*EXAMPLE-INDEX/i);
  const table = comparison.getByRole("table", { name: "Strategy scores" });
  await expect(table.getByRole("row", { name: /combined/ }).getByRole("cell"))
    .toHaveText(["+5%", "+10.3%", "-3.2%", "2", "4", "7.5%", "75%", "50%"]);
  await expect(table.getByRole("row", { name: /flat/ }).getByRole("cell"))
    .toHaveText(["—", "—", "—", "—", "4", "7.5%", "—", "50%"]);
  await page.setViewportSize({ width: 360, height: 800 });
  await comparison.getByLabel("Strategy model").selectOption("tree");
  await expect(comparison.getByRole("img")).toHaveAccessibleName(/tree.*basket.*EXAMPLE-INDEX/i);
  await comparison.getByText("Quarter-end values", { exact: true }).press("Enter");
  await expect(comparison.getByRole("row", { name: /2026-09-30/ }).getByRole("cell"))
    .toHaveText(["$9,800.00", "-1.01%", "11%", "2", "$10,200.00", "$10,300.00"]);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await reports.selectOption("second");
  await expect(comparison.getByRole("img")).toHaveAccessibleName(/EXAMPLE-OTHER/);
  await comparison.getByRole("link", { name: /stock forecasts/i }).press("Enter");
  await expect(page.getByRole("heading", { name: "Actual vs predicted" })).toBeFocused();
  await expect(page.getByLabel("Forecast model")).toHaveValue("combined");
  record.strategy_reports = stale;
  await page.reload();
  await expect(page.getByRole("table", { name: "Quarterly prices" })).toBeVisible();
  await expect(comparison).toHaveCount(0);
});

test("learning links open the saved model, stock, quarter and evidence for each miss", async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 800 });
  await preview(page);
  await confirm(page);
  await page.getByLabel("Forecast model").selectOption("tree");
  const learning = page.getByRole("region", { name: "Forecast learning" });
  await expect(learning).toContainText(/unresolved.*48 misses/i);
  await expect(learning).toContainText(/v1.*Audit the linked cases/i);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  for (const [kind, symbol, cut] of [
    ["Exemplar", "EXAMPLE-05", "2025-12-18"],
    ["Regression", "EXAMPLE-05", "2025-12-18"],
    ["Regression", "EXAMPLE-04", "2025-03-18"],
  ]) {
    const evidence = learning.getByRole("link", { name: new RegExp(`${kind}.*${symbol}.*${cut}`) });
    await evidence.press("Enter");
    await expect(page.getByText("Source evidence", { exact: true })).toBeFocused();
    await expect(page.getByRole("combobox", { name: "Stock", exact: true })).toHaveValue(symbol);
    await expect(page.getByLabel("Signal quarter")).toHaveValue(cut);
    await expect(page.getByLabel("Forecast model")).toHaveValue("tree");
    await expect(page.getByRole("table", { name: "Source evidence" })).toContainText(cut);
    await page.getByText("Source evidence", { exact: true }).press("Enter");
  }
});

test("matched conditions and uncertainty use date blocks, not the number of stocks", async ({ page }) => {
  const record = await savedRun(page);
  Object.assign(record.result.summary.matched.tree.combined, {
    uncertainty: { dates: 3, mean_gain: -.01, standard_error: null, status: "insufficient independent periods" },
  });
  await page.route(`${endpoint}/${record.id}`, route => route.fulfill({ json: record }));
  await page.reload();
  await page.getByLabel("Forecast model").selectOption("tree");
  const flat = page.getByRole("region", { name: "Against flat", exact: true });
  await expect(flat.getByRole("row", { name: /falling/ }).getByRole("cell"))
    .toHaveText(["24", "20", "4", "0", "+10.09%"]);
  await expect(flat).toContainText(/6 date blocks.*\+9\.7%.*standard error: 2\.31%/i);
  const combined = page.getByRole("region", { name: "Against combined", exact: true });
  await expect(combined).toContainText(/3 date blocks.*-1%.*insufficient independent periods/i);
  await page.getByLabel("Signal quarter").selectOption("2026-06-18");
  await page.getByLabel("Score period").selectOption("one");
  await expect(flat).toContainText("8 pairs");
  await expect(flat).not.toContainText(/date blocks|rising/);
});

test("saved price errors and paired scores follow the selected period, including nulls", async ({ page }) => {
  const record = await savedRun(page);
  const summary = record.result.summary;
  Object.assign(summary.models.tree, { median_ape: .017, mae_dollars: 2.33 });
  const pair = summary.matched.tree.flat;
  Object.assign(pair, {
    probability_n: 7,
    model: { mape: .03, median_ape: .014, mae_dollars: 2.05, bias: 0, direction: .6, down_recall: .5, brier: .13 },
    control: { mape: .08, median_ape: .04, mae_dollars: 5, bias: -.01, direction: 0, down_recall: 0, brier: .24 },
  });
  await page.route(`${endpoint}/${record.id}`, route => route.fulfill({ json: record }));
  await page.reload();
  await page.getByLabel("Forecast model").selectOption("tree");
  const row = page.getByRole("table", { name: "Model comparison" }).getByRole("row", { name: /tree/ });
  await expect(row).toContainText(/1\.7%.*\$2\.33/);
  const flat = page.getByRole("region", { name: "Against flat", exact: true });
  const paired = flat.getByRole("table", { name: /paired scores/i });
  await expect(flat).toContainText(/7 matched probabilities/i);
  await expect(paired.getByRole("row", { name: /tree/ }).getByRole("cell"))
    .toHaveText(["3%", "1.4%", "$2.05", "0%", "60%", "50%", "0.1300"]);
  await expect(paired.getByRole("row", { name: /flat/ }).getByRole("cell"))
    .toHaveText(["8%", "4%", "$5.00", "-1%", "0%", "0%", "0.2400"]);
  await page.getByLabel("Signal quarter").selectOption("2026-12-18");
  await page.getByLabel("Score period").selectOption("one");
  await expect(flat).toContainText(/0 matched probabilities/i);
  await expect(paired.getByRole("row", { name: /tree/ }).getByRole("cell")).toHaveText(Array(7).fill("—"));
  await expect(row.getByRole("cell").nth(3)).toHaveText("—");
  await expect(row.getByRole("cell").nth(4)).toHaveText("—");
});

test("hypotheses follow the model and score period, including unscored quarters", async ({ page }) => {
  await preview(page);
  await confirm(page);
  await page.getByLabel("Forecast model").selectOption("flat");
  const targets = page.getByRole("table", { name: "Hypotheses" });
  await expect(targets.getByRole("row", { name: /Direction above 60%/ })).toContainText("Not met");
  await expect(targets.getByRole("row", { name: /Within 10% above 55%/ })).toBeVisible();
  await page.getByLabel("Forecast model").selectOption("tree");
  await expect(targets.getByRole("row", { name: /MAPE below 15%/ })).toContainText("Met");
  await page.getByLabel("Signal quarter").selectOption("2026-12-18");
  await page.getByLabel("Score period").selectOption("one");
  await expect(targets.getByRole("cell", { name: "Unavailable" })).toHaveCount(3);
});

test("saved verdicts are independent of the displayed prices and probabilities", async ({ page }) => {
  const record = await savedRun(page);
  const row = record.result.cases.find(r => r.symbol === "EXAMPLE-01" && r.cut === "2026-12-18")!;
  Object.assign(row.predictions.tree, { point: row.price, direction: "up", probability: .5, probability_call: "down" });
  Object.assign(row.predictions.combined, { direction: null, probability_call: null });
  await page.route(`${endpoint}/${record.id}`, route => route.fulfill({ json: record }));
  await page.reload();
  await page.getByLabel("Signal quarter").selectOption(row.cut);
  const forecast = page.getByRole("region", { name: "Selected forecast" });
  await expect(forecast).toContainText(/Point direction: —/);
  await expect(forecast).toContainText(/Probability call: —/);
  await page.getByLabel("Forecast model").selectOption("tree");
  await expect(forecast).toContainText(/Point direction: Up/);
  await expect(forecast).toContainText(/Probability call: Down/);
});

test("archived controls stay beside their refits and the selected challenger", async ({ page }) => {
  const record = await savedRun(page);
  const row = record.result.cases.find(r => r.symbol === "EXAMPLE-01" && r.cut === "2026-12-18")!;
  row.original = { flat: 100, technical: 103, sec: 102, combined: 101 };
  row.predictions.combined.point = 104;
  row.predictions.tree.point = 107;
  await page.route(`${endpoint}/${record.id}`, route => route.fulfill({ json: record }));
  await page.reload();
  await page.getByLabel("Signal quarter").selectOption(row.cut);
  await page.getByLabel("Forecast model").selectOption("tree");
  const prices = page.getByRole("table", { name: "Archived and refitted prices" });
  await expect(prices.getByRole("row", { name: /combined/ }).getByRole("cell")).toHaveText(["$101.00", "$104.00"]);
  await expect(prices.getByRole("row", { name: /tree/ }).getByRole("cell")).toHaveText(["—", "$107.00"]);
  await expect(prices.getByRole("rowheader")).toHaveCount(5);
  await page.getByLabel("Forecast model").selectOption("combined");
  await expect(prices.getByRole("rowheader")).toHaveCount(4);
  await page.getByLabel("Signal quarter").selectOption("2026-06-18");
  await expect(prices).toHaveCount(0);
});

test("a fallback close is labeled with its observed date and excluded from challenger scoring", async ({ page }) => {
  const record = await savedRun(page);
  const row = record.result.cases.find(r => r.symbol === "EXAMPLE-01" && r.cut === "2026-06-18")!;
  Object.assign(row, {
    observed_end: "2026-09-29", challenger_reason: "No scheduled target close",
    evidence: [{ id: "close", label: "Actual close", value: row.actual, source: "demo", locator: "prices/09-29" }],
  });
  await page.route(`${endpoint}/${record.id}`, route => route.fulfill({ json: record }));
  await page.reload();
  await page.getByLabel("Forecast model").selectOption("expanded");
  const selected = page.getByRole("region", { name: "Selected forecast" });
  await expect(selected).toContainText("2026-06-18 22:00 UTC");
  await expect(selected).toContainText(/2026-09-29.*No scheduled target close/);
  await expect(selected).toContainText(/excluded from challenger scoring/i);
  await expect(page.getByRole("table", { name: "Quarterly prices" })).toContainText("2026-09-29");
  await page.getByText("Source evidence", { exact: true }).press("Enter");
  const evidence = page.getByRole("table", { name: "Source evidence" });
  await expect(evidence.getByText(/prices\/09-29/).filter({ visible: true })).toHaveCount(1);
});

test("preview shows usable rows per feature, including zero, beside the warning and gaps", async ({ page }) => {
  await page.route(`${endpoint}/preview`, route => route.fulfill({ json: {
    preview_digest: "practice", mode: "fictional", cutoffs: ["2026-06-18T22:00:00Z"],
    rows: 8, gaps: 1, cost: "0", outbound: null, warning: "Practice only.",
    feature_coverage: { macro_rate: 0, momentum: 7 },
  } }));
  await preview(page);
  const draft = page.getByRole("region", { name: "Run preview" });
  await expect(draft).toContainText("Practice only.");
  await expect(draft).toContainText("1 gap");
  const coverage = draft.getByRole("table", { name: "Feature coverage" });
  await expect(coverage.getByRole("row", { name: /macro_rate/ })).toContainText("0 of 8");
  await expect(coverage.getByRole("row", { name: /momentum/ })).toContainText("7 of 8");
});

for (const status of ["failed", "interrupted"]) {
  test(`${status} replay only verifies history integrity`, async ({ page }) => {
    const id = "00000000-0000-4000-8000-000000000017";
    const record = {
      id, status, action: "run", mode: "fictional", dataset_id: "example", created_at: "2026-12-19T12:00:00Z",
      request: { action: "run", dataset_id: "example", cuts: ["2026-06-18"] }, result: { done: 0 },
    };
    await page.route(`${endpoint}/${id}`, route => route.fulfill({ json: record }));
    await page.route(`${endpoint}/${id}/replay`, route => route.fulfill({ json: record }));
    await page.goto(`${desk}&record=${id}`);
    await button(page, "Verify saved record").click();
    const report = page.getByRole("region", { name: "Saved record" });
    await expect(report.getByRole("status")).toContainText(/history integrity verified/i);
    await expect(report.getByRole("status")).not.toContainText(/evidence|result/i);
    await expect(report.getByRole("alert")).toContainText(status);
  });
}

test("keyboard run compares saved prices, downside, calibration and evidence without refitting", async ({ page }) => {
  await preview(page);
  const saved = await confirm(page);
  await page.getByLabel("Search stocks").fill("example-02");
  await page.getByLabel("Forecast model").selectOption("flat");
  await page.getByLabel("Signal quarter").selectOption("2026-06-18");
  await expect(page.getByRole("img", { name: /Actual vs predicted.*EXAMPLE-02.*flat/i })).toBeVisible();
  const prices = page.getByRole("table", { name: "Quarterly prices" });
  const quarter = prices.getByRole("row").filter({ hasText: "2026-09-30" });
  await expect(quarter.getByRole("cell")).toHaveText(["$115.10", "$122.12", "-$7.02", "50%", "resolved"]);
  const forecast = page.getByRole("region", { name: "Selected forecast" });
  await expect(forecast).toContainText(/resolved/i);
  await expect(forecast).toContainText(/Flat/);
  await expect(forecast).toContainText("-$7.02");
  await expect(forecast).toContainText(/Probability of increase\s*50%/);
  await expect(forecast).toContainText(/Bear[^$]*\$91\.84.*Base[^$]*\$115\.17.*Bull[^$]*\$139\.03/s);
  await expect(page.getByRole("table", { name: "Model comparison" })).toContainText(/combined/i);
  await expect(page.getByRole("region", { name: "Downside and calibration" })).toContainText(/False bull/i);
  await page.getByText("Source evidence", { exact: true }).press("Enter");
  await expect(page.getByRole("table", { name: "Source evidence" })).toContainText("practice");
  await page.getByLabel("Signal quarter").selectOption("2026-12-18");
  await expect(forecast).toContainText(/pending/i);
  await expect(forecast).not.toContainText(/[+-]\$/);
  await page.reload();
  await expect(page).toHaveURL(saved);
  await button(page, "Verify saved record").click();
  await expect(page.getByRole("status")).toContainText(/verified/i);
  await expect(prices).toBeVisible();
});

test("a local challenge preserves dissent and links to the reviewed issuer and quarter", async ({ page }) => {
  await preview(page);
  const saved = await confirm(page);
  await page.getByRole("combobox", { name: "Stock", exact: true }).selectOption("EXAMPLE-03");
  await page.getByLabel("Signal quarter").selectOption("2026-06-18");
  await page.getByLabel("Review mode").selectOption("local");
  await button(page, "Preview review").click();
  await button(page, "Confirm review").click();
  await expect(page).not.toHaveURL(saved);
  await page.reload();
  const review = page.getByRole("region", { name: "Evidence review" });
  await expect(review).toContainText("2026-06-18 22:00 UTC");
  await expect(review).toContainText(/Local rules/i);
  await expect(review).toContainText(/Unresolved dissent/);
  await expect(review).toContainText(/Challenge/);
  await expect(review).toContainText(/Reply/);
  await expect(review).toContainText(/Contradictory evidence/);
  await expect(review).toContainText(/F\d\d/);
  await review.getByRole("link", { name: "Open reviewed evidence" }).click();
  await expect(page.getByRole("combobox", { name: "Stock", exact: true })).toHaveValue("EXAMPLE-03");
  await expect(page.getByLabel("Signal quarter")).toHaveValue("2026-06-18");
  await expect(page.getByText("Source evidence", { exact: true })).toBeFocused();
  await expect(page.getByRole("table", { name: "Source evidence" })).toBeVisible();
});

test("phone view fits the last chart date and explains how to reach every column", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await preview(page);
  await confirm(page);
  const chart = page.getByRole("region", { name: "Price chart by target date" });
  await expect(chart.getByText("2027-03")).toBeVisible();
  await expect.poll(() => chart.evaluate(el => el.scrollWidth - el.clientWidth)).toBe(0);
  await page.getByText("Source evidence", { exact: true }).press("Enter");
  for (const name of ["Price comparison by quarter", "Model comparison data", "Evidence by input"]) {
    const region = page.getByRole("region", { name, exact: true });
    await expect(region).toHaveAccessibleDescription(/scroll horizontally/i);
    const last = region.getByRole("columnheader").last();
    await region.press("ArrowRight");
    await expect.poll(() => region.evaluate(el => el.scrollLeft)).toBeGreaterThan(0);
    await region.evaluate(el => { el.scrollLeft = el.scrollWidth; });
    await expect(last).toBeInViewport({ ratio: .99 });
  }
  await page.setViewportSize({ width: 1280, height: 900 });
  await expect(page.getByRole("region", { name: "Price comparison by quarter" })).toHaveAccessibleDescription("");
});

test("phone edits invalidate confirmations and stale results", async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 800 });
  await preview(page);
  await page.getByLabel("Last signal date").selectOption("2026-09-18");
  await expect(button(page, "Confirm run")).toHaveCount(0);
  await button(page, "Preview run").click();
  await confirm(page);
  await button(page, "Preview review").click();
  await expect(button(page, "Confirm review")).toBeVisible();
  await page.getByLabel("Forecast model").selectOption("technical");
  await expect(button(page, "Confirm review")).toHaveCount(0);
  await expect(page.getByRole("img", { name: /Actual vs predicted.*technical/i })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await page.getByLabel("Search stocks").fill("not-in-panel");
  await expect(page.getByRole("region", { name: "Selected forecast" })).toHaveCount(0);
  await page.getByLabel("Last signal date").selectOption("2026-12-18");
  await expect(page).toHaveURL(desk);
  await expect(page.getByRole("table", { name: "Model comparison" })).toHaveCount(0);
});

test("an uncertain save retries the same submission and a failed replay removes the report", async ({ page }) => {
  await preview(page);
  const bodies: object[] = [];
  await page.route(endpoint, async route => {
    if (route.request().method() !== "POST") return route.continue();
    bodies.push(route.request().postDataJSON());
    if (bodies.length === 1) return route.abort();
    return route.continue();
  });
  await button(page, "Confirm run").click();
  await expect(page.getByRole("main").getByRole("alert")).toContainText(/not confirmed/i);
  await button(page, "Retry confirmation").click();
  const prices = page.getByRole("table", { name: "Quarterly prices" });
  await expect(prices).toBeVisible({ timeout: 30_000 });
  expect(bodies).toHaveLength(2);
  expect(bodies[1]).toEqual(bodies[0]);
  await page.route(`${endpoint}/*/replay`, route => route.fulfill({ status: 409 }));
  await button(page, "Verify saved record").click();
  await expect(page.getByRole("main").getByRole("alert")).toContainText(/verify/i);
  await expect(prices).toHaveCount(0);
});

test("a lost accepted review survives conflicts and missing receipts with its original submission", async ({ page }) => {
  await preview(page);
  await confirm(page);
  await button(page, "Preview review").click();
  const bodies: { submission_id: string }[] = [];
  await page.route(endpoint, async route => {
    if (route.request().method() !== "POST") return route.continue();
    bodies.push(route.request().postDataJSON());
    if (bodies.length === 1) {
      expect((await route.fetch()).status()).toBe(201);
      return route.abort();
    }
    if (bodies.length === 2) return route.fulfill({ status: 409 });
    if (bodies.length === 3) return route.fulfill({ status: 404 });
    return route.continue();
  });
  await button(page, "Confirm review").click();
  const retry = button(page, "Retry confirmation");
  await expect(retry).toBeEnabled();
  const id = bodies[0].submission_id;
  for (const count of [2, 3]) {
    await retry.click();
    await expect(page.getByRole("main").getByRole("alert")).toContainText(/not confirmed/i);
    await expect(page.getByRole("region", { name: "Review preview" })).toContainText(id);
    await expect(page.getByRole("table", { name: "Quarterly prices" })).toHaveCount(0);
    expect(bodies).toHaveLength(count);
  }
  await retry.click();
  await expect(page).toHaveURL(`${desk}&record=${id}`);
  await expect(page.getByRole("region", { name: "Evidence review" })).toBeVisible();
  expect(bodies).toEqual(Array(4).fill(bodies[0]));
});

test("a rejected initial confirmation requires a fresh preview", async ({ page }) => {
  await preview(page);
  await page.route(endpoint, route => route.request().method() === "POST"
    ? route.fulfill({ status: 409 }) : route.continue());
  await button(page, "Confirm run").click();
  await expect(page.getByRole("main").getByRole("alert")).toContainText(/rejected.*preview/i);
  await expect(button(page, "Retry confirmation")).toHaveCount(0);
  await expect(button(page, "Preview run")).toBeEnabled();
});

test("a review blocked by changed evidence cannot leave the parent prices on screen", async ({ page }) => {
  await preview(page);
  await confirm(page);
  await page.route(`${endpoint}/preview`, route => route.fulfill({ status: 409 }));
  await button(page, "Preview review").click();
  await expect(page.getByRole("main").getByRole("alert")).toContainText(/evidence/i);
  await expect(page.getByRole("region", { name: "Selected forecast" })).toHaveCount(0);
  await expect(button(page, "Confirm review")).toHaveCount(0);
});

test("operator records distinguish a simulated shadow from a forward cohort and holdout", async ({ page }) => {
  await preview(page);
  const saved = await confirm(page);
  const record = await page.evaluate(async () => {
    const id = new URLSearchParams(location.search).get("record");
    return (await fetch(`/api/desk/forecast/${id}`)).json();
  });
  for (const [action, cohort, label] of [
    ["shadow", "simulated", "Simulated"], ["shadow", "forward", "Forward shadow"], ["holdout", "holdout", "Holdout"],
  ]) {
    await page.route(`${endpoint}/${record.id}`, route => route.fulfill({ json: {
      ...record, action, mode: cohort, request: { ...record.request, action }, result: { ...record.result, cohort },
    } }));
    await page.goto(saved);
    const report = page.getByRole("region", { name: "Saved record" });
    await expect(report).toContainText(label);
    await expect(report.getByRole("table", { name: "Quarterly prices" })).toBeVisible();
    await page.unroute(`${endpoint}/${record.id}`);
  }
});

test("a saved holdout identifies its evidence and price basis", async ({ page }) => {
  const record = await savedRun(page);
  for (const [origin, basis, label, units] of [
    ["as_of", "as_traded", "Historical as-of research", "as-traded"],
    ["fictional", null, "Fictional simulation", "fictional"],
  ] as const) {
    await page.route(`${endpoint}/${record.id}`, route => route.fulfill({ json: {
      ...record, action: "holdout", mode: "holdout", evidence_mode: origin, basis,
      request: { ...record.request, action: "holdout" }, result: { ...record.result, cohort: "holdout" },
    } }));
    await page.reload();
    const report = page.getByRole("region", { name: "Saved record" });
    await expect(report).toContainText(`Holdout · ${label}`);
    await expect(report.getByText(/Miss = predicted minus actual/)).toContainText(units);
    await page.unroute(`${endpoint}/${record.id}`);
  }
});

test("a completed correction links to the original record", async ({ page }) => {
  const record = await savedRun(page);
  const parent = "00000000-0000-4000-8000-000000000021";
  await page.route(`${endpoint}/${record.id}`, route => route.fulfill({ json: {
    ...record, action: "correct", request: { ...record.request, action: "correct", parent_id: parent },
  } }));
  await page.reload();
  const report = page.getByRole("region", { name: "Saved record" });
  await expect(report).toContainText(/correction/i);
  await expect(report.getByRole("link", { name: /parent/i })).toHaveAttribute("href", `${desk}&record=${parent}`);
});

test("a long source record is named and scrollable by keyboard", async ({ page }) => {
  const record = await savedRun(page);
  const row = record.result.cases.find(r => r.symbol === "EXAMPLE-01" && r.cut === "2026-06-18")!;
  row.evidence = [{ id: "close", label: "Actual close", source: "demo", value: Array(80).fill("price") }];
  await page.route(`${endpoint}/${record.id}`, route => route.fulfill({ json: record }));
  await page.reload();
  await page.getByLabel("Signal quarter").selectOption(row.cut);
  await page.getByText("Source evidence", { exact: true }).press("Enter");
  await page.getByText("Source record", { exact: true }).press("Enter");
  await page.keyboard.press("Tab");
  const source = page.getByRole("region", { name: /source record.*actual close/i });
  await expect(source).toBeFocused();
  await page.keyboard.press("PageDown");
  await expect.poll(() => source.evaluate(el => el.scrollTop)).toBeGreaterThan(0);
});

test("forecast history separates a completed receipt from a failed review", async ({ page }) => {
  const review = { id: "00000000-0000-4000-8000-000000000021", action: "review", dataset_id: "example",
    created_at: "2026-12-19T12:00:00Z", status: "completed", review_status: "failed" };
  await page.route(endpoint, route => route.fulfill({ json: { datasets: [], progress: [], records: [review] } }));
  await page.goto(desk);
  await expect(page.getByRole("region", { name: "Forecast history" })).toContainText(/completed.*review: failed/i);
});
