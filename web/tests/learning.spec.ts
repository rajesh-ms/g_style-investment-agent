import { expect, test, type Page } from "./journal";

test("unfinished review needs explicit confirmation and keeps its submission ID", async ({ page }) => {
  const comparison_id = await saveCase(page, "-2");
  const inputs = { comparison_id, additional_ids: [], repetitions: 1, calls: 8, mode: "local" };
  const plan = await (await page.request.post("/api/desk/learning/preview", { data: inputs })).json();
  const submission_id = "00000000-0000-4000-8000-000000000021";
  await page.route("**/api/desk/learning/context", async route => {
    const context = await (await route.fetch()).json();
    await route.fulfill({ json: { ...context, unfinished: [{
      inputs, submission_id, model: null, preview_digest: plan.preview_digest,
      scheduled: 4, recorded: 1, failures: 0, unconfirmed: plan.order[1],
    }] } });
  });
  const submissions: string[] = [];
  await page.route("**/api/desk/learning", async route => {
    submissions.push(route.request().postDataJSON().submission_id);
    await route.fulfill({ status: 503 });
  });
  await page.goto("/?tool=learning");
  const journal = page.getByRole("region", { name: "Unfinished reviews" });
  await expect(journal).toContainText("1 of 4");
  await expect(journal).toContainText("Sealed parallel");
  await journal.getByRole("button", { name: /preview retry/i }).press("Enter");
  const retry = page.getByRole("button", { name: "Retry submission" });
  await expect(retry).toBeVisible();
  expect(submissions).toEqual([]);
  await retry.click();
  await expect(page.getByRole("main").getByRole("alert")).toContainText("Save not confirmed");
  expect(submissions).toEqual([submission_id]);
  await page.getByLabel("Repetitions").selectOption("2");
  await expect(retry).toHaveCount(0);
});

async function saveCase(page: Page, shock: string) {
  await page.goto("/?tool=compare");
  await page.getByLabel("Ranking criterion").selectOption("projected_operating_margin");
  await page.getByLabel("Change for A").fill(shock);
  await page.getByRole("button", { name: "Review comparison" }).press("Enter");
  await page.getByRole("button", { name: "Confirm comparison" }).press("Enter");
  await expect(page).toHaveURL(/tool=compare&record=/);
  return new URL(page.url()).searchParams.get("record")!;
}

test("two frozen comparisons, two repetitions and four protocols reopen in order without another run", async ({ page }) => {
  await page.goto("/?tool=learning");
  await expect(page.getByRole("link", { name: "Save a comparison" })).toBeVisible();
  const parent = await saveCase(page, "-2");
  const other = await saveCase(page, "-0.5");
  await page.goto(`/?tool=learning&comparison=${parent}`);
  await expect(page.getByRole("combobox", { name: "Saved comparison", exact: true })).toHaveValue(parent);
  await page.getByLabel("Additional comparisons").selectOption([other]);
  await page.getByRole("button", { name: "Preview trials" }).press("Enter");
  const preview = page.getByRole("region", { name: "Trial preview" });
  await expect(preview).toContainText("16 trials");
  await expect(preview).toContainText("12.0%");
  await preview.getByRole("button", { name: "Run local rehearsal" }).press("Enter");
  const result = page.getByRole("region", { name: "Learning results" });
  await expect(result).toContainText("16 of 16");
  await expect(result).toContainText("0 model calls");
  await expect(result.getByRole("list", { name: "Trial order" }).getByRole("listitem")).toHaveCount(16);
  await expect(page).toHaveURL(/tool=learning&record=/);
  const posts: string[] = [];
  page.on("request", r => { if (r.method() === "POST") posts.push(r.url()); });
  await page.setViewportSize({ width: 360, height: 800 });
  await page.reload();
  await result.getByRole("button", { name: "Replay review" }).press("Enter");
  await expect(result.getByRole("status")).toContainText("Replay matched");
  await expect(result.getByRole("link", { name: "Open comparison 1" })).toHaveAttribute("href", `/?tool=compare&record=${parent}`);
  await expect(page.getByRole("heading", { name: "Forward shadow" })).toBeVisible();
  const stats = result.getByRole("table", { name: "Protocol comparison" });
  await expect(stats.getByText("Regressions", { exact: true })).toHaveCount(5);
  await expect(stats.getByText("Regressions", { exact: true }).last()).toBeVisible();
  await expect(page.getByRole("heading", { name: "Held-out cases" })).toBeVisible();
  await expect(page.getByRole("button", { name: /propose|activate|approve/i })).toHaveCount(0);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(360);
  expect(posts).toEqual([expect.stringMatching(/\/studies\/[^/]+\/replay$/)]);
});

test("recent comparisons allow a Copilot preview, edits revoke it, and a local retry reuses its receipt", async ({ page }) => {
  const id = await saveCase(page, "-1");
  await page.goto("/?tool=learning");
  await page.getByRole("combobox", { name: "Saved comparison", exact: true }).selectOption(id);
  await page.getByLabel("Review mode").selectOption("copilot");
  const preview = page.getByRole("button", { name: "Preview trials" });
  const response = page.waitForResponse("**/api/desk/learning/preview");
  await preview.press("Enter");
  const payload = page.getByLabel("Possible Copilot requests");
  expect(JSON.parse(await payload.innerText())).toEqual((await (await response).json()).outbound);
  const send = page.getByRole("button", { name: "Confirm Copilot trials" });
  await expect(send).toBeVisible();
  await page.getByLabel("Repetitions").selectOption("1");
  await expect(send).toHaveCount(0);
  await expect(payload).toHaveCount(0);
  await page.getByLabel("Review mode").selectOption("local");
  await preview.click();
  const ids: string[] = [];
  await page.route("**/api/desk/learning", async route => {
    ids.push(route.request().postDataJSON().submission_id);
    const saved = await route.fetch();
    expect(saved.status()).toBe(201);
    if (ids.length === 1) await route.abort();
    else await route.fulfill({ response: saved });
  });
  await page.getByRole("button", { name: "Run local rehearsal" }).click();
  await page.getByRole("button", { name: "Retry submission" }).click();
  const replay = page.getByRole("button", { name: "Replay review" });
  await expect(replay).toBeVisible();
  expect(ids).toEqual([expect.any(String), ids[0]]);
  await page.route("**/api/desk/studies/*/replay", route => route.fulfill({ status: 409 }));
  await replay.click();
  await expect(page.getByRole("main").getByRole("alert")).toContainText(/could not be verified/i);
  await expect(page.getByRole("region", { name: "Learning results" })).toHaveCount(0);
});
